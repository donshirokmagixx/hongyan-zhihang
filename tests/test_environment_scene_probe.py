"""Synthetic registration/voxel client; no actual RPC, images, or control."""
import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest

from autms_runtime.environment_scene_probe import collect_scene_probe


def vector(x=0.,y=0.,z=0.): return NS(x_val=x,y_val=y,z_val=z)
def rpc_pose(x=0.,y=0.,z=1.6):
    return NS(position=vector(x,y,z),orientation=NS(w_val=1.,x_val=0.,y_val=0.,z_val=0.))


class SceneClient:
    def __init__(self):
        self.exported=False
        self.state_reads=0
        self.names=['Drone.1']
        self.exact_actor=True
        self.grounded=True
        self.api=False
        self.speed=0.
        self.body_shift_after=0.
        self.named_shift=0.
        self.named_shift_after=0.
        self.global_shift_after=0.
        self.orientation_mismatch=False
        self.settings_change=False
        self.timestamp_reversed=False
        self.reply=True
        self.write_grid=True
        self.oversized_grid=False
        self.occupied=False
        self.calls=[]
        self.grid_args=None

    def getMultirotorState(self,vehicle_name=''):
        self.calls.append('getMultirotorState')
        self.state_reads+=1
        p=rpc_pose(self.body_shift_after if self.exported else 0.)
        return NS(timestamp=100 if self.timestamp_reversed else 100+self.state_reads,
            landed_state=0 if self.grounded else 1,
            kinematics_estimated=NS(position=p.position,orientation=p.orientation,linear_velocity=vector(self.speed)))

    def isApiControlEnabled(self,vehicle_name=''):
        self.calls.append('isApiControlEnabled');return self.api

    def getSettingsString(self):
        self.calls.append('getSettingsString')
        return json.dumps(dict(SimMode='Multirotor',changed=self.settings_change and self.exported))

    def simGetVehiclePose(self,vehicle_name=''):
        self.calls.append('simGetVehiclePose:'+vehicle_name)
        shift=self.body_shift_after if self.exported else 0.
        if vehicle_name: shift+=self.named_shift+(self.named_shift_after if self.exported else 0.)
        return rpc_pose(shift)

    def listVehicles(self): self.calls.append('listVehicles');return self.names

    def simListSceneObjects(self,pattern):
        self.calls.append('simListSceneObjects:'+pattern)
        return self.names if self.exact_actor else ['OtherActor']

    def simGetObjectPose(self,name):
        self.calls.append('simGetObjectPose:'+name)
        p=rpc_pose(100.+(self.global_shift_after if self.exported else 0.),200.,301.6)
        if self.orientation_mismatch: p.orientation=NS(w_val=0.,x_val=0.,y_val=0.,z_val=1.)
        return p

    def simCreateVoxelGrid(self,position,x,y,z,resolution,path):
        self.calls.append('simCreateVoxelGrid')
        self.grid_args=(position,x,y,z,resolution,path)
        self.exported=True
        if self.write_grid:
            shape=[int(round(v/resolution)) for v in (x,z,y)]
            total=shape[0]*shape[1]*shape[2]
            raw=bytearray()
            left=total
            while left:
                count=min(255,left);raw.extend((int(self.occupied),count));left-=count
            header=('#binvox 1\ndim %d %d %d\ntranslate 0 0 0\nscale 12\ndata\n'%tuple(shape)).encode()
            Path(path).write_bytes(b'x'*(2*total+2049) if self.oversized_grid else header+raw)
        return self.reply


def region():
    return dict(envelope=dict(bodyRadiusMeters=.5,localizationXYMeters=.5,localizationZMeters=.3,safetyMeters=.25),
        observationCandidates=[dict(id='view-origin',position=dict(x=0,y=0,z=-1.5)),
            dict(id='view-north',position=dict(x=2,y=0,z=-1.5)),
            dict(id='view-east',position=dict(x=0,y=2,z=-1.5))])


class EnvironmentSceneProbeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.counter=0
        self.client=SceneClient()

    def probe(self,client=None):
        self.counter+=1
        return collect_scene_probe(client or self.client,self.root/str(self.counter),region(),vector)

    def test_paired_stationary_actor_registers_frames_and_freezes_exact_global_request(self):
        result=self.probe()
        self.assertEqual(result['registration']['state'],'verified')
        self.assertEqual(result['registration']['method'],'paired_vehicle_actor_pose')
        self.assertEqual(result['registration']['evidenceRefs'],['registration.json'])
        self.assertEqual(result['request']['sizeMeters'],dict(x=12,y=12,z=8))
        self.assertEqual(result['request']['resolutionMeters'],.25)
        self.assertEqual(result['gridSummary']['cellCount'],73728)
        self.assertEqual(result['request']['centerGlobalNed'],dict(x=100.125,y=200.125,z=299.875))
        self.assertEqual(result['gridSummary']['globalToVehicleNedTranslation'],[-100.,-200.,-300.])
        self.assertIn('simListSceneObjects:^Drone\\.1$',self.client.calls)
        self.assertEqual(len(result['candidates']),6)
        self.assertEqual([c['candidateId'] for c in result['candidates']],
            ['view-origin','view-north','view-east','takeoff-transition','connection-1','connection-2'])
        self.assertTrue(all(c['status']=='free_sampled' and c['executionEligible'] is False for c in result['candidates']))
        self.assertFalse(result['executionEligible']);self.assertFalse(result['controlApplied'])
        self.assertNotIn('cellValues',json.dumps(result))
        self.assertEqual(set(result['files']),{p.name for p in (self.root/'1').iterdir()})
        self.assertTrue(Path(self.client.grid_args[-1]).is_absolute())

    def test_absent_exact_actor_uses_global_origin_only_and_leaves_local_queries_unknown(self):
        self.client.exact_actor=False
        result=self.probe()
        self.assertEqual(result['registration']['state'],'unknown')
        self.assertIn('exact_same_named_actor_not_unique',result['registration']['reasons'])
        self.assertEqual(result['request']['centerSelection'],'global_origin_diagnostic_only')
        self.assertEqual(result['request']['centerGlobalNed'],dict(x=.125,y=.125,z=-.125))
        self.assertIsNone(result['gridSummary']['globalToVehicleNedTranslation'])
        self.assertTrue(all(c['status']=='unknown' for c in result['candidates']))
        self.assertFalse(any(call.startswith('simGetObjectPose') for call in self.client.calls))

    def test_ambiguous_vehicle_list_never_guesses_a_frame_or_named_actor(self):
        for names in ([],['a','b'],[''],[' spaced ']):
            with self.subTest(names=names):
                client=SceneClient();client.names=names
                result=self.probe(client)
                self.assertEqual(result['registration']['state'],'unknown')
                self.assertTrue(all(c['status']=='unknown' for c in result['candidates']))

    def test_default_named_pose_or_axes_mismatch_does_not_register(self):
        for field in ('named_shift','orientation_mismatch'):
            with self.subTest(field=field):
                client=SceneClient();setattr(client,field,1. if field=='named_shift' else True)
                result=self.probe(client)
                self.assertEqual(result['registration']['state'],'unknown')
                self.assertTrue(all(c['status']=='unknown' for c in result['candidates']))

    def test_airborne_api_owned_or_fast_body_stops_before_export(self):
        for field,value in (('grounded',False),('api',True),('speed',.051)):
            with self.subTest(field=field):
                client=SceneClient();setattr(client,field,value)
                with self.assertRaises(ValueError): self.probe(client)
                self.assertNotIn('simCreateVoxelGrid',client.calls)

    def test_changed_settings_refuses_to_publish_registration(self):
        self.client.settings_change=True
        with self.assertRaisesRegex(ValueError,'settings changed'): self.probe()
        self.assertFalse((self.root/'1/registration.json').exists())

    def test_body_or_coordinate_drift_blocks_adoption(self):
        for field in ('body_shift_after','named_shift_after','global_shift_after'):
            with self.subTest(field=field):
                client=SceneClient();setattr(client,field,.02)
                with self.assertRaises(ValueError): self.probe(client)

    def test_non_increasing_timestamp_blocks_even_stationary_poses(self):
        self.client.timestamp_reversed=True
        with self.assertRaisesRegex(ValueError,'increasing'): self.probe()

    def test_rpc_must_return_literal_true_and_artifact_must_exist_and_fit_bound(self):
        for values in (dict(reply=False),dict(reply=1),dict(write_grid=False),dict(oversized_grid=True)):
            with self.subTest(values=values):
                client=SceneClient()
                for field,value in values.items(): setattr(client,field,value)
                with self.assertRaises(ValueError): self.probe(client)

    def test_occupied_cells_are_preserved_including_possible_own_vehicle(self):
        self.client.occupied=True
        result=self.probe()
        self.assertEqual(result['gridSummary']['occupiedCellCount'],73728)
        self.assertTrue(all(c['status']=='blocked' and c['executionEligible'] is False for c in result['candidates']))
        self.assertIn('own vehicle',result['collisionScope'])

    def test_existing_output_artifact_cannot_be_silently_adopted(self):
        target=self.root/'occupied';target.mkdir();(target/'collision.binvox').write_bytes(b'old')
        with self.assertRaises(ValueError): collect_scene_probe(self.client,target,region(),vector)
        self.assertEqual(self.client.calls,[])


if __name__=='__main__': unittest.main()
