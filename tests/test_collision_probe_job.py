"""Disposable paused-state transaction checks; no simulator, RPC or service."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from autms_runtime.collision_probe_job import CollisionProbeJob,CollisionProbeConflict
from test_contact_geometry import fixture

SCENE=dict(pid=42,creationTicks='123',executable='C:/simulation/CityEnviron.exe')
TELEMETRY=dict(landed=True,apiControl=False,speed=0.,tiltDeg=0.,position=dict(x=0.,y=0.,z=0.))


class Clock:
    def __init__(self):self.value=1.
    def __call__(self):return self.value


class Adapter:
    def __init__(self):
        self.paused=False;self.enabled=True;self.calls=[];self.fail_b=False;self.fail_restore=False
    def is_paused(self):self.calls.append(('is_paused',));return self.paused
    def pause(self,value):self.calls.append(('pause',value));self.paused=value
    def collision_enabled(self,path):self.calls.append(('collision_enabled',));return self.enabled
    def set_actor_collision(self,path,value):
        self.calls.append(('collision',value))
        if value and self.fail_restore:raise RuntimeError('restore refused')
        self.enabled=value;return dict(rpcReturned=True)
    def capture_voxel(self,request,path):
        name=Path(path).stem;self.calls.append(('capture',name))
        if name=='B' and self.fail_b:raise RuntimeError('capture interrupted')
        Path(path).write_bytes(b'fixture-grid');return True


class CollisionProbeJobTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve();self.clock=Clock();self.adapter=Adapter()
        self.job=CollisionProbeJob(self.root,self.clock)
        identifier='collision-'+'1'*32
        grid=fixture(lambda x,y,z:False,dict(min=[-3.,-3.,-3.],max=[3.,3.,3.]),res=.125)
        self.spec=dict(jobId=identifier,sceneProcessIdentity=SCENE,
            actorPath='/Game/City.City:PersistentLevel.SimpleFlight',request=grid['request'],
            outputFolder=str(self.root/'collision_probes'/identifier),originalPause=False,originalCollision=True)

    def finish(self,job=None):
        job=job or self.job
        for _ in range(60):
            state=job.tick(self.adapter,TELEMETRY,SCENE)
            if not state['active'] or state['quarantined']:return state
            self.clock.value+=.05
        self.fail('Transaction did not finish in bounded steps')

    def reach(self,state):
        for _ in range(40):
            if self.job.status()['state']==state:return
            self.job.tick(self.adapter,TELEMETRY,SCENE);self.clock.value+=.05
        self.fail('Could not reach '+state)

    def test_success_keeps_all_three_files_and_restores_before_resume(self):
        self.job.begin(self.spec);state=self.finish()
        self.assertEqual(state['state'],'succeeded');self.assertTrue(state['restorationVerified'])
        self.assertEqual(state['voxelRequests'],3);self.assertEqual(state['simulationStateWrites'],4)
        self.assertFalse(self.adapter.paused);self.assertTrue(self.adapter.enabled)
        self.assertFalse(self.job.marker.exists());self.assertFalse(state['flightControlApplied'])
        writes=[c for c in self.adapter.calls if c[0] in ('pause','collision','capture')]
        self.assertEqual(writes,[('pause',True),('capture','A1'),('collision',False),('capture','B'),('collision',True),('capture','A2'),('pause',False)])
        folder=Path(self.spec['outputFolder'])
        self.assertTrue(all((folder/(name+'.binvox')).read_bytes()==b'fixture-grid' for name in ('A1','B','A2')))
        events=[json.loads(line) for line in (folder/'journal.jsonl').read_text().splitlines()]
        self.assertEqual(sum(e['event']=='intent' and e['operation']=='set_actor_collision' for e in events),2)

    def test_capture_error_restores_collision_then_pause_without_retrying_capture(self):
        self.adapter.fail_b=True;self.job.begin(self.spec);state=self.finish()
        self.assertEqual(state['state'],'failed_restored');self.assertTrue(state['restorationVerified'])
        self.assertTrue(self.adapter.enabled);self.assertFalse(self.adapter.paused)
        self.assertEqual(self.adapter.calls.count(('capture','B')),1)
        self.assertNotIn(('capture','A2'),self.adapter.calls)

    def test_failed_collision_restore_stays_paused_quarantined_and_owned(self):
        self.adapter.fail_restore=True;self.job.begin(self.spec);state=self.finish()
        self.assertTrue(state['quarantined']);self.assertTrue(self.job.marker.exists())
        self.assertTrue(self.adapter.paused);self.assertNotIn(('pause',False),self.adapter.calls)
        self.assertFalse(state['restorationVerified'])

    def test_restart_never_replays_and_recovery_only_restores(self):
        self.job.begin(self.spec);self.reach('capture_b')
        calls=list(self.adapter.calls);restarted=CollisionProbeJob(self.root,self.clock)
        self.assertTrue(restarted.status()['quarantined'])
        restarted.tick(self.adapter,TELEMETRY,SCENE)
        self.assertEqual(calls,self.adapter.calls)
        restarted.recover(SCENE);state=self.finish(restarted)
        self.assertEqual(state['state'],'failed_restored');self.assertTrue(state['restorationVerified'])
        self.assertFalse(any(c[0]=='capture' or c==('collision',False) for c in self.adapter.calls[len(calls):]))

    def test_wrong_scene_prevents_any_mutation_and_recovery(self):
        self.job.begin(self.spec);state=self.job.tick(self.adapter,TELEMETRY,dict(SCENE,creationTicks='999'))
        self.assertTrue(state['quarantined']);self.assertEqual(self.adapter.calls,[])
        with self.assertRaises(CollisionProbeConflict):self.job.recover(dict(SCENE,creationTicks='999'))

    def test_preexisting_pause_is_preserved_without_any_state_write(self):
        self.adapter.paused=True;self.job.begin(self.spec);state=self.finish()
        self.assertEqual(state['state'],'preflight_rejected');self.assertEqual(state['simulationStateWrites'],0)
        self.assertTrue(self.adapter.paused);self.assertFalse(self.job.marker.exists())

    def test_abort_while_excluded_restores_before_clearing_ownership(self):
        self.job.begin(self.spec);self.reach('capture_b');self.job.abort(self.spec['jobId'])
        state=self.finish();self.assertEqual(state['state'],'failed_restored')
        self.assertTrue(self.adapter.enabled);self.assertFalse(self.adapter.paused)
        self.assertEqual(self.adapter.calls.count(('collision',False)),1)

    def test_invalid_or_unowned_spec_is_rejected_and_duplicate_cannot_start(self):
        for updates in ({'outputFolder':str(self.root.parent/'foreign')},{'originalPause':True},{'arbitraryCommand':'quit'}):
            with self.subTest(updates=updates),self.assertRaises(ValueError):self.job.begin(dict(self.spec,**updates))
        self.job.begin(self.spec)
        with self.assertRaises(CollisionProbeConflict):self.job.begin(self.spec)

    def test_foreign_marker_is_not_removed_or_overwritten(self):
        self.job.begin(self.spec);foreign=json.loads(self.job.marker.read_text());foreign['jobId']='foreign'
        self.job.marker.write_text(json.dumps(foreign))
        state=self.job.tick(self.adapter,TELEMETRY,SCENE)
        self.assertTrue(state['quarantined']);self.assertEqual(json.loads(self.job.marker.read_text())['jobId'],'foreign')
        self.assertEqual(self.adapter.calls,[])


if __name__=='__main__':unittest.main()
