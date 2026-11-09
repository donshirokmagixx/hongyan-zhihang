"""Synthetic dynamics/clock only: these are not physical flight validation."""
import copy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from autms_runtime.control_lock import ControlLock, ControlBusy
from autms_runtime.executor import Executor
from autms_runtime.semantics import Knowledge, parse_contract
from autms_runtime.store import Store, Conflict

ROOT=Path(__file__).resolve().parents[1]


class Clock:
    def __init__(self): self.time=10.
    def __call__(self): return self.time
    def step(self,d=.2): self.time+=d


class FakeAdapter:
    def __init__(self):
        self.calls=[]
        self.t=dict(landed=True,apiControl=False,position=dict(x=0,y=0,z=0),speed=0,
                    tiltDeg=0,hasCollided=False,collisionTimestampNs='0',sensorTimestampNs='1')
    def sample(self):
        self.t['sensorTimestampNs']=str(int(self.t['sensorTimestampNs'])+1)
        return copy.deepcopy(self.t)
    def enable(self): self.calls.append('enable'); self.t['apiControl']=True
    def takeoff(self): self.calls.append('takeoff')
    def hover(self): self.calls.append('hover')
    def climb(self,z): self.calls.append('climb')
    def stop(self): self.calls.append('stop')
    def land(self): self.calls.append('land')
    def release(self): self.calls.append('release'); self.t['apiControl']=False
    def disarm(self): self.calls.append('disarm'); self.t['landed']=True


class ExecutorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=Store(self.temp.name)
        self.clock=Clock()
        self.adapter=FakeAdapter()
        self.ex=Executor(self.store,lambda:self.adapter,self.clock)
        self.ex.tick()

    def tearDown(self): self.temp.cleanup()

    def begin(self):
        self.record=self.store.reserve_diagnostic('runtime-test')
        self.lease=self.ex.begin(self.record['id'],'runtime-test')
        self.ex.tick()

    def beat(self):
        self.ex.heartbeat(self.record['id'],self.lease['token'],'runtime-test')

    def tick(self,delta=.2,heartbeat=True):
        self.clock.step(delta)
        if heartbeat: self.beat()
        self.ex.tick()

    def airborne(self):
        self.adapter.t.update(landed=False,position=dict(x=0,y=0,z=-3))

    def land_and_finish(self):
        self.adapter.t.update(landed=True,position=dict(x=0,y=0,z=0))
        self.tick(heartbeat=False)
        self.tick(1.1,heartbeat=False)
        self.tick(heartbeat=False)
        self.tick(heartbeat=False)

    def test_normal_dynamics_sequence_never_uses_pose(self):
        self.begin(); self.airborne()
        self.tick(); self.tick(); self.tick(.6); self.tick(2.1); self.tick(2.1); self.tick(1.)
        self.assertEqual(self.adapter.calls,['enable','takeoff','climb','hover','land'])
        self.land_and_finish()
        self.assertEqual(self.store.diagnostic(self.record['id'])['state'],'passed')
        self.assertIsNone(self.store.active_diagnostic())
        self.assertEqual(self.adapter.calls[-1],'release')
        self.assertFalse(self.ex.marker.exists())

    def test_lost_runtime_recovers_and_old_token_cannot_revive(self):
        self.begin(); self.airborne(); self.tick(3.2,heartbeat=False)
        self.assertEqual(self.adapter.calls[-2:],['stop','hover'])
        with self.assertRaises(Conflict): self.beat()
        self.tick(.8,heartbeat=False)
        self.assertEqual(self.adapter.calls[-1],'land')
        self.land_and_finish()
        self.assertEqual(self.store.diagnostic(self.record['id'])['reason'],'runtime_heartbeat_lost')

    def test_expired_queued_request_sends_no_motion(self):
        r=self.store.reserve_diagnostic('runtime-test')
        self.ex.begin(r['id'],'runtime-test')
        self.clock.step(4); self.ex.tick()
        self.assertEqual(self.adapter.calls,[])

    def test_mission_and_diagnostic_reservations_exclude_each_other(self):
        r=self.store.reserve_diagnostic('runtime-test')
        m=self.store.create(parse_contract('施工路口',Knowledge(ROOT)),'shadow')
        with self.assertRaises(Conflict): self.store.start(m['id'])
        self.store.diagnostic_change(r['id'],active=False,state='interrupted_landed')
        self.store.start(m['id'])
        with self.assertRaises(Conflict): self.store.reserve_diagnostic('another')

    def test_second_owner_duplicate_and_wrong_token_are_rejected(self):
        self.begin()
        with self.assertRaises(Conflict): self.store.reserve_diagnostic('another')
        with self.assertRaises(Conflict): self.ex.begin(self.record['id'],'runtime-test')
        with self.assertRaises(Conflict): self.ex.heartbeat(self.record['id'],'wrong','runtime-test')
        self.assertEqual(self.adapter.calls.count('takeoff'),1)

    def test_restart_does_not_replay_and_needs_ground_reconciliation(self):
        self.begin(); self.airborne()
        restarted=Executor(self.store,lambda:self.adapter,self.clock)
        count=len(self.adapter.calls)
        restarted.tick()
        self.assertTrue(restarted.status()['quarantined'])
        self.assertEqual(len(self.adapter.calls),count)
        restarted.reconcile(); restarted.tick()
        self.assertIsNotNone(self.store.active_diagnostic())
        self.adapter.t.update(landed=True,apiControl=False)
        restarted.reconcile(); restarted.tick()
        self.assertIsNone(self.store.active_diagnostic())
        self.assertEqual(len(self.adapter.calls),count)

    def test_rpc_failure_keeps_reservation_and_quarantines(self):
        self.begin()
        def fail(): raise TimeoutError('synthetic')
        self.adapter.sample=fail
        self.tick()
        self.assertTrue(self.ex.status()['quarantined'])
        self.assertIsNotNone(self.store.active_diagnostic())

    def test_drift_limit_stops_instead_of_continuing_takeoff(self):
        self.begin(); self.airborne()
        self.adapter.t['position']['x']=3
        self.tick()
        self.assertEqual(self.adapter.calls[-2:],['stop','hover'])
        self.assertEqual(self.store.diagnostic(self.record['id'])['reason'],'diagnostic_envelope_exceeded')

    def test_ground_support_disarm_then_native_state_and_release_are_separate(self):
        self.begin(); self.airborne(); self.tick()
        self.ex._phase('landing')
        self.adapter.t.update(landed=False,position=dict(x=0,y=0,z=0),collisionTimestampNs='2')
        self.tick(heartbeat=False); self.tick(1.1,heartbeat=False)
        self.assertEqual(self.adapter.calls[-1],'disarm')
        self.assertIsNotNone(self.store.active_diagnostic())
        self.tick(heartbeat=False)
        self.assertEqual(self.adapter.calls[-1],'release')
        self.assertIsNotNone(self.store.active_diagnostic())
        self.tick(heartbeat=False)
        self.assertIsNone(self.store.active_diagnostic())

    def test_stationary_low_hover_is_not_ground_support(self):
        self.begin(); self.airborne(); self.tick()
        self.ex._phase('landing')
        self.adapter.t.update(landed=False,position=dict(x=0,y=0,z=-.5),collisionTimestampNs='2')
        self.tick(heartbeat=False); self.tick(2,heartbeat=False)
        self.assertNotIn('disarm',self.adapter.calls)
        self.assertIsNotNone(self.store.active_diagnostic())

    def test_unconfirmed_native_state_after_disarm_never_passes(self):
        self.begin(); self.airborne(); self.tick()
        self.ex._phase('landing')
        self.adapter.t.update(landed=False,position=dict(x=0,y=0,z=0),collisionTimestampNs='2')
        self.adapter.disarm=lambda:self.adapter.calls.append('disarm')
        self.tick(heartbeat=False); self.tick(1.1,heartbeat=False); self.tick(4.1,heartbeat=False)
        self.assertEqual(self.ex.status()['phase'],'quarantined')
        self.assertIsNotNone(self.store.active_diagnostic())

    def test_store_recovery_keeps_diagnostic_reservation(self):
        self.begin()
        self.store.recover()
        self.assertEqual(self.store.active_diagnostic(),self.record['id'])
        self.assertTrue(self.ex.marker.exists())

    def test_stale_telemetry_never_advances_a_flight(self):
        self.begin()
        frozen=copy.deepcopy(self.adapter.t)
        self.adapter.sample=lambda:frozen
        self.tick()
        self.assertEqual(self.ex.status()['phase'],'quarantined')
        self.assertEqual(self.adapter.calls,['enable','takeoff'])

    def test_lease_loss_during_landing_is_recorded_without_restart_of_motion(self):
        self.begin(); self.airborne(); self.tick()
        self.ex._command('land'); self.ex._phase('landing')
        self.tick(3.1,heartbeat=False)
        self.assertEqual(self.store.diagnostic(self.record['id'])['reason'],'runtime_heartbeat_lost')
        self.assertNotIn('stop',self.adapter.calls)
        self.land_and_finish()
        self.assertEqual(self.store.diagnostic(self.record['id'])['state'],'failed_landed')


class ProcessLockTests(unittest.TestCase):
    def test_orphan_marker_blocks_legacy_after_os_lock_owner_is_gone(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'control.lock'
            marker=Path(tmp)/'unresolved.json'
            marker.write_text('{}')
            with self.assertRaises(ControlBusy):
                ControlLock(path,marker).acquire()
            with ControlLock(path,marker,allow_unresolved=True): pass

    def test_cross_process_lock_and_process_exit_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'control.lock'
            code='from autms_runtime.control_lock import ControlLock; import sys; x=ControlLock(sys.argv[1]); x.acquire(); print("owned",flush=True); sys.stdin.read()'
            child=subprocess.Popen([sys.executable,'-c',code,str(path)],cwd=str(ROOT),stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
            try:
                self.assertEqual(child.stdout.readline().strip(),'owned')
                with self.assertRaises(ControlBusy): ControlLock(path).acquire()
            finally:
                child.communicate('',timeout=5)
            with ControlLock(path): pass
