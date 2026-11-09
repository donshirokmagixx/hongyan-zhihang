"""Isolated task contracts and durable dispatch; no SDK, services or old missions."""
import copy
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from autms_runtime.observation_tasks import ObservationTasks, TEMPLATE
from autms_runtime.store import Conflict
from autms_runtime.dispatch import StartNotDispatched, CaptureNotStarted


RUN = 'vertical-' + '5' * 32
REFERENCE = dict(profileId='horizontal-' + '2' * 32, artifactSha256='b' * 64,
                 expectedExecutorInstance='executor-one')


def payload(**changes):
    return dict(template=TEMPLATE, profileReference=copy.deepcopy(REFERENCE),
                landingPolicy='return_and_land', **changes)


def execution():
    binding = dict(executorInstance='executor-one', runId=RUN, commandId='command-one')
    return dict(trial=dict(runId=RUN, state='passed', captureMode='checkpoint_rgbd_once',
                horizontalAuthorization=dict(reference=dict(id=REFERENCE['profileId'], artifactSha256=REFERENCE['artifactSha256'])),
                grant=dict(binding=binding), apiReleaseConfirmed=True, groundStopConfirmed=True,
                lastTelemetry=dict(landed=True, apiControl=False, speed=0.)), events=[],
                observationCapture=dict(runId=RUN, binding=binding, ownerInstance='owner-one', state='captured_unverified',
                    finalized=True, packet=dict(ownerKind='motion_trial', runId=RUN),
                    usageRecovery=dict(state='reconciled', workerExitConfirmed=True)))


class ObservationTaskTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.runtime = SimpleNamespace(store=SimpleNamespace(root=self.root), session='owner-one',
            operations=threading.RLock(), ensure_writable=Mock(),
            abort_vertical_trial=Mock(return_value=dict(accepted=True)))
        self.execution = execution()
        self.runtime.horizontal_observation_report = Mock(side_effect=lambda run: copy.deepcopy(self.execution))
        self.runtime.motion_observations = SimpleNamespace(confirm_not_started=Mock(return_value=True))
        def submit(value, accepted):
            accepted(dict(runId=RUN, executorInstance='executor-one', state='queued',
                          captureMode='checkpoint_rgbd_once'))
            return dict(runId=RUN)
        self.runtime.start_task_observation_trial = Mock(side_effect=submit)
        self.tasks = ObservationTasks(self.runtime)

    def tearDown(self):
        self.temp.cleanup()

    def draft(self, value=None):
        return self.tasks.create(payload() if value is None else value)

    def started(self):
        return self.tasks.start(self.draft()['id'], dict(requestId='start-request-1'))

    def snapshot(self):
        return {str(path.relative_to(self.root)): path.read_bytes() for path in self.root.rglob('*') if path.is_file()}

    def test_create_is_offline_fixed_template_and_does_not_create_old_mission(self):
        task = self.draft()
        self.assertEqual(task['state'], 'draft')
        self.assertEqual(task['contract']['executionEligible'], 'unknown_until_live_precheck')
        self.assertEqual(task['contract']['operations'][1]['displacementMeters']['x'], .4)
        self.assertEqual(task['contract']['operations'][1]['referenceFrame'], 'vehicle_local_ned')
        self.assertEqual(task['contract']['operations'][1]['directionReference'], 'fixed_ned_axes_not_body_heading')
        self.assertEqual(task['contract']['profileReference'], REFERENCE)
        self.assertNotIn('sceneVersion', task['contract'])
        self.assertNotIn('missionId', task)
        self.assertFalse((self.root / 'runtime.sqlite3').exists())
        self.runtime.start_task_observation_trial.assert_not_called()

    def test_strict_create_rejects_unreviewed_motion_or_text_before_dispatch(self):
        invalid = [dict(payload(), originalText='向前飞'), dict(payload(), z=80),
                   dict(payload(), template='arbitrary'), dict(payload(), profileReference=dict(REFERENCE, origin={})),
                   dict(payload(), captureBudget=dict(maxFrames=2)),
                   dict(payload(), profileReference=dict(REFERENCE, artifactSha256='wrong'))]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.draft(value)
        self.runtime.start_task_observation_trial.assert_not_called()

    def test_no_landing_saved_blocked_never_silently_lands(self):
        value = payload();value['landingPolicy'] = 'no_landing'
        task = self.draft(value)
        self.assertEqual(task['state'], 'blocked')
        self.assertIn('no_landing', task['blockingReasons'][0])
        self.assertEqual(task['contract']['operations'], [])
        self.assertIn('不降落', task['contract']['originalText'])
        self.assertEqual(task['contract']['supportedTemplatePlan'][-1]['kind'], 'land_and_release')
        with self.assertRaises(Conflict):
            self.tasks.start(task['id'], dict(requestId='request-one'))
        self.runtime.start_task_observation_trial.assert_not_called()

    def test_start_persists_before_send_and_callback_persists_exact_run(self):
        draft = self.draft()
        original = self.runtime.start_task_observation_trial.side_effect
        def submit(value, callback):
            persisted = self.tasks.get(draft['id'])
            self.assertEqual(persisted['state'], 'start_attempted')
            self.assertEqual(persisted['startRequestId'], 'request-one')
            self.assertFalse(self.tasks.marker.exists())
            return original(value, callback)
        self.runtime.start_task_observation_trial.side_effect = submit
        task = self.tasks.start(draft['id'], dict(requestId='request-one'))
        self.assertEqual(task['state'], 'accepted');self.assertEqual(task['runId'], RUN)
        marker = json.loads(self.tasks.marker.read_bytes())
        self.assertEqual(marker['runId'], RUN)
        self.assertEqual(self.tasks.pending()[0]['taskId'], task['id'])

    def test_repeated_start_same_or_new_token_never_sends_twice(self):
        task = self.started();before = self.snapshot()
        for request in ('start-request-1', 'request-another'):
            self.assertEqual(self.tasks.start(task['id'], dict(requestId=request)), task)
        self.assertEqual(self.runtime.start_task_observation_trial.call_count, 1)
        self.assertEqual(before, self.snapshot())

    def test_start_request_shape_validated_before_any_mutation(self):
        task = self.draft();before = self.snapshot()
        for request in ({}, dict(requestId='../oops'), dict(requestId=True), dict(requestId='ok', runId=RUN)):
            with self.assertRaises(ValueError):self.tasks.start(task['id'], request)
        self.assertEqual(before, self.snapshot())

    def test_concurrent_repeated_start_sends_exactly_once(self):
        task = self.draft();errors = []
        def start():
            try:self.tasks.start(task['id'], dict(requestId='same-token'))
            except Exception as error:errors.append(error)
        threads = [threading.Thread(target=start) for _ in range(8)]
        for thread in threads:thread.start()
        for thread in threads:thread.join()
        self.assertEqual(errors, []);self.assertEqual(self.runtime.start_task_observation_trial.call_count, 1)

    def test_ambiguous_dispatch_is_durable_and_never_retried(self):
        self.runtime.start_task_observation_trial.side_effect = TimeoutError('no response')
        task = self.started()
        self.assertEqual(task['state'], 'dispatch_unknown');self.assertIsNone(task['runId'])
        self.assertTrue(self.tasks.marker.exists())
        with self.assertRaises(Conflict):self.tasks.reconcile(task['id'])
        self.tasks.start(task['id'], dict(requestId='new-token'))
        self.assertEqual(self.runtime.start_task_observation_trial.call_count, 1)

    def test_accepted_then_capture_error_retains_exact_run_for_abort_report(self):
        original = self.runtime.start_task_observation_trial.side_effect
        def broken(value, callback):
            original(value, callback)
            raise RuntimeError('capture initialization failed')
        self.runtime.start_task_observation_trial.side_effect = broken
        task = self.started()
        self.assertEqual(task['runId'], RUN);self.assertEqual(task['state'], 'dispatch_unknown')
        self.assertEqual(self.tasks.report(task['id'])['execution']['trial']['runId'], RUN)

    def test_dispatch_failure_before_send_cannot_reissue_after_restart(self):
        task = self.draft()
        original = self.tasks._save
        def broken(record, kind, **fields):
            result = original(record, kind, **fields)
            if kind == 'start_attempted':raise OSError('caller interrupted after commit')
            return result
        with patch.object(self.tasks, '_save', side_effect=broken):
            with self.assertRaises(OSError):self.tasks.start(task['id'], dict(requestId='request-one'))
        self.runtime.session = 'owner-two'
        self.tasks.recover()
        self.assertEqual(self.tasks.get(task['id'])['state'], 'interrupted')
        self.tasks.start(task['id'], dict(requestId='request-two'))
        self.runtime.start_task_observation_trial.assert_not_called()

    def test_callback_persistence_failure_preserves_marker_with_observed_run(self):
        original = self.tasks._save
        def broken(record, kind, **fields):
            if kind == 'native_run_accepted':raise OSError('disk full')
            return original(record, kind, **fields)
        with patch.object(self.tasks, '_save', side_effect=broken):task = self.started()
        self.assertIsNone(task['runId']);self.assertEqual(task['state'], 'dispatch_unknown')
        self.assertEqual(json.loads(self.tasks.marker.read_bytes())['runId'], RUN)
        with self.assertRaises(Conflict):self.tasks.reconcile(task['id'])
        self.runtime.session = 'owner-two'
        self.tasks.recover()
        self.assertIsNone(self.tasks.get(task['id'])['runId'])
        self.assertEqual(json.loads(self.tasks.marker.read_bytes())['runId'], RUN)

    def test_explicit_expired_refusal_does_not_block_new_fresh_task(self):
        self.runtime.start_task_observation_trial.side_effect = StartNotDispatched('Admission observation expired')
        task = self.started()
        self.assertEqual(task['state'], 'rejected')
        self.assertEqual(task['dispatchOutcome'], 'not_dispatched')
        self.assertFalse(self.tasks.marker.exists());self.assertEqual(self.tasks.pending(), [])
        self.assertIn('expired', task['blockingReasons'][0])
        self.tasks.start(task['id'], dict(requestId='new-token'))
        self.assertEqual(self.runtime.start_task_observation_trial.call_count, 1)
        fresh = self.draft()
        self.tasks.start(fresh['id'], dict(requestId='fresh-token'))
        self.assertEqual(self.runtime.start_task_observation_trial.call_count, 2)

    def test_ordinary_conflict_is_not_assumed_to_be_a_pre_dispatch_rejection(self):
        self.runtime.start_task_observation_trial.side_effect = Conflict('ambiguous coordinator failure')
        task = self.started()
        self.assertEqual(task['state'], 'dispatch_unknown')
        self.assertTrue(self.tasks.marker.exists())

    def test_explicit_refusal_after_callback_cannot_erase_an_accepted_run(self):
        original = self.runtime.start_task_observation_trial.side_effect
        def broken(value, callback):
            original(value, callback)
            raise StartNotDispatched('incorrect downstream refusal after acceptance')
        self.runtime.start_task_observation_trial.side_effect = broken
        task = self.started()
        self.assertEqual(task['state'], 'dispatch_unknown');self.assertEqual(task['runId'], RUN)
        self.assertTrue(self.tasks.marker.exists())

    def test_task_atomic_replace_failure_preserves_previous_draft_and_sends_nothing(self):
        task = self.draft();before = self.snapshot()
        with patch('autms_runtime.observation_tasks.os.replace', side_effect=OSError('interrupted replace')):
            with self.assertRaises(OSError):self.tasks.start(task['id'], dict(requestId='request-one'))
        self.assertEqual(before, self.snapshot())
        self.runtime.start_task_observation_trial.assert_not_called()

    def test_private_credentials_cannot_be_persisted_in_task_receipt(self):
        def leaked(value, callback):
            callback(dict(runId=RUN, executorInstance='executor-one', token='secret-native-token'))
        self.runtime.start_task_observation_trial.side_effect = leaked
        task = self.started()
        self.assertEqual(task['state'], 'dispatch_unknown')
        self.assertNotIn('secret-native-token', self.tasks._path(task['id']).read_text(encoding='utf-8'))

    def not_started_task(self, run_id=RUN):
        original = self.runtime.start_task_observation_trial.side_effect
        def no_capture(value, callback):
            original(value, callback)
            raise CaptureNotStarted(run_id, 'No capture manager initialization before native status timeout')
        self.runtime.start_task_observation_trial.side_effect = no_capture
        task = self.started()
        self.execution['observationCapture'] = None
        return task

    def test_proven_capture_never_started_reconciles_after_restart_without_collecting(self):
        task = self.not_started_task()
        proof = dict(state='not_started', runId=RUN, ownerInstance='owner-one',
                     reason='before_capture_worker_registration')
        self.assertEqual(task['captureInitialization'], proof)
        self.runtime.session = 'owner-two';self.tasks.recover()
        self.assertEqual(self.tasks.get(task['id'])['captureInitialization'], proof)
        task = self.tasks.reconcile(task['id'])
        self.assertEqual(task['reconciliation']['captureState'], 'not_started')
        self.assertTrue(task['reconciliation']['captureNeverStarted'])
        self.assertFalse(self.tasks.marker.exists())
        self.assertEqual(self.tasks.report(task['id'])['result']['capture'], 'not_started')
        self.assertEqual(self.tasks.report(task['id'])['result']['semanticMission'], 'unknown')
        self.runtime.motion_observations.confirm_not_started.assert_called_once_with(RUN)
        self.assertEqual(self.runtime.start_task_observation_trial.call_count, 1)

    def test_missing_capture_without_proof_or_mismatched_exception_stays_blocked(self):
        task = self.not_started_task('vertical-' + '6' * 32)
        self.assertNotIn('captureInitialization', task)
        with self.assertRaises(Conflict):self.tasks.reconcile(task['id'])
        self.assertTrue(self.tasks.marker.exists())
        self.runtime.motion_observations.confirm_not_started.assert_not_called()

    def test_never_started_proof_cannot_override_partial_artifacts(self):
        task = self.not_started_task()
        folder = self.root / 'motion_captures' / RUN
        folder.mkdir(parents=True);(folder / 'rgb.png.tmp').write_bytes(b'partial')
        with self.assertRaises(Conflict):self.tasks.reconcile(task['id'])
        self.assertTrue(self.tasks.marker.exists())
        self.assertEqual((folder / 'rgb.png.tmp').read_bytes(), b'partial')
        self.runtime.motion_observations.confirm_not_started.assert_not_called()

    def test_never_started_proof_cannot_override_active_capture_thread_or_pending_marker(self):
        task = self.not_started_task()
        self.runtime.motion_observations.confirm_not_started.return_value = False
        with self.assertRaises(Conflict):self.tasks.reconcile(task['id'])
        self.runtime.motion_observations.confirm_not_started.return_value = True
        (self.root / 'motion_capture_unresolved.json').write_text('{}')
        with self.assertRaises(Conflict):self.tasks.reconcile(task['id'])
        self.assertTrue(self.tasks.marker.exists())

    def test_missing_capture_without_any_initialization_exception_stays_blocked(self):
        task = self.started();self.execution['observationCapture'] = None
        with self.assertRaises(Conflict):self.tasks.reconcile(task['id'])
        self.assertNotIn('captureInitialization', self.tasks.get(task['id']))
        self.assertTrue(self.tasks.marker.exists())

    def test_other_pending_task_blocks_another_dispatch(self):
        draft = self.draft();self.started()
        with self.assertRaises(Conflict):self.tasks.start(draft['id'], dict(requestId='another'))
        self.assertEqual(self.runtime.start_task_observation_trial.call_count, 1)

    def test_report_does_not_mutate_and_keeps_semantic_success_unknown(self):
        task = self.started();before = self.snapshot()
        report = self.tasks.report(task['id'])
        self.assertEqual(report['result'], dict(motion='passed',capture='captured_unverified',
            controlSession='released',semanticMission='unknown',acceptedAsCompletionEvidence=False))
        self.assertEqual(report['task']['derivedState'], 'awaiting_reconciliation')
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.tasks.get(task['id'])['state'], 'accepted')

    def test_quarantined_native_state_is_blocked_even_before_task_recovery(self):
        task = self.started()
        self.execution['trial']['state'] = 'quarantined'
        before = self.snapshot()
        report = self.tasks.report(task['id'])
        self.assertEqual(report['task']['derivedState'], 'blocked')
        self.assertEqual(report['result']['controlSession'], 'unknown')
        self.assertEqual(report['result']['semanticMission'], 'unknown')
        self.assertEqual(before, self.snapshot())
        self.execution['trial'].update(state='horizontal', quarantined=True)
        self.assertEqual(self.tasks.report(task['id'])['task']['derivedState'], 'blocked')

    def test_strict_scene_ended_archive_reconciles_without_claiming_api_release(self):
        task = self.started()
        self.execution['trial'].update(state='interrupted_scene_ended', quarantined=False,
                                      apiReleaseConfirmed=False, groundStopConfirmed=False)
        self.execution['trial']['lastTelemetry'].update(landed=False, apiControl=True)
        self.execution['observationCapture'].update(state='unconfirmed', packet=None)
        result = self.tasks.reconcile(task['id'])
        self.assertEqual(result['state'], 'reconciled')
        self.assertEqual(result['reconciliation']['nativeState'], 'interrupted_scene_ended')
        self.assertFalse(self.tasks.marker.exists())
        report = self.tasks.report(task['id'])
        self.assertEqual(report['task']['derivedState'], 'ended_unconfirmed')
        self.assertEqual(report['result']['motion'], 'interrupted_scene_ended')
        self.assertEqual(report['result']['capture'], 'unconfirmed')
        self.assertEqual(report['result']['controlSession'], 'unknown')
        self.assertEqual(report['result']['semanticMission'], 'unknown')

    def test_unknown_ground_or_api_confirmation_never_releases_display_control(self):
        task = self.started()
        for key in ('apiReleaseConfirmed','groundStopConfirmed'):
            old = self.execution['trial'].pop(key)
            self.assertEqual(self.tasks.report(task['id'])['result']['controlSession'], 'unknown')
            self.execution['trial'][key] = old
        self.execution['trial']['lastTelemetry']['apiControl'] = True
        self.assertEqual(self.tasks.report(task['id'])['result']['controlSession'], 'unknown')

    def test_report_rejects_cross_run_profile_executor_and_capture_binding(self):
        task = self.started();original = copy.deepcopy(self.execution)
        variations = [lambda v:v['trial'].update(runId='vertical-'+'6'*32),
                      lambda v:v['trial']['horizontalAuthorization']['reference'].update(artifactSha256='c'*64),
                      lambda v:v['trial']['grant']['binding'].update(executorInstance='foreign'),
                      lambda v:v['observationCapture'].update(runId='vertical-'+'6'*32),
                      lambda v:v['observationCapture'].update(binding={}),
                      lambda v:v['observationCapture'].update(ownerInstance='foreign-owner'),
                      lambda v:v['observationCapture']['packet'].update(binding={}),
                      lambda v:v['observationCapture']['packet'].update(missionId='fake-mission')]
        for change in variations:
            self.execution = copy.deepcopy(original);change(self.execution)
            with self.subTest(change=change), self.assertRaises(ValueError):self.tasks.report(task['id'])

    def test_abort_only_records_request_not_stopped_or_grounded(self):
        task = self.started();self.execution['trial']['state'] = 'horizontal'
        task = self.tasks.abort(task['id'], dict(requestId='abort-one'))
        self.assertEqual(task['state'], 'abort_requested')
        self.runtime.abort_vertical_trial.assert_called_once_with(RUN)
        self.assertEqual(self.tasks.report(task['id'])['result']['controlSession'], 'unknown')
        self.assertEqual(task['abortRequestId'], 'abort-one')
        self.tasks.abort(task['id'], dict(requestId='abort-two'));self.runtime.abort_vertical_trial.assert_called_once()

    def test_abort_receipt_error_is_unconfirmed_and_no_auto_retry(self):
        task = self.started();self.runtime.abort_vertical_trial.side_effect = TimeoutError()
        record = self.tasks.abort(task['id'], dict(requestId='abort-one'))
        self.assertEqual(record['abortError'], 'TimeoutError')
        self.assertEqual(record['state'], 'abort_requested')
        self.tasks.abort(task['id'], dict(requestId='abort-two'));self.runtime.abort_vertical_trial.assert_called_once()

    def test_recover_marks_interrupted_without_sdk_or_replaying_and_is_idempotent(self):
        task = self.started();self.runtime.session = 'owner-two'
        self.assertEqual(self.tasks.recover(), [task['id']])
        before = self.snapshot();self.assertEqual(self.tasks.recover(), [task['id']])
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.tasks.get(task['id'])['state'], 'interrupted')
        self.assertEqual(self.runtime.start_task_observation_trial.call_count, 1)
        self.runtime.horizontal_observation_report.assert_not_called();self.runtime.abort_vertical_trial.assert_not_called()

    def test_reconcile_is_explicit_idempotent_and_does_not_change_native_records(self):
        task = self.started();self.runtime.session = 'owner-two';self.tasks.recover()
        record = self.tasks.reconcile(task['id'])
        self.assertEqual(record['state'], 'reconciled');self.assertFalse(self.tasks.marker.exists())
        before = self.snapshot()
        self.assertEqual(self.tasks.reconcile(task['id']), record)
        self.assertEqual(before, self.snapshot());self.assertEqual(self.tasks.pending(), [])
        report = self.tasks.report(task['id'])
        self.assertEqual(report['task']['derivedState'], 'completed_unverified')
        self.assertEqual(report['result']['semanticMission'], 'unknown')

    def test_reconcile_live_or_unconfirmed_worker_or_marker_is_blocked(self):
        task = self.started()
        self.execution['trial']['state'] = 'horizontal'
        with self.assertRaises(Conflict):self.tasks.reconcile(task['id'])
        self.execution['trial']['state'] = 'passed'
        self.execution['observationCapture']['usageRecovery']['workerExitConfirmed'] = False
        with self.assertRaises(Conflict):self.tasks.reconcile(task['id'])
        self.execution['observationCapture']['usageRecovery']['workerExitConfirmed'] = True
        (self.root / 'motion_capture_unresolved.json').write_text('{}')
        with self.assertRaises(Conflict):self.tasks.reconcile(task['id'])
        self.assertTrue(self.tasks.marker.exists())

    def test_foreign_marker_is_neither_overwritten_nor_deleted(self):
        task = self.started();marker = json.loads(self.tasks.marker.read_bytes())
        marker['ownerInstance'] = 'foreign-owner';self.tasks.marker.write_text(json.dumps(marker))
        before = self.tasks.marker.read_bytes()
        with self.assertRaises(Conflict):self.tasks.reconcile(task['id'])
        self.assertEqual(before, self.tasks.marker.read_bytes())
        self.runtime.session = 'owner-two'
        with self.assertRaises(Conflict):self.tasks.recover()
        self.assertEqual(before, self.tasks.marker.read_bytes())

    def test_reconcile_recovers_marker_unlink_interruption_without_duplicate_event(self):
        task = self.started();original = Path.unlink
        def broken(path, *args, **kwargs):
            if path == self.tasks.marker:raise OSError('delete temporarily denied')
            return original(path, *args, **kwargs)
        with patch.object(Path, 'unlink', broken):
            with self.assertRaises(OSError):self.tasks.reconcile(task['id'])
        count = len(self.tasks.get(task['id'])['events'])
        self.tasks.reconcile(task['id'])
        self.assertFalse(self.tasks.marker.exists())
        self.assertEqual(len(self.tasks.get(task['id'])['events']), count)

    def test_contract_tampering_or_invalid_ids_fail_closed(self):
        task = self.draft();path = self.tasks._path(task['id'])
        raw = json.loads(path.read_bytes());raw['contract']['operations'][1]['displacementMeters']['x'] = 4.
        path.write_text(json.dumps(raw))
        with self.assertRaises(ValueError):self.tasks.get(task['id'])
        for value in ('../state', 'observation-task-xxx', RUN):
            with self.assertRaises(ValueError):self.tasks.get(value)

    def test_symlinked_task_directory_is_rejected_without_reading_target(self):
        # Simulate either Windows reparse/symlink behavior without requiring elevated creation rights.
        with patch.object(Path, 'is_symlink', side_effect=lambda: False):
            self.assertEqual(self.tasks.list(), [])
        with patch.object(Path, 'is_symlink', return_value=True):
            with self.assertRaises(ValueError):ObservationTasks(self.runtime)


if __name__ == '__main__':
    unittest.main()
