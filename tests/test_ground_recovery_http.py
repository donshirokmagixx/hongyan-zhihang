"""Explicit recovery handoff stays off HTTP threads and cannot queue flight."""
import copy
import threading
import unittest
from unittest.mock import Mock,patch

import test_vertical_trial_http as fixtures
from autms_runtime import vertical_trial_service as entry
from autms_runtime.store import Conflict


sample=fixtures.sample
binding=fixtures.binding

class GroundRecoveryEntryTests(unittest.TestCase):
    setUp=fixtures.TrialEntryTests.setUp
    payload=fixtures.TrialEntryTests.payload
    start=fixtures.TrialEntryTests.start

    def quarantine(self):
        self.start();self.executor.vertical_trial.fault('landing_not_confirmed')
        return dict(runId=self.executor.vertical_trial.status()['runId'],expectedExecutorInstance=self.executor.session)

    def test_only_explicit_quarantined_identity_can_request_recovery(self):
        value=self.quarantine()
        with patch('autms_runtime.ground_recovery.build_ground_recovery_proof') as build:
            for bad in (dict(value,telemetry=sample()),dict(value,landed=True),dict(value,expectedExecutorInstance='old')):
                with self.subTest(bad=bad),self.assertRaises((ValueError,Conflict)):
                    entry.recover_ground(self.executor,self.workspace,bad)
            build.assert_not_called()
        self.assertEqual(self.adapter.calls,[])

    def test_proof_is_queued_then_only_worker_refreshes_and_begins(self):
        value=self.quarantine();proof=object()
        with patch('autms_runtime.ground_recovery.build_ground_recovery_proof',return_value=proof):
            result=entry.recover_ground(self.executor,self.workspace,value)
        self.assertFalse(result['controlApplied']);self.assertFalse(result['motionReplayAllowed'])
        self.assertIs(self.executor.trial_ground_recovery_proof,proof)
        self.assertEqual(self.adapter.calls,[])
        threads=[]
        self.adapter.trial_sample=lambda:dict(sample(),sensorTimestampNs='1200000000')
        def refresh():
            threads.append(threading.get_ident())
            return dict(telemetry=dict(sample(),sensorTimestampNs='1300000000'),settingsSha256='c'*64)
        self.adapter.ground_recovery_snapshot=refresh
        self.executor.vertical_trial.begin_ground_recovery=Mock()
        with patch('autms_runtime.environment_probe.scene_process',return_value=binding()['sceneGeneration']):
            worker=threading.Thread(target=self.executor.tick);worker.start();worker.join(2)
        self.assertFalse(worker.is_alive());self.assertEqual(threads,[worker.ident])
        self.executor.vertical_trial.begin_ground_recovery.assert_called_once()
        self.assertIsNone(self.executor.trial_ground_recovery_proof)

    def test_archive_failure_does_not_queue_or_clear_quarantine(self):
        value=self.quarantine()
        with patch('autms_runtime.ground_recovery.build_ground_recovery_proof',side_effect=ValueError('bad archive')):
            with self.assertRaises(ValueError):entry.recover_ground(self.executor,self.workspace,value)
        self.assertIsNone(self.executor.trial_ground_recovery_proof)
        self.assertTrue(self.executor.vertical_trial.status()['quarantined'])
        self.assertFalse(self.executor.trial_preparing);self.assertEqual(self.adapter.calls,[])

    def test_changed_settings_rejects_pending_recovery_without_retry(self):
        self.quarantine();self.executor.trial_ground_recovery_proof=object()
        self.adapter.trial_sample=lambda:dict(sample(),sensorTimestampNs='1200000000')
        self.adapter.ground_recovery_snapshot=lambda:dict(telemetry=dict(sample(),sensorTimestampNs='1300000000'),settingsSha256='d'*64)
        self.executor.vertical_trial.begin_ground_recovery=Mock()
        with patch('autms_runtime.environment_probe.scene_process',return_value=binding()['sceneGeneration']):self.executor.tick()
        self.executor.vertical_trial.begin_ground_recovery.assert_not_called()
        self.assertIsNone(self.executor.trial_ground_recovery_proof)
        self.assertEqual(self.executor.vertical_trial.status()['faultReason'],'ground_recovery_settings_changed')
        self.assertEqual(self.adapter.calls,[])

    def test_other_ownership_marker_blocks_recovery_before_archive_load(self):
        value=self.quarantine()
        for name in ('execution_unresolved.json','camera_unresolved.json','collision_probe_unresolved.json'):
            marker=self.store.root/name;marker.write_text('{}',encoding='utf-8')
            try:
                with patch('autms_runtime.ground_recovery.build_ground_recovery_proof') as build,self.assertRaises(Conflict):
                    entry.recover_ground(self.executor,self.workspace,value)
                build.assert_not_called()
            finally:marker.unlink()


if __name__=='__main__':unittest.main()
