"""Finite observation task wire checks; temporary data and fake dispatch only.

The HTTP server and task persistence are real.  No SDK, worker, online parser or
flight action is invoked by these fixtures.
"""
import copy
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import Mock, patch

if sys.version_info[:2] == (3, 8):
    import autms_runtime.executor_server

from autms_runtime.engine import Runtime
from autms_runtime.server import handler
from autms_runtime.store import Conflict


ROOT = Path(__file__).resolve().parents[1]
RUN = 'vertical-' + '2' * 32
PROFILE = 'horizontal-' + '3' * 32


def payload(**changes):
    result = dict(template='checkpoint_rgbd_return_v1',
        profileReference=dict(profileId=PROFILE, artifactSha256='b' * 64,
                              expectedExecutorInstance='executor-fixture'),
        landingPolicy='return_and_land')
    result.update(changes)
    return result


class ObservationTaskHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.runtime = Runtime(ROOT, self.temp.name, capture=lambda record: None)
        self.maintenance = patch('autms_runtime.engine.maintenance_active', return_value=False)
        self.maintenance.start()
        self.dispatch_count = 0
        self.dispatch_error = None
        self.accept_then_error = False
        self.release = threading.Event()
        self.beat = threading.Event()
        self.credential = dict(runId=RUN, executorInstance='executor-fixture',
            state='queued', scope='native_horizontal_out_and_back_trial_only',
            captureMode='checkpoint_rgbd_once')

        def dispatch(value, on_accepted):
            self.dispatch_count += 1
            self.sent = copy.deepcopy(value)
            if self.dispatch_error is not None and not self.accept_then_error:
                raise self.dispatch_error
            on_accepted(copy.deepcopy(self.credential))
            if self.dispatch_error is not None:
                raise self.dispatch_error
            return copy.deepcopy(self.credential)

        self.dispatch_patch = patch.object(self.runtime, 'start_task_observation_trial',
                                           side_effect=dispatch, create=True)
        self.dispatch = self.dispatch_patch.start()
        self.executor = patch.object(self.runtime, 'executor_request',
            side_effect=AssertionError('This fixture must not invoke executor RPC')).start()
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), handler(self.runtime))
        self.worker = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=.01), daemon=True)
        self.worker.start()
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.url = 'http://127.0.0.1:%s/api/runtime/' % self.server.server_port

    def tearDown(self):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.worker.join(2)
        self.runtime.close()
        patch.stopall()
        self.temp.cleanup()

    def real_dispatch_with_fake_executor(self):
        """Use the actual coordinator while keeping every downstream RPC fake."""
        self.dispatch_patch.stop()
        self.native_calls = []
        def request(route, value=None, **kwargs):
            self.native_calls.append((route, copy.deepcopy(value)))
            if route == 'horizontal-observation-trial/start':
                return dict(self.credential, token='private-native-token', ownerInstance=self.runtime.session)
            if route == 'vertical-trial/heartbeat':
                self.beat.set()
                return dict(active=not self.release.is_set(), runId=RUN, state='horizontal')
            if route == 'vertical-trial':
                return dict(runId=RUN, active=True, state='horizontal',
                            captureMode='checkpoint_rgbd_once')
            if route == 'vertical-trial/abort':
                return dict(runId=RUN, active=True, state='stopping')
            raise AssertionError('Unexpected fake RPC: ' + route)
        self.runtime.executor_request.side_effect = request

    def request(self, route, value=None, raw=None, content_type='application/json'):
        body = raw if raw is not None else None if value is None else json.dumps(value).encode('utf-8')
        request = urllib.request.Request(self.url + route, data=body,
            headers={'Content-Type': content_type})
        try:
            with self.http.open(request, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as failure:
            return failure.code, json.loads(failure.read())

    def create(self, **changes):
        code, record = self.request('observation-tasks', payload(**changes))
        self.assertEqual(code, 201, record)
        return record

    def start(self, record, request_id='start-request-1'):
        return self.request('observation-tasks/' + record['id'] + '/start',
                            dict(requestId=request_id))

    def test_create_list_read_are_offline_and_keep_old_missions_unchanged(self):
        old = self.runtime.create(dict(text='施工路口', parser='offline'))
        before = self.runtime.store.get(old['id'])
        record = self.create()
        self.assertEqual(record['source'], 'observation_task')
        self.assertIsNone(record['runId'])
        self.assertEqual(record['contract']['landingPolicy'], 'return_and_land')
        self.assertEqual(record['contract']['profileReference'], payload()['profileReference'])
        self.assertEqual(self.request('observation-tasks/' + record['id']), (200, record))
        code, listing = self.request('observation-tasks')
        self.assertEqual(code, 200)
        self.assertEqual([item['id'] for item in listing['tasks']], [record['id']])
        self.assertEqual(self.runtime.store.get(old['id']), before)
        self.assertEqual(len(self.runtime.store.list()), 1)
        self.assertEqual(self.dispatch_count, 0)
        self.executor.assert_not_called()

    def test_http_requires_json_object_and_exact_contract_fields(self):
        for raw, content_type in ((b'{}', 'text/plain'), (b'[]', 'application/json'),
                                  (b'{broken', 'application/json')):
            with self.subTest(raw=raw):
                self.assertEqual(self.request('observation-tasks', raw=raw, content_type=content_type)[0], 400)
        for extra in (dict(telemetry={'landed': True}), dict(executionEligible=True),
                      dict(template='free_flight_v1'), dict(captureBudget={'maxFrames': 2}),
                      dict(profileReference=dict(payload()['profileReference'], origin={'x': 0}))):
            with self.subTest(extra=extra):
                self.assertEqual(self.request('observation-tasks', payload(**extra))[0], 400)
        self.assertEqual(self.runtime.store.list(), [])
        self.assertEqual(self.dispatch_count, 0)
        self.executor.assert_not_called()

    def test_no_landing_is_saved_as_blocked_and_never_dispatched(self):
        record = self.create(landingPolicy='no_landing')
        self.assertEqual(record['state'], 'blocked')
        self.assertEqual(record['contract']['landingPolicy'], 'no_landing')
        self.assertEqual(self.start(record)[0], 409)
        self.assertEqual(self.dispatch_count, 0)
        self.assertEqual(self.runtime.store.list(), [])

    def test_start_binds_real_reference_once_and_repeat_cannot_duplicate_dispatch(self):
        record = self.create()
        code, started = self.start(record)
        self.assertEqual(code, 202, started)
        self.assertEqual(started['runId'], RUN)
        self.assertEqual(started['state'], 'accepted')
        for request_id in ('start-request-1', 'different-client-retry'):
            code, repeated = self.start(record, request_id)
            self.assertEqual(code, 202, repeated)
            self.assertEqual(repeated['runId'], RUN)
        self.assertEqual(self.dispatch_count, 1)
        self.assertEqual(self.sent['profileId'], PROFILE)
        self.assertEqual(self.sent['captureBudget']['maxFrames'], 1)
        self.assertEqual(self.runtime.store.list(), [])
        self.assertNotIn('token', json.dumps(started))

    def test_start_does_not_accept_client_control_or_accounting_overrides(self):
        record = self.create()
        path = 'observation-tasks/' + record['id'] + '/start'
        for body in ({}, dict(requestId=True), dict(requestId='start-one', apiReleased=True),
                     dict(requestId='start-one', profileReference=payload()['profileReference'])):
            with self.subTest(body=body):
                self.assertEqual(self.request(path, body)[0], 400)
        self.assertEqual(self.dispatch_count, 0)

    def test_actual_runtime_persists_acceptance_before_capture_and_keeps_heartbeat_private(self):
        record = self.create()
        self.real_dispatch_with_fake_executor()
        def begin(state, budget):
            saved = self.runtime.observation_tasks.get(record['id'])
            self.assertEqual(saved['state'], 'accepted')
            self.assertEqual(saved['runId'], state['runId'])
            marker = self.runtime.store.root / 'observation_task_dispatch_unresolved.json'
            self.assertTrue(marker.is_file())
            self.assertEqual(json.loads(marker.read_text(encoding='utf-8'))['runId'], RUN)
            self.assertEqual(budget['maxFrames'], 1)
        with patch.object(self.runtime.motion_observations, 'begin', side_effect=begin) as capture:
            code, started = self.start(record)
            self.assertEqual(code, 202, started)
            self.assertTrue(self.beat.wait(1))
            self.assertEqual(self.start(record, 'retry-after-callback')[0], 202)
        capture.assert_called_once()
        starts = [value for route, value in self.native_calls if route == 'horizontal-observation-trial/start']
        self.assertEqual(len(starts), 1)
        self.assertEqual(starts[0]['ownerInstance'], self.runtime.session)
        heartbeats = [value for route, value in self.native_calls if route == 'vertical-trial/heartbeat']
        self.assertTrue(heartbeats)
        self.assertEqual(heartbeats[0]['token'], 'private-native-token')
        self.assertNotIn('private-native-token', json.dumps(started))
        self.assertEqual(self.runtime.store.list(), [])

    def test_actual_runtime_capture_initialization_failure_keeps_exact_run_and_requests_abort(self):
        record = self.create()
        self.real_dispatch_with_fake_executor()
        with patch.object(self.runtime.motion_observations, 'begin', side_effect=OSError('synthetic setup failure')):
            self.start(record)
        saved = self.runtime.observation_tasks.get(record['id'])
        self.assertEqual(saved['runId'], RUN)
        aborts = [value for route, value in self.native_calls if route == 'vertical-trial/abort']
        self.assertEqual(len(aborts), 1)
        self.assertEqual(aborts[0]['runId'], RUN)
        self.assertEqual(aborts[0]['token'], 'private-native-token')
        self.start(record, 'do-not-repeat-after-setup-failed')
        self.assertEqual(sum(route == 'horizontal-observation-trial/start' for route, _ in self.native_calls), 1)
        self.assertEqual(self.runtime.store.list(), [])

    def test_actual_runtime_failed_acceptance_write_aborts_same_run_without_starting_capture(self):
        record = self.create()
        self.real_dispatch_with_fake_executor()
        tasks = self.runtime.observation_tasks
        save = tasks._save
        def interrupted(task, kind, **fields):
            if kind == 'native_run_accepted':
                raise OSError('synthetic accepted callback write interruption')
            return save(task, kind, **fields)
        with patch.object(tasks, '_save', side_effect=interrupted), \
                patch.object(self.runtime.motion_observations, 'begin') as capture:
            self.start(record)
        saved = tasks.get(record['id'])
        self.assertEqual(saved['state'], 'dispatch_unknown')
        self.assertIsNone(saved['runId'])
        self.assertTrue((self.runtime.store.root / 'observation_task_dispatch_unresolved.json').exists())
        capture.assert_not_called()
        aborts = [value for route, value in self.native_calls if route == 'vertical-trial/abort']
        self.assertEqual(len(aborts), 1)
        self.assertEqual(aborts[0]['runId'], RUN)
        self.assertEqual(self.runtime.store.list(), [])

    def test_ambiguous_dispatch_blocks_new_actions_and_health_reports_pending(self):
        record = self.create()
        self.dispatch_error = TimeoutError('synthetic delivery unknown')
        self.start(record)
        code, saved = self.request('observation-tasks/' + record['id'])
        self.assertEqual(code, 200)
        self.assertEqual(saved['state'], 'dispatch_unknown')
        self.assertIsNone(saved['runId'])
        self.start(record, 'client-retry-must-not-send')
        self.assertEqual(self.dispatch_count, 1)
        code, health = self.request('health')
        self.assertEqual(code, 200)
        self.assertTrue(health['capabilities']['boundedObservationTasks'])
        self.assertFalse(health['capabilities']['flight'])
        self.assertTrue(health['observationTaskRecoveryPending'])
        self.assertEqual(self.request('missions', dict(text='新任务', parser='offline'))[0], 409)
        self.assertEqual(self.request('horizontal-observation-trials', dict(
            profileId=PROFILE, artifactSha256='b'*64, expectedExecutorInstance='executor-fixture'))[0], 409)
        self.executor.assert_not_called()

    def test_accepted_callback_is_durable_when_following_capture_setup_fails(self):
        record = self.create()
        self.accept_then_error = True
        self.dispatch_error = Conflict('synthetic capture reservation failure')
        self.start(record)
        code, saved = self.request('observation-tasks/' + record['id'])
        self.assertEqual(code, 200)
        self.assertEqual(saved['runId'], RUN)
        self.start(record, 'another-retry')
        self.assertEqual(self.dispatch_count, 1)

    def test_draft_report_does_not_invent_a_motion_capture_or_semantic_success(self):
        record = self.create()
        code, report = self.request('observation-tasks/' + record['id'] + '/report')
        self.assertEqual(code, 200, report)
        self.assertEqual(report['task']['id'], record['id'])
        self.assertIsNone(report['execution'])
        self.assertIsNone(report['observationCapture'])
        self.assertEqual(report['result']['semanticMission'], 'unknown')
        self.assertNotEqual(report['result']['motion'], 'passed')
        self.executor.assert_not_called()

    def native_report(self, **trial_changes):
        trial = dict(runId=RUN, state='passed', captureMode='checkpoint_rgbd_once',
            horizontalAuthorization=dict(reference=dict(id=PROFILE, artifactSha256='b' * 64)),
            grant=dict(binding=dict(executorInstance='executor-fixture')),
            apiReleaseConfirmed=True, groundStopConfirmed=True,
            lastTelemetry=dict(landed=True, apiControl=False, speed=0.))
        trial.update(trial_changes)
        return dict(trial=trial, events=[], missionSuccess='unknown',
            acceptedAsCompletionEvidence=False,
            observationCapture=dict(runId=RUN, state='captured_unverified', packet=None,
                ownerInstance=self.runtime.session, binding=copy.deepcopy(trial['grant']['binding'])))

    def test_report_separates_motion_capture_control_release_and_unknown_semantics(self):
        record = self.create()
        self.assertEqual(self.start(record)[0], 202)
        raw = self.native_report()
        with patch.object(self.runtime, 'horizontal_observation_report', return_value=raw):
            code, report = self.request('observation-tasks/' + record['id'] + '/report')
        self.assertEqual(code, 200, report)
        self.assertEqual(report['execution']['trial']['runId'], RUN)
        self.assertEqual(report['result']['motion'], 'passed')
        self.assertEqual(report['result']['capture'], 'captured_unverified')
        self.assertEqual(report['result']['controlSession'], 'released')
        self.assertEqual(report['result']['semanticMission'], 'unknown')
        self.assertFalse(report['acceptedAsCompletionEvidence'])
        self.assertEqual(self.runtime.store.list(), [])

    def test_report_rejects_another_run_instead_of_using_its_success(self):
        record = self.create()
        self.assertEqual(self.start(record)[0], 202)
        raw = self.native_report(runId='vertical-' + '9' * 32)
        with patch.object(self.runtime, 'horizontal_observation_report', return_value=raw):
            code, report = self.request('observation-tasks/' + record['id'] + '/report')
        self.assertIn(code, (400, 409), report)
        self.assertNotIn('result', report)
        self.assertEqual(self.dispatch_count, 1)

    def test_reconcile_rejects_facts_and_never_restarts_an_unknown_dispatch(self):
        record = self.create()
        self.dispatch_error = TimeoutError('synthetic unknown')
        self.start(record)
        path = 'observation-tasks/' + record['id'] + '/reconcile'
        self.assertEqual(self.request(path, dict(landed=True, apiReleased=True))[0], 400)
        self.request(path, {})
        self.assertEqual(self.dispatch_count, 1)
        self.assertTrue(self.request('health')[1]['observationTaskRecoveryPending'])
        self.executor.assert_not_called()

    def test_wrong_task_identifier_does_not_read_or_submit_another_run(self):
        record = self.create()
        other = 'observation-task-' + 'f' * 32
        for suffix in ('', '/report'):
            with self.subTest(suffix=suffix):
                self.assertIn(self.request('observation-tasks/' + other + suffix)[0], (400, 404))
        self.assertEqual(self.request('observation-tasks/' + record['id'])[1], record)
        self.assertEqual(self.dispatch_count, 0)


if __name__ == '__main__':
    unittest.main()
