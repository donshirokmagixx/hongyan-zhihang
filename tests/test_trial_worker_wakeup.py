"""Real-thread wakeup checks using temporary data and a non-RPC adapter."""
import copy
from datetime import datetime,timedelta,timezone
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock,patch

if sys.version_info[:2]==(3,8):
    import autms_runtime.executor_server

import test_vertical_trial_http as fixtures
from autms_runtime.executor import Executor
from autms_runtime.store import Store,Conflict
from autms_runtime import vertical_trial_service as entry


class ObservedEvent(threading.Event):
    """A real Event that also exposes when the worker enters its idle wait."""
    def __init__(self):
        super().__init__();self.idle_waiting=threading.Event()

    def wait(self,timeout=None):
        if timeout==.5:self.idle_waiting.set()
        return super().wait(timeout)


class SampleAdapter:
    def __init__(self):
        self._lock=threading.Lock();self._last_stamp=0
        self.trial_sampled=threading.Event();self.sample_threads=[]

    def value(self):
        with self._lock:
            self._last_stamp=max(self._last_stamp+1,time.monotonic_ns())
            stamp=self._last_stamp
        return dict(fixtures.sample(),sensorTimestampNs=str(stamp))

    def sample(self):
        self.sample_threads.append(threading.get_ident())
        return self.value()

    def trial_sample(self):
        value=self.value();self.trial_sampled.set()
        return value


class TrialWorkerWakeupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.workspace=Path(self.temp.name)
        self.store=Store(self.workspace/'research/mainline_20261020/runtime_data')
        self.adapter=SampleAdapter();self.executor=Executor(self.store,lambda:self.adapter)
        self.executor.wake_event=ObservedEvent()
        self.profile=fixtures.profile()
        self.patches=[
            patch.object(entry,'load_profile',side_effect=lambda *args:copy.deepcopy(self.profile)),
            patch.object(entry,'scene_process',return_value=fixtures.binding()['sceneGeneration']),
            patch.object(entry,'maintenance_active',return_value=False),
            patch('autms_runtime.environment_probe.scene_process',return_value=fixtures.binding()['sceneGeneration']),
            patch.object(self.executor.vertical_context,'request',side_effect=lambda **kwargs:dict(
                snapshot=dict(telemetry=self.adapter.value(),settingsSha256='c'*64),
                refreshedMonotonic=time.monotonic(),executorInstance=self.executor.session))]
        for item in self.patches:item.start()
        self.executor.tick()

    def tearDown(self):
        # Test-only workers use fake telemetry and are never handed an SDK.
        self.executor.stop_event.set();self.executor.wake_event.set()
        if self.executor.thread:
            self.executor.thread.join(2)
            self.assertFalse(self.executor.thread.is_alive())
        self.executor.vertical_context.shutdown()
        for item in reversed(self.patches):item.stop()
        self.temp.cleanup()

    def payload(self):
        return dict(profileId='admission-'+'1'*32,artifactSha256='b'*64,
            expectedExecutorInstance=self.executor.session,ownerInstance='runtime-wakeup-test')

    def start(self):return entry.start(self.executor,self.workspace,self.payload())

    def idle_worker(self):
        self.executor.start_worker()
        self.assertTrue(self.executor.wake_event.idle_waiting.wait(1),'Worker did not enter the real idle wait')

    def test_new_reservation_wakes_idle_worker_before_half_second_poll(self):
        # Motion-state execution is outside this test; real begin/persistence,
        # worker thread, Event wait, and the subsequent sample are exercised.
        self.executor.vertical_trial.tick=Mock(return_value=None)
        self.idle_worker()
        began=time.monotonic();accepted=self.start()
        self.assertTrue(self.adapter.trial_sampled.wait(.3),'Accepted trial remained in the idle wait')
        self.assertLess(time.monotonic()-began,.3)
        self.assertEqual(accepted['runId'],self.executor.vertical_trial.status()['runId'])
        self.assertTrue(self.executor.vertical_trial.marker.exists())
        self.assertEqual(self.executor.vertical_trial.status()['commandsSent'],0)

    def test_service_sets_wakeup_only_after_begin_succeeds(self):
        self.assertFalse(self.executor.wake_event.is_set())
        self.start()
        self.assertTrue(self.executor.wake_event.is_set())
        self.assertEqual(self.executor.vertical_trial.status()['state'],'queued')

    def test_failed_profile_does_not_signal_or_reserve_worker(self):
        self.profile['observedAt']=(datetime.now(timezone.utc)-timedelta(seconds=61)).isoformat()
        with self.assertRaises(Conflict):self.start()
        self.assertFalse(self.executor.wake_event.is_set())
        self.assertFalse(self.executor.vertical_trial.marker.exists())
        self.assertFalse(self.executor.trial_preparing)

    def test_failed_begin_does_not_signal_worker(self):
        with patch.object(self.executor.vertical_trial,'begin',side_effect=ValueError('Rejected synthetic grant')):
            with self.assertRaises(ValueError):self.start()
        self.assertFalse(self.executor.wake_event.is_set())
        self.assertFalse(self.executor.vertical_trial.marker.exists())

    def test_ground_recovery_queue_wakes_worker_without_running_actions(self):
        accepted=self.start();self.executor.vertical_trial.fault('landing_not_confirmed')
        self.executor.wake_event.clear();proof=object()
        with patch('autms_runtime.ground_recovery.build_ground_recovery_proof',return_value=proof):
            result=entry.recover_ground(self.executor,self.workspace,dict(runId=accepted['runId'],
                expectedExecutorInstance=self.executor.session))
        self.assertTrue(self.executor.wake_event.is_set())
        self.assertIs(self.executor.trial_ground_recovery_proof,proof)
        self.assertFalse(result['controlApplied'])
        self.assertEqual(self.executor.vertical_trial.status()['commandsSent'],0)

    def test_rejected_ground_archive_does_not_wake_or_queue_recovery(self):
        accepted=self.start();self.executor.vertical_trial.fault('landing_not_confirmed')
        self.executor.wake_event.clear()
        with patch('autms_runtime.ground_recovery.build_ground_recovery_proof',side_effect=ValueError('Bad synthetic archive')):
            with self.assertRaises(ValueError):entry.recover_ground(self.executor,self.workspace,dict(
                runId=accepted['runId'],expectedExecutorInstance=self.executor.session))
        self.assertFalse(self.executor.wake_event.is_set())
        self.assertIsNone(self.executor.trial_ground_recovery_proof)

    def test_close_wakes_real_idle_worker_and_joins_promptly(self):
        self.idle_worker();began=time.monotonic()
        self.executor.close()
        self.assertLess(time.monotonic()-began,.3)
        self.assertTrue(self.executor.stop_event.is_set())
        self.assertFalse(self.executor.thread.is_alive())


if __name__=='__main__':unittest.main()
