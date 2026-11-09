"""Simulator-state wiring tests with disposable files and fake SDK methods."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace,ModuleType
import unittest
from unittest.mock import patch

from autms_runtime import executor_server
from autms_runtime.collision_probe_adapter import CollisionProbeAdapter
from autms_runtime import collision_probe_service as service
from autms_runtime.control_lock import workspace_lock,ControlBusy
from autms_runtime.executor import Executor
from autms_runtime.idle_upgrade import validate_health
from autms_runtime.store import Store,Conflict
from autms_runtime import __version__
from test_contact_geometry import fixture
from test_executor import FakeAdapter,Clock

SCENE=dict(pid=7,creationTicks='123',executable='C:/fixture/CityEnviron.exe')
ACTOR='/Game/City.City:PersistentLevel.SimpleFlight'


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.workspace=Path(self.temp.name).resolve();self.commands=[]
        self.client=SimpleNamespace(simRunConsoleCommand=lambda cmd:self.commands.append(cmd) or True,
            simIsPause=lambda:False,simPause=lambda value:None)
        self.adapter=CollisionProbeAdapter(SimpleNamespace(client=self.client),self.workspace)

    def test_only_exact_native_setter_is_emitted_and_readback_required(self):
        result=self.adapter.set_actor_collision(ACTOR,False)
        self.assertEqual(self.commands,['ke '+ACTOR+' SetActorEnableCollision false'])
        self.assertTrue(result['propertyReadbackStillRequired'])
        for path,value in ((ACTOR+';quit',False),(ACTOR,'false')):
            with self.assertRaises(ValueError):self.adapter.set_actor_collision(path,value)
        self.assertEqual(len(self.commands),1)

    def test_property_readback_must_match_the_exact_live_actor(self):
        text='[2026.10.28-00.00.00:000][1]0) BP_FlyingPawn_C '+ACTOR+'.bActorEnableCollision = False\n'
        with patch('autms_runtime.collision_probe_adapter.read_query',return_value=dict(log=text)):
            self.assertFalse(self.adapter.collision_enabled(ACTOR))
            with self.assertRaises(ValueError):self.adapter.collision_enabled(ACTOR.replace('City.City','Other.Other'))

    def test_capture_is_owned_bounded_and_has_an_exact_worker_receipt(self):
        grid=fixture(lambda x,y,z:False,dict(min=[-3.,-3.,-3.],max=[3.,3.,3.]),.125)
        path=self.workspace/'research/mainline_20261020/runtime_data/collision_probes/collision-test/A1.binvox'
        path.parent.mkdir(parents=True)
        def capture(*args):Path(args[-1]).write_bytes(b'bounded-grid');return True
        self.client.simCreateVoxelGrid=capture
        fake=ModuleType('airsim');fake.Vector3r=lambda *args:args
        with patch.dict(sys.modules,{'airsim':fake}):
            result=self.adapter.capture_voxel(grid['request'],str(path))
            self.assertEqual(result['sha256'],hashlib.sha256(path.read_bytes()).hexdigest())
            with self.assertRaises(ValueError):self.adapter.capture_voxel(grid['request'],str(path))
            with self.assertRaises(ValueError):self.adapter.capture_voxel(grid['request'],str(self.workspace/'outside.binvox'))


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.workspace=Path(self.temp.name).resolve()
        self.store=Store(self.workspace/'research/mainline_20261020/runtime_data')
        self.clock=Clock();self.adapter=FakeAdapter();self.adapter.t['orientation']=dict(w=1.,x=0.,y=0.,z=0.)
        self.executor=Executor(self.store,lambda:self.adapter,self.clock);self.executor.tick()
        self.grid=fixture(lambda x,y,z:False,dict(min=[-3.,-3.,-3.],max=[3.,3.,3.]),.125)
        pose=dict(pose=self.executor.telemetry['position'],orientation=self.executor.telemetry['orientation'])
        self.source=dict(dossier=dict(sceneProcessIdentity=SCENE,probe=dict(request=self.grid['request'],bodyAfter=pose),
            sourceEnvelope=dict(id='envelope-fixture')),sourceEnvelope=dict(actorPath=ACTOR))
        folder=service.evidence_root(self.workspace);folder.mkdir(parents=True)
        (folder/'latest.json').write_text(json.dumps(dict(id='fixture',artifactSha256='a'*64)))

    def test_start_writes_owned_barrier_before_any_sdk_operation(self):
        with patch.object(service,'load_liftoff_evidence',return_value=self.source),patch.object(service,'scene_process',return_value=SCENE):
            state=service.start(self.executor,self.workspace,{})
        self.assertTrue(state['active']);self.assertTrue(self.executor.collision_probe.marker.exists())
        self.assertEqual(self.adapter.calls,[])
        self.assertTrue(self.executor.status()['collisionProbePending'])
        with self.assertRaises(Conflict):self.executor.reconcile()
        with self.assertRaises(ControlBusy):workspace_lock(self.workspace).acquire()

    def test_bad_request_or_foreign_scene_never_creates_a_transaction(self):
        with patch.object(service,'load_liftoff_evidence',return_value=self.source),patch.object(service,'scene_process',return_value=dict(SCENE,creationTicks='999')):
            with self.assertRaises(ValueError):service.start(self.executor,self.workspace,{'paused':True})
            with self.assertRaises(Conflict):service.start(self.executor,self.workspace,{})
        self.assertFalse(self.executor.collision_probe.marker.exists());self.assertFalse(self.executor.collision_prepare_pending)

    def test_pending_attribution_blocks_upgrade_and_new_flight(self):
        self.executor.collision_prepare_pending=True
        health=dict(service='autms-executor',workspace=str(self.workspace),pid=7,version=__version__,**self.executor.status())
        with self.assertRaisesRegex(ValueError,'Collision attribution'):validate_health(self.workspace,'executor',health)
        reservation=self.store.reserve_diagnostic('owner')
        with self.assertRaises(Conflict):self.executor.begin(reservation['id'],'owner')
        self.assertEqual(self.adapter.calls,[])


if __name__=='__main__':unittest.main()
