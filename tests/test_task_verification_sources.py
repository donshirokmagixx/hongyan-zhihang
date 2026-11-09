"""Adapter source checks with temporary real artifacts and synthetic task records.

No simulator, real labels or models are used. Native fixtures mock the archived
report and ledger reader; they are not an end-to-end native-ledger validation.
The production artifact handler, real files, identities and hashes are exercised.
"""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock,patch
import uuid

if sys.version_info[:2]==(3,8):
    import autms_runtime.executor_server

import numpy as np
from PIL import Image

from autms_runtime.artifacts import sha256
from autms_runtime.configuration import capture_context,resolve_configuration
from autms_runtime.engine import Runtime
from autms_runtime.store import Conflict
from autms_runtime.task_verification import TaskVerifications


ROOT=Path(__file__).resolve().parents[1]
START='2026-11-06T00:00:00+00:00'
CAPTURE='2026-11-06T00:00:01+00:00'
FINISH='2026-11-06T00:00:02+00:00'
EARLY='2026-11-06T00:00:03+00:00'
LATE='2026-11-06T00:00:10+00:00'


def raw(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False).encode('utf-8')
def nodes(report):return {n['nodeId']:n for n in report['evaluation']['nodes']}


class VerificationSourceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.runtime=Runtime(ROOT,self.temp.name,capture=Mock(side_effect=AssertionError('No collection is authorized')))
        self.addCleanup(self.runtime.close)
        self.verifier=TaskVerifications(self.runtime,clock=lambda:EARLY)
        self.record,self.packet=self.make_mission()
        self.source=dict(kind='mission',id=self.record['id'],runId=self.record['runId'])

    def make_mission(self,text='检查施工路口，不要降落',task_index=0):
        profile=resolve_configuration(ROOT,'city_readonly_rgbd640_v1')
        profile['sensor'].update(width=8,height=8)
        with patch('autms_runtime.engine.resolve_configuration',return_value=profile),patch('autms_runtime.store.now',return_value=START):
            created=self.runtime.create(dict(text=text,parser='offline',runConfigId=profile['id']))
            record,started=self.runtime.store.start(created['id'])
            self.assertTrue(started)
            if task_index:
                record=self.runtime.store.change(record['id'],'synthetic_target_index',taskIndex=task_index)
        context=capture_context(record)
        oid='obs-'+uuid.uuid4().hex
        folder=self.runtime.store.root/'missions'/record['id']/'observations'/oid;folder.mkdir(parents=True)
        image=folder/'rgb.png';depth=folder/'depth_planar.npy'
        Image.new('RGB',(8,8),(24,42,63)).save(image)
        np.save(depth,np.full((8,8),2.,dtype=np.float32),allow_pickle=False)
        packet=dict(context,observationId=oid,sourceMode='synthetic_fixture',clockSessionId='synthetic-clock',
            sensorTimestampNs='1000000000',depthTimestampNs='1000000000',receivedMonotonicNs=10,
            imageRef=str(image),depthRef=str(depth),sha256=sha256(image),depthSha256=sha256(depth),
            intrinsics=dict(width=8,height=8),evidenceState='unknown',calibration='not_calibrated')
        (folder/'metadata.json').write_bytes(raw(packet))
        with patch('autms_runtime.store.now',return_value=CAPTURE):
            self.runtime.store.change(record['id'],'observation_captured',packet,observationCount=1,latestObservation=packet)
        with patch('autms_runtime.store.now',return_value=FINISH):
            record=self.runtime.store.change(record['id'],'synthetic_fixture_finished',state='unconfirmed')
            self.runtime.store.release(record['id'])
        return record,packet

    def snapshot(self,source=None,stamp=EARLY,previous=None):
        self.verifier.clock=lambda:stamp
        request=dict(requestId='source-fixture-'+uuid.uuid4().hex,source=source or self.source)
        if previous:request['previousVerificationId']=previous
        return self.verifier.create(request)

    def add_diagnostic(self,record=None,packet=None):
        record=record or self.record;packet=packet or self.packet
        result={k:copy.deepcopy(v) for k,v in packet.items() if k in (
            'missionId','runId','observationId','taskVersion','planVersion','sceneVersion','mapVersion',
            'sensorVersion','homeVersion','runConfigId','runConfigDigest','commandVersion','taskIndex',
            'clockSessionId','sensorTimestampNs')}
        result.update(backend='grounding_dino',controlEligible=False,visualGoalVerified='unknown',
            acceptedAsCompletionEvidence=False,sourceImageSha256=packet['sha256'],calibrated=False,
            detections=[dict(label='synthetic candidate',score=.999,box=[0,0,4,4])])
        path=Path(packet['imageRef']).parent/'synthetic_diagnostic.json';path.write_bytes(raw(result))
        result.update(artifactRef=str(path),artifactSha256=sha256(path))
        with patch('autms_runtime.store.now',return_value=FINISH):
            self.runtime.store.change(record['id'],'perception_diagnostic',result)

    def rewrite_observation_event(self,**changes):
        with self.runtime.store.connect() as db:
            row=db.execute("SELECT seq,payload FROM events WHERE mission_id=? AND kind='observation_captured'",(self.record['id'],)).fetchone()
            packet=json.loads(row[1]);packet.update(changes)
            db.execute('UPDATE events SET payload=? WHERE seq=?',(json.dumps(packet),row[0]))

    def test_real_files_support_capture_history_but_not_expired_current_state(self):
        early=self.snapshot();late=self.snapshot(stamp=LATE,previous=early['verificationId'])
        self.assertEqual(nodes(early)['capture']['state'],'satisfied')
        self.assertEqual(nodes(early)['current_observation']['state'],'satisfied')
        self.assertEqual(nodes(late)['capture']['state'],'satisfied')
        self.assertEqual(nodes(late)['current_observation']['state'],'unknown')
        self.assertEqual(late['comparison']['changedNodeIds'],['current_observation'])
        self.assertEqual(late['comparison']['impact']['evidenceAffectedNodeIds'],['current_observation'])
        self.assertEqual(late['semanticSummary']['state'],'unknown')

    def test_llm_target_flags_old_success_and_uncalibrated_diagnostic_do_not_verify_goal(self):
        contract=copy.deepcopy(self.record['contract']);contract.update(sourceMode='llm_structured',semanticReviewRequired=False)
        contract['targets'][0]['state']='satisfied'
        with patch('autms_runtime.store.now',return_value=FINISH):
            self.runtime.store.change(self.record['id'],'synthetic_success_claim',contract=contract,
                result=dict(missionSuccess='succeeded',visualGoalVerified='satisfied'))
        self.add_diagnostic()
        report=self.snapshot();g={n['nodeId']:n for n in report['graph']['nodes']}
        semantic=[n for n in report['evaluation']['nodes'] if g[n['nodeId']]['requiresCalibration']]
        self.assertTrue(semantic)
        self.assertTrue(all(n['state']!='satisfied' for n in semantic))
        self.assertEqual(report['evaluation']['overallState'],'unknown')
        self.assertEqual(report['semanticSummary']['state'],'unknown')
        self.assertFalse(report['acceptedAsCompletionEvidence'])

    def test_observation_cross_run_sensor_and_type_corruption_is_rejected(self):
        for changes in [dict(runId='run-'+'f'*32),dict(sensorVersion='different'),dict(taskVersion=True)]:
            original=self.runtime.store.events(self.record['id'])
            with self.subTest(changes=changes):
                self.rewrite_observation_event(**changes)
                with self.assertRaises(ValueError):self.snapshot()
                with self.runtime.store.connect() as db:
                    event=next(e for e in original if e['eventType']=='observation_captured')
                    db.execute('UPDATE events SET payload=? WHERE seq=?',(json.dumps(event['payload']),event['seq']))

    def test_missing_or_hash_corrupt_source_artifacts_remain_unknown_with_issue(self):
        path=Path(self.packet['imageRef']);original=path.read_bytes()
        for problem in ('missing','corrupt'):
            with self.subTest(problem=problem):
                if problem=='missing':path.unlink()
                else:path.write_bytes(b'corrupt synthetic image')
                report=self.snapshot()
                self.assertEqual(nodes(report)['capture']['state'],'unknown')
                self.assertTrue(any(v['code']=='observation_artifact_unavailable' for v in report['sourceIssues']))
                path.write_bytes(original)

    def test_missing_depth_is_not_silently_replaced_by_rgb_only_success(self):
        Path(self.packet['depthRef']).unlink()
        report=self.snapshot()
        self.assertEqual(nodes(report)['capture']['state'],'unknown')
        self.assertTrue(report['sourceIssues'])

    def test_event_prefix_does_not_see_a_later_observation(self):
        report=self.snapshot(stamp=START)
        self.assertEqual(nodes(report)['capture']['state'],'unknown')
        self.assertEqual(nodes(report)['current_observation']['state'],'blocked')
        self.assertFalse(report['evidence'])

    def test_source_change_after_read_is_rejected_without_saving_snapshot(self):
        original=self.verifier._mission
        def changing(*args):
            value=original(*args)
            Path(self.packet['imageRef']).write_bytes(b'changed after read')
            return value
        with patch.object(self.verifier,'_mission',side_effect=changing),self.assertRaises(Conflict):self.snapshot()
        self.assertFalse(list(self.verifier.directory.glob('*.json')))

    def test_diagnostic_is_attached_to_its_packet_target_index(self):
        other=next(p['display_name'] for p in self.runtime.knowledge.pois if p['display_name']!='施工路口')
        record,packet=self.make_mission('施工路口，然后前往'+other,task_index=1)
        self.assertEqual(len(record['contract']['targets']),2)
        self.add_diagnostic(record,packet)
        report=self.snapshot(dict(kind='mission',id=record['id'],runId=record['runId']))
        identities=[n['nodeId'] for n in report['graph']['nodes'] if n['predicate']=='target_identity_verified']
        diagnostics=[e for e in report['evidence'] if e['authority']=='diagnostic']
        self.assertEqual([e['nodeId'] for e in diagnostics],[identities[1]])

    def native_fixture(self):
        run='vertical-'+uuid.uuid4().hex
        reference=dict(profileId='horizontal-'+'2'*32,artifactSha256='a'*64,expectedExecutorInstance='fixture-executor')
        task=self.runtime.observation_tasks.create(dict(template='checkpoint_rgbd_return_v1',profileReference=reference,landingPolicy='return_and_land'))
        task=self.runtime.observation_tasks._save(task,'synthetic_fixture_reconciled',state='reconciled',runId=run,
            ownerInstance='fixture-owner',startRequestId='synthetic-start',dispatchAttempted=True,
            acceptedReceipt=dict(runId=run,executorInstance=reference['expectedExecutorInstance'],captureMode='checkpoint_rgbd_once'))
        binding=dict(executorInstance=reference['expectedExecutorInstance'],runId=run,commandId='command-synthetic',
            planSha256='b'*64,sceneGeneration=dict(pid=1,creationTicks='123',executable=str(ROOT/'synthetic-scene-only.exe')))
        packet=dict(ownerKind='motion_trial',runId=run,observationId='obs-'+uuid.uuid4().hex,windowId='window-synthetic',
            binding=copy.deepcopy(binding),intrinsics=dict(width=640,height=360),evidenceState='unknown',calibration='not_calibrated')
        capfolder=self.runtime.store.root/'motion_captures'/run;obs=capfolder/'observations'/packet['observationId'];obs.mkdir(parents=True)
        Image.new('RGB',(640,360),(24,42,63)).save(obs/'rgb.png')
        np.save(obs/'depth_planar.npy',np.full((360,640),2.,dtype=np.float32),allow_pickle=False)
        packet.update(sha256=sha256(obs/'rgb.png'),depthSha256=sha256(obs/'depth_planar.npy'))
        (obs/'metadata.json').write_bytes(raw(packet))
        capture=dict(schemaVersion='1.0',runId=run,ownerInstance='fixture-owner',binding=copy.deepcopy(binding),
            state='captured_unverified',finalized=True,updatedAt=FINISH,packet=packet,
            usageRecovery=dict(state='reconciled',workerExitConfirmed=True))
        trial=dict(runId=run,state='passed',quarantined=False,captureMode='checkpoint_rgbd_once',
            horizontalAuthorization=dict(reference=dict(id=reference['profileId'],artifactSha256=reference['artifactSha256'])),
            grant=dict(binding=copy.deepcopy(binding),settingsSha256='c'*64),
            horizontalStatus=dict(checkpoint=dict(state='visited')),apiReleaseConfirmed=True,groundStopConfirmed=True,
            lastTelemetry=dict(landed=True,apiControl=False))
        events=[dict(runId=run,kind='capture_window_opened',recordedAt=CAPTURE,
                    window=dict(windowId=packet['windowId'],binding=copy.deepcopy(binding),state='open')),
                dict(runId=run,kind='horizontal_handoff',recordedAt='2026-11-06T00:00:04+00:00',originalHomeRetained=True,
                    stage=dict(binding=copy.deepcopy(binding),phase='home_confirmed',completed=True,stopConfirmed=True)),
                dict(runId=run,kind='trial_finished',recordedAt='2026-11-06T00:00:05+00:00',state='passed')]
        self.native=dict(trial=trial,events=events,observationCapture=capture,missionSuccess='unknown',acceptedAsCompletionEvidence=False)
        self.native_source=dict(kind='observation_task',id=task['id'],runId=run)
        self.native_folder=self.runtime.store.root/'vertical_trials'/run;self.native_folder.mkdir(parents=True)
        self.native_capture_folder=capfolder;self.native_obs=obs
        self.write_native()
        self.report_mock=patch.object(self.runtime,'horizontal_observation_report',side_effect=lambda _:copy.deepcopy(self.native))
        self.report_mock.start();self.addCleanup(self.report_mock.stop)
        ledger=patch.object(self.runtime.motion_observations,'read',side_effect=lambda _:copy.deepcopy(self.native['observationCapture']))
        ledger.start();self.addCleanup(ledger.stop)
        return self.native_source

    def write_native(self):
        (self.native_folder/'state.json').write_bytes(raw(self.native['trial']))
        (self.native_folder/'events.jsonl').write_bytes(b''.join(raw(e)+b'\n' for e in self.native['events']))
        capture=self.native['observationCapture']
        (self.native_capture_folder/'state.json').write_bytes(raw(capture))
        (self.native_capture_folder/'events.jsonl').write_bytes(raw(dict(seq=1,record=capture))+b'\n')

    def test_native_artifacts_and_events_support_only_operational_facts(self):
        source=self.native_fixture();report=self.snapshot(source,stamp=LATE)
        self.assertEqual([n['state'] for n in report['evaluation']['nodes']],['satisfied']*4)
        self.assertEqual(report['evaluation']['overallState'],'satisfied')
        self.assertEqual(report['semanticSummary']['state'],'unknown')
        self.assertFalse(report['acceptedAsCompletionEvidence']);self.assertEqual(report['subject'],'operational_flow')

    def test_native_passed_status_without_actual_events_cannot_verify_the_flow(self):
        source=self.native_fixture();self.native['events']=[];self.write_native()
        report=self.snapshot(source,stamp=LATE)
        self.assertEqual(report['evaluation']['overallState'],'unknown')
        self.assertTrue(all(n['factState']!='satisfied' for n in report['evaluation']['nodes']))

    def test_native_checkpoint_requires_the_exact_window_binding(self):
        source=self.native_fixture();original=copy.deepcopy(self.native)
        for change in ('command','binding-type'):
            self.native=copy.deepcopy(original)
            binding=self.native['events'][0]['window']['binding']
            if change=='command':binding['commandId']='different'
            else:binding['sceneGeneration']['pid']=True
            self.write_native()
            with self.subTest(change=change):
                report=self.snapshot(source,stamp=LATE)
                self.assertEqual(nodes(report)['checkpoint']['state'],'unknown')
                self.assertEqual(report['evaluation']['overallState'],'unknown')

    def test_native_home_handoff_requires_retained_original_home_and_verified_stage(self):
        source=self.native_fixture();original=copy.deepcopy(self.native)
        for changes in ('original-home','binding','binding-type','completion'):
            self.native=copy.deepcopy(original)
            if changes=='original-home':self.native['events'][1]['originalHomeRetained']=False
            elif changes=='binding':self.native['events'][1]['stage']['binding']['commandId']='different'
            elif changes=='binding-type':self.native['events'][1]['stage']['binding']['sceneGeneration']['pid']=True
            else:self.native['events'][1]['stage']['completed']=False
            self.write_native()
            with self.subTest(changes=changes):
                report=self.snapshot(source,stamp=LATE)
                self.assertEqual(nodes(report)['return']['factState'],'unknown')
                self.assertEqual(nodes(report)['release']['state'],'blocked')

    def test_native_release_requires_all_ground_and_api_flags_not_just_passed(self):
        source=self.native_fixture();original=copy.deepcopy(self.native)
        for field in ('apiReleaseConfirmed','groundStopConfirmed','landed','apiControl'):
            self.native=copy.deepcopy(original)
            if field in ('apiReleaseConfirmed','groundStopConfirmed'):self.native['trial'][field]=False
            else:self.native['trial']['lastTelemetry'][field]=field=='apiControl'
            self.write_native()
            with self.subTest(field=field):
                report=self.snapshot(source,stamp=LATE)
                self.assertEqual(nodes(report)['release']['factState'],'unknown')
                self.assertEqual(report['evaluation']['overallState'],'unknown')

    def test_native_metadata_and_image_corruption_do_not_verify_rgbd(self):
        source=self.native_fixture()
        for name in ('metadata.json','rgb.png'):
            path=self.native_obs/name;original=path.read_bytes();path.write_bytes(b'corrupt fixture')
            with self.subTest(name=name):
                report=self.snapshot(source,stamp=LATE)
                self.assertEqual(nodes(report)['rgbd']['factState'],'unknown')
                self.assertTrue(any(v['code']=='capture_artifact_unavailable' for v in report['sourceIssues']))
            path.write_bytes(original)

    def test_native_report_read_before_file_change_cannot_be_bound_to_new_hashes(self):
        source=self.native_fixture();returned=copy.deepcopy(self.native)
        def change_after_report(_):
            disk=copy.deepcopy(self.native['trial']);disk['apiReleaseConfirmed']=False
            (self.native_folder/'state.json').write_bytes(raw(disk))
            return copy.deepcopy(returned)
        with patch.object(self.runtime,'horizontal_observation_report',side_effect=change_after_report),self.assertRaises(Conflict):
            self.snapshot(source,stamp=LATE)
        self.assertFalse(list(self.verifier.directory.glob('*.json')))

    def test_native_capture_journal_and_projection_must_match_the_report(self):
        source=self.native_fixture();changed=copy.deepcopy(self.native['observationCapture']);changed['state']='unconfirmed'
        (self.native_capture_folder/'events.jsonl').write_bytes(raw(dict(seq=1,record=changed))+b'\n')
        with self.assertRaises(Conflict):self.snapshot(source,stamp=LATE)
        self.assertFalse(list(self.verifier.directory.glob('*.json')))

    def test_native_prefix_does_not_advance_to_future_return_or_release(self):
        source=self.native_fixture();report=self.snapshot(source,stamp='2026-11-06T00:00:01.500000+00:00')
        self.assertEqual(nodes(report)['checkpoint']['state'],'satisfied')
        self.assertEqual(nodes(report)['rgbd']['factState'],'unknown')
        self.assertEqual(nodes(report)['return']['factState'],'unknown')
        self.assertEqual(nodes(report)['release']['factState'],'unknown')

    def test_native_capture_from_another_run_is_rejected(self):
        source=self.native_fixture();self.native['observationCapture']['runId']='vertical-'+'f'*32
        self.write_native()
        with self.assertRaises(ValueError):self.snapshot(source,stamp=LATE)

    def test_native_capture_and_packet_bindings_are_type_sensitive(self):
        source=self.native_fixture();original=copy.deepcopy(self.native)
        for owner in ('capture','packet'):
            self.native=copy.deepcopy(original)
            capture=self.native['observationCapture']
            target=capture if owner=='capture' else capture['packet']
            target['binding']['sceneGeneration']['pid']=True
            if owner=='packet':(self.native_obs/'metadata.json').write_bytes(raw(capture['packet']))
            self.write_native()
            with self.subTest(owner=owner),self.assertRaises(ValueError):self.snapshot(source,stamp=LATE)


if __name__=='__main__':unittest.main()
