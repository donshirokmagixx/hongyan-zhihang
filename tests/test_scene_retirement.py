"""Ended-world retirement with disposable files/real locks and fake OS facts."""
from contextlib import contextmanager
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

if sys.version_info[:2]==(3,8):
    import autms_runtime.executor_server

from autms_runtime import scene_retirement as entry
from autms_runtime.control_lock import ControlBusy,workspace_lock
from autms_runtime.data_lock import DataBusy,DataLock
from autms_runtime.store import Store


RUN='vertical-'+'a'*32
SCENE=dict(pid=1234,creationTicks='134376252555314495',executable='e:/scene/cityenviron.exe')


class FakeProcess:
    def __init__(self,identity,exited=False):self.value=identity;self.stopped=exited
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def identity(self):return copy.deepcopy(self.value)
    def exited(self):return self.stopped


class SceneRetirementTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.workspace=Path(self.temp.name);self.root=self.workspace/'research/mainline_20261020/runtime_data'
        self.store=Store(self.root);self.folder=self.root/'vertical_trials'/RUN;self.folder.mkdir(parents=True)
        self.marker=self.root/'vertical_trial_unresolved.json';self.state_path=self.folder/'state.json'
        self.events_path=self.folder/'events.jsonl';self.archive=self.folder/'scene_end_archive'
        bound=dict(executorInstance='old-executor',runId=RUN,commandId='vertical-command',planSha256='b'*64,sceneGeneration=SCENE)
        sample=dict(sensorTimestampNs='12345',position=dict(x=0.,y=0.,z=1.6127),speed=0.,apiControl=True,landed=False)
        self.state=dict(runId=RUN,state='quarantined',quarantined=True,reason='landing_not_confirmed',
            grant=dict(binding=bound,scope='native_vertical_trial_only'),lastTelemetry=sample,
            apiReleaseConfirmed=False,targetReached=True,maxHeightMeters=2.813,commandsSent=13)
        raw=json.dumps(self.state,ensure_ascii=False,indent=2).encode()
        self.marker.write_bytes(raw);self.state_path.write_bytes(raw)
        rows=[dict(kind='trial_reserved',runId=RUN),dict(kind='telemetry',runId=RUN,sample=sample),dict(kind='quarantined',runId=RUN,reason='landing_not_confirmed')]
        self.events_path.write_bytes(b''.join(json.dumps(row).encode()+b'\n' for row in rows))
        self.initial_marker=self.marker.read_bytes();self.initial_state=self.state_path.read_bytes();self.initial_events=self.events_path.read_bytes()
        self.marker_sha=hashlib.sha256(self.initial_marker).hexdigest();self.port_events=[]
        self.handle=patch.object(entry,'ProcessHandle',side_effect=ProcessLookupError(1234));self.handle.start();self.addCleanup(self.handle.stop)
        @contextmanager
        def reserve():
            self.port_events.append('held')
            try:yield dict(host='127.0.0.1',port=41451,exclusiveBindHeld=True)
            finally:self.port_events.append('released')
        self.port=patch.object(entry,'_reserve_rpc_port',reserve);self.port.start();self.addCleanup(self.port.stop)

    def retire(self,run_id=RUN,sha=None):
        return entry.retire_closed_scene(self.workspace,run_id,self.marker_sha if sha is None else sha)

    def horizontal_source(self):
        from autms_runtime.base_admission import _canonical
        from autms_runtime.vertical_trial import make_horizontal_authorization
        from test_horizontal_stage import plan
        profile=plan();profile.pop('independentReturnAllowed');profile.pop('sourceValidUntilMonotonic')
        reference=dict(id='admission-'+'1'*32,artifactSha256='b'*64)
        profile.update(id='horizontal-'+'2'*32,originalRegionModified=False,
            sceneProcessIdentity=SCENE,settingsSha256='c'*64,sourceBaseAdmission=reference)
        ref=dict(id=profile['id'],artifactSha256=hashlib.sha256(_canonical(profile)).hexdigest())
        self.state.update(scope=profile['scope'],reason='checkpoint_drift_after_stop',
            horizontalAuthorization=make_horizontal_authorization(profile,ref,70.)._data)
        self.state['grant'].update(origin=profile['origin'],settingsSha256='c'*64,profileReference=reference)
        rows=[json.loads(line) for line in self.events_path.read_bytes().splitlines()]
        rows.insert(-1,dict(kind='horizontal_telemetry',runId=RUN,sample=self.state['lastTelemetry'],
            stage=dict(scope=profile['scope'],binding=copy.deepcopy(self.state['grant']['binding']))))
        self.write_source(rows)
        return rows

    def write_source(self,rows):
        raw=json.dumps(self.state,ensure_ascii=False,indent=2).encode()
        self.marker.write_bytes(raw);self.state_path.write_bytes(raw)
        self.events_path.write_bytes(b''.join(json.dumps(row).encode()+b'\n' for row in rows))
        self.initial_marker=raw;self.initial_state=raw;self.initial_events=self.events_path.read_bytes()
        self.marker_sha=hashlib.sha256(raw).hexdigest()

    def test_horizontal_archive_retires_once_without_ground_or_capture_claims(self):
        self.horizontal_source();first=self.retire();events=self.events_path.read_bytes()
        second=self.retire();self.assertTrue(second['alreadyRetired'])
        self.assertEqual(first['proof'],second['proof']);self.assertEqual(events,self.events_path.read_bytes())
        self.assertEqual((self.archive/'events_before.jsonl').read_bytes(),self.initial_events)
        final=json.loads(self.state_path.read_bytes());self.assertEqual(final['scope'],self.state['scope'])
        self.assertEqual(final['reason'],'checkpoint_drift_after_stop')
        self.assertFalse(final['nativeGroundVerified']);self.assertFalse(final['apiReleaseConfirmed'])
        self.assertEqual(sum(json.loads(row)['kind']=='scene_generation_retired' for row in events.splitlines()),1)

    def test_horizontal_samples_without_or_with_changed_authorization_stay_owned(self):
        rows=self.horizontal_source();original=copy.deepcopy(self.state)
        for kind in ('missing','invalid_hash','foreign_source','unknown_scope'):
            self.state=copy.deepcopy(original)
            if kind=='missing':self.state.pop('horizontalAuthorization')
            elif kind=='invalid_hash':self.state['horizontalAuthorization']['reference']['artifactSha256']='0'*64
            elif kind=='foreign_source':self.state['grant']['profileReference']['id']='other-base'
            else:self.state['scope']='unknown_control_scope'
            self.write_source(rows)
            with self.subTest(kind=kind),self.assertRaises(ValueError):self.retire()
            self.assertTrue(self.marker.exists());self.assertFalse(self.archive.exists())

    def test_horizontal_foreign_stage_binding_scope_or_last_sample_stays_owned(self):
        original=self.horizontal_source()
        for kind in ('binding','scope','last_sample'):
            rows=copy.deepcopy(original)
            if kind=='binding':rows[-2]['stage']['binding']['commandId']='foreign-command'
            elif kind=='scope':rows[-2]['stage']['scope']='native_vertical_trial_only'
            else:rows[-2]['sample']['sensorTimestampNs']='99999'
            self.write_source(rows)
            with self.subTest(kind=kind),self.assertRaises(ValueError):self.retire()
            self.assertTrue(self.marker.exists());self.assertFalse(self.archive.exists())

    def test_opened_exited_process_does_not_need_image_path_and_unknown_exit_blocks(self):
        class ExitedNoPath(FakeProcess):
            def identity(self):raise OSError(31,'A device attached to the system is not functioning')
        with patch.object(entry,'ProcessHandle',return_value=ExitedNoPath(None,True)):
            result=self.retire()
        absence=result['proof']['sceneAbsence']
        self.assertEqual(absence['reason'],'opened_process_exited');self.assertIsNone(absence['observedProcess'])
        self.assertFalse(result['nativeGroundVerified']);self.assertFalse(result['apiReleaseConfirmed'])

    def test_alive_process_path_failure_or_unknown_exit_state_is_not_absence(self):
        class NoPath(FakeProcess):
            def identity(self):raise OSError(31,'Image path unavailable')
        for process,error in ((NoPath(None),OSError),(FakeProcess(None,None),ValueError)):
            with self.subTest(error=error),patch.object(entry,'ProcessHandle',return_value=process),self.assertRaises(error):
                self.retire()
            self.assertTrue(self.marker.exists());self.assertFalse(self.archive.exists())

    def test_completed_retirement_preserves_raw_failure_and_never_claims_ground_or_release(self):
        result=self.retire();state=json.loads(self.state_path.read_text())
        self.assertEqual(result['state'],'interrupted_scene_ended');self.assertFalse(result['alreadyRetired'])
        self.assertFalse(self.marker.exists());self.assertEqual(state['reason'],'landing_not_confirmed')
        self.assertEqual(state['lastTelemetry'],self.state['lastTelemetry']);self.assertFalse(state['nativeGroundVerified'])
        self.assertFalse(state['apiReleaseConfirmed']);self.assertEqual(state['missionSuccess'],'unknown')
        self.assertEqual((self.archive/'state_before.json').read_bytes(),self.initial_state)
        self.assertEqual((self.archive/'marker_before.json').read_bytes(),self.initial_marker)
        self.assertEqual((self.archive/'events_before.jsonl').read_bytes(),self.initial_events)
        self.assertEqual(self.port_events,['held','released'])
        self.assertFalse(result['controlApplied']);self.assertEqual(result['proof']['sceneAbsence']['reason'],'pid_absent')

    def test_repeat_returns_same_proof_without_duplicate_event_or_overwrite(self):
        first=self.retire();before={p.name:p.read_bytes() for p in self.archive.iterdir()}
        events=self.events_path.read_bytes();state=self.state_path.read_bytes()
        second=self.retire();self.assertTrue(second['alreadyRetired']);self.assertEqual(first['proof'],second['proof'])
        self.assertEqual(events,self.events_path.read_bytes());self.assertEqual(state,self.state_path.read_bytes())
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.archive.iterdir()})
        rows=[json.loads(row) for row in events.splitlines()]
        self.assertEqual(sum(row['kind']=='scene_generation_retired' for row in rows),1)
        self.assertEqual(self.port_events,['held','released'])

    def test_windows_case_and_slashes_cannot_make_live_generation_look_dead(self):
        actual=dict(SCENE,executable=r'E:\Scene\CityEnviron.EXE')
        with patch.object(entry,'ProcessHandle',return_value=FakeProcess(actual)):
            with self.assertRaisesRegex(ValueError,'still alive'):self.retire()
        self.assertTrue(self.marker.exists());self.assertFalse(self.archive.exists())

    def test_pid_reuse_and_confirmed_exit_are_distinct_accepted_receipts(self):
        with patch.object(entry,'ProcessHandle',return_value=FakeProcess(dict(SCENE,creationTicks='134376252555314496'))):
            proof=self.retire()['proof'];self.assertEqual(proof['sceneAbsence']['reason'],'pid_reused')

    def test_permission_or_unknown_identity_does_not_count_as_exit(self):
        for failure in (PermissionError('access denied'),OSError('unknown process error')):
            with self.subTest(failure=type(failure).__name__),patch.object(entry,'ProcessHandle',side_effect=failure):
                with self.assertRaises(OSError):self.retire()
        with patch.object(entry,'ProcessHandle',return_value=FakeProcess(dict(SCENE,executable='e:/other.exe'))):
            with self.assertRaisesRegex(ValueError,'inconsistent'):self.retire()
        self.assertTrue(self.marker.exists());self.assertFalse(self.archive.exists())

    def test_active_rpc_listener_prevents_retirement(self):
        @contextmanager
        def busy():
            raise OSError('address in use')
            yield
        with patch.object(entry,'_reserve_rpc_port',busy),self.assertRaises(OSError):self.retire()
        self.assertTrue(self.marker.exists());self.assertEqual(self.events_path.read_bytes(),self.initial_events)

    def test_wrong_run_hash_state_or_journal_never_releases_marker(self):
        with self.assertRaises(ValueError):self.retire('../outside')
        with self.assertRaises(ValueError):self.retire(sha='0'*64)
        self.state_path.write_bytes(json.dumps(dict(self.state,reason='different')).encode())
        with self.assertRaisesRegex(ValueError,'do not match'):self.retire()
        self.state_path.write_bytes(self.initial_state);self.events_path.write_bytes(self.initial_events[:-1])
        with self.assertRaisesRegex(ValueError,'incomplete'):self.retire()
        self.assertTrue(self.marker.exists());self.assertFalse(self.archive.exists())

    def test_both_real_service_locks_block_archive_creation(self):
        with DataLock(self.root/'runtime.lock'),self.assertRaises(DataBusy):self.retire()
        with workspace_lock(self.workspace,allow_unresolved=True),self.assertRaises(ControlBusy):self.retire()
        self.assertTrue(self.marker.exists());self.assertFalse(self.archive.exists())

    def test_other_markers_and_sqlite_slots_are_not_cleared(self):
        for name in ('maintenance.json','execution_unresolved.json','camera_unresolved.json','collision_probe_unresolved.json'):
            marker=self.root/name;marker.write_text('{}')
            with self.subTest(marker=name),self.assertRaisesRegex(ValueError,'marker blocks'):self.retire()
            marker.unlink()
        with self.store.connect() as db:db.execute('INSERT INTO control_lease VALUES(1,?)',('mission-other',))
        with self.assertRaisesRegex(ValueError,'slot is occupied'):self.retire()
        self.assertTrue(self.marker.exists());self.assertFalse(self.archive.exists())

    def test_state_write_interruption_keeps_marker_and_resumes_without_duplicate_event(self):
        with patch.object(entry,'_atomic',side_effect=OSError('disk write interrupted')):
            with self.assertRaises(OSError):self.retire()
        self.assertTrue(self.marker.exists());self.assertEqual(self.state_path.read_bytes(),self.initial_state)
        partial_events=self.events_path.read_bytes();self.assertNotEqual(partial_events,self.initial_events)
        result=self.retire();self.assertFalse(result['alreadyRetired']);self.assertFalse(self.marker.exists())
        self.assertEqual(partial_events,self.events_path.read_bytes())

    def test_interruption_before_proof_can_resume_from_complete_immutable_copies(self):
        original=entry._immutable
        def fail(path,raw):
            if path.name=='proof.json':raise OSError('before proof')
            return original(path,raw)
        with patch.object(entry,'_immutable',side_effect=fail),self.assertRaises(OSError):self.retire()
        self.assertTrue(self.marker.exists());self.assertEqual(self.events_path.read_bytes(),self.initial_events)
        self.retire();self.assertFalse(self.marker.exists())

    def test_partial_immutable_archive_or_modified_event_journal_remains_blocked(self):
        self.archive.mkdir();(self.archive/'state_before.json').write_bytes(b'{partial')
        with self.assertRaisesRegex(ValueError,'incomplete'):self.retire()
        self.assertTrue(self.marker.exists());self.assertEqual(self.events_path.read_bytes(),self.initial_events)

    def test_marker_replacement_during_transaction_is_never_unlinked(self):
        original=entry._atomic;changed=json.dumps(dict(self.state,updatedAt='new-owner-update')).encode()
        def changed_owner(path,raw):original(path,raw);self.marker.write_bytes(changed)
        with patch.object(entry,'_atomic',side_effect=changed_owner),self.assertRaisesRegex(ValueError,'Ownership changed'):self.retire()
        self.assertEqual(self.marker.read_bytes(),changed)
        with self.assertRaisesRegex(ValueError,'marker changed'):self.retire()

    def test_existing_complete_proof_cannot_release_foreign_state_or_torn_event_append(self):
        with patch.object(entry,'_atomic',side_effect=OSError('stop before state')):
            with self.assertRaises(OSError):self.retire()
        self.events_path.write_bytes(self.events_path.read_bytes()+b'{partial')
        with self.assertRaisesRegex(ValueError,'outside'):self.retire()
        self.assertTrue(self.marker.exists())


if __name__=='__main__':unittest.main()
