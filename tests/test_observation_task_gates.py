"""A task awaiting reconciliation blocks other writers, never its private abort."""
from pathlib import Path
from datetime import datetime,timedelta,timezone
import io
import json
import sys
import tempfile
from types import SimpleNamespace
import unittest
import urllib.error
from unittest.mock import Mock,patch

if sys.version_info[:2]==(3,8):
    import autms_runtime.executor_server

from autms_runtime import __version__
from autms_runtime.control_lock import workspace_lock, ControlBusy
from autms_runtime.idle_upgrade import validate_health
from autms_runtime.dispatch import StartNotDispatched
from autms_runtime.engine import Runtime
from autms_runtime.motion_observation import MotionObservationManager
from autms_runtime.vertical_trial_service import require_observation_validity
from autms_runtime import horizontal_admission,vertical_trial_service
from autms_runtime.store import Conflict
import test_vertical_trial_http as trial_http


class TaskUpgradeAndLegacyGates(unittest.TestCase):
    def test_health_rejects_unreconciled_task_on_either_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name,service in [('runtime','autms-research-runtime'),('executor','autms-executor')]:
                baseline=dict(service=service,workspace=str(root),pid=123,instanceId='owned',version=__version__,
                    phase='idle',connected=True,telemetry=dict(landed=True,apiControl=False,speed=0.))
                validate_health(root,name,baseline)
                for field,value in [('observationTaskPending',True),('observationTaskRecoveryPending',[{'taskId':'unconfirmed'}])]:
                    with self.subTest(service=name,field=field),self.assertRaisesRegex(ValueError,'task'):
                        validate_health(root,name,dict(baseline,**{field:value}))

    def test_original_marker_remains_when_legacy_control_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);data=root/'research/mainline_20261020/runtime_data';data.mkdir(parents=True)
            marker=data/'observation_task_dispatch_unresolved.json';raw=b'{"taskId":"ambiguous"}'
            marker.write_bytes(raw)
            with self.assertRaises(ControlBusy):
                with workspace_lock(root):self.fail('A legacy writer acquired an unresolved task')
            self.assertEqual(marker.read_bytes(),raw)
            # Recovery still has to acquire the actual OS control lock explicitly.
            with workspace_lock(root,allow_unresolved=True):
                self.assertTrue(marker.exists())


class DirectNativeTaskGateTests(unittest.TestCase):
    setUp=trial_http.TrialEntryTests.setUp
    payload=trial_http.TrialEntryTests.payload
    start=trial_http.TrialEntryTests.start

    def test_new_native_trial_refused_before_evidence_or_state_refresh(self):
        marker=self.store.root/'observation_task_dispatch_unresolved.json';marker.write_text('{}')
        with self.assertRaises(Conflict):self.start()
        self.load.assert_not_called();self.refresh.assert_not_called()
        self.assertFalse(self.executor.vertical_trial.status()['active'])
        self.assertTrue(marker.exists())

    def test_expired_admission_is_proven_rejected_without_accepting_a_native_run(self):
        self.profile['observedAt']=(datetime.now(timezone.utc)-timedelta(seconds=61)).isoformat()
        with self.assertRaises(StartNotDispatched):self.start()
        self.refresh.assert_not_called()
        self.assertFalse(self.executor.vertical_trial.status()['active'])
        self.assertFalse((self.store.root/'vertical_trial_unresolved.json').exists())
        self.assertEqual(self.adapter.calls,[])

    def test_observation_entry_rejects_insufficient_remaining_time_before_live_context(self):
        self.profile['observedAt']=(datetime.now(timezone.utc)-timedelta(seconds=20)).isoformat()
        horizontal=dict(sourceBaseAdmission=dict(id='admission-'+'1'*32,artifactSha256='b'*64))
        reference=dict(id='horizontal-'+'2'*32,artifactSha256='c'*64)
        with patch.object(horizontal_admission,'load_profile',return_value=horizontal):
            with self.assertRaisesRegex(StartNotDispatched,'45 seconds'):
                vertical_trial_service.start(self.executor,self.workspace,self.payload(),
                    horizontal_reference=reference,observation_enabled=True)
        self.refresh.assert_not_called();self.scene.assert_not_called()
        self.assertFalse(self.executor.vertical_trial.status()['active'])
        self.assertFalse((self.store.root/'vertical_trial_unresolved.json').exists())


class DispatchOutcomeBoundaryTests(unittest.TestCase):
    def test_still_valid_but_insufficient_source_time_is_rejected_before_dispatch(self):
        profile=dict(validitySeconds=60)
        for age in (15.00001,30.,59.):
            with self.subTest(age=age),self.assertRaises(StartNotDispatched):require_observation_validity(profile,age)
        for age in (0.,10.,15.):require_observation_validity(profile,age)

    def test_only_explicit_native_start_refusal_can_clear_ambiguity(self):
        for route,code,body,known in [
            ('horizontal-observation-trial/start',409,{'error':'expired','dispatchOutcome':'not_dispatched'},True),
            ('horizontal-observation-trial/start',409,{'error':'unknown conflict'},False),
            ('horizontal-observation-trial/start',502,{'error':'writer failed','dispatchOutcome':'not_dispatched'},False),
            ('vertical-trial/abort',409,{'error':'expired','dispatchOutcome':'not_dispatched'},False),
        ]:
            with self.subTest(route=route,code=code):
                error=urllib.error.HTTPError('http://127.0.0.1/fixture',code,'fixture',{},io.BytesIO(json.dumps(body).encode()))
                opener=SimpleNamespace(open=Mock(side_effect=error))
                with patch('autms_runtime.engine.urllib.request.build_opener',return_value=opener):
                    with self.assertRaises(Conflict) as caught:Runtime.executor_request(SimpleNamespace(),route,{})
                self.assertEqual(isinstance(caught.exception,StartNotDispatched),known)

    def test_no_capture_proof_rejects_existing_directories_markers_and_session_handles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);runtime=SimpleNamespace(store=SimpleNamespace(root=root),session='owner')
            manager=MotionObservationManager(runtime)
            run='vertical-'+'a'*32
            self.assertTrue(manager.confirm_not_started(run))
            marker=root/'motion_capture_unresolved.json';marker.write_text('{}')
            self.assertFalse(manager.confirm_not_started(run));marker.unlink()
            manager.sessions[run]=object()
            self.assertFalse(manager.confirm_not_started(run));manager.sessions.clear()
            directory=root/'motion_captures'/run;directory.mkdir(parents=True)
            self.assertFalse(manager.confirm_not_started(run))


if __name__=='__main__':unittest.main()
