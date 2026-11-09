"""P1.4 synthetic geometry + disposable runtime tests. These do not validate a scene."""
import base64
import copy
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from autms_runtime.budgets import BudgetExceeded
from autms_runtime.configuration import capture_context,resolve_configuration
from autms_runtime.engine import Runtime
from autms_runtime.regions import check_path,load_region,region_digest
from autms_runtime.store import Conflict

ROOT=Path(__file__).resolve().parents[1]


def p(x,y=0,z=-1.5): return dict(x=x,y=y,z=z)


def synthetic():
    region=load_region(ROOT,'city_spawn_low_candidate_v1')
    region.update(id='synthetic_geometry',mapVersion='synthetic_v1',label='仅合成测试',bounds=dict(min=[-10]*3,max=[10]*3))
    region['envelope'].update(bodyRadiusMeters=.1,localizationXYMeters=0,localizationZMeters=0,safetyMeters=0)
    region['freeVolumes']=[dict(id='free',min=[-10]*3,max=[10]*3)]
    return region


class GeometryTests(unittest.TestCase):
    def test_empty_real_candidate_is_unknown_and_ground_is_not_air(self):
        region=load_region(ROOT,'city_spawn_low_candidate_v1')
        checked=check_path(region,[p(0),p(2)])
        self.assertEqual(checked['geometryState'],'unknown')
        self.assertEqual(checked['marginsMeters'],dict(x=1.25,y=1.25,z=1.05))
        self.assertEqual(check_path(region,[p(0,z=1.6),p(0)])['geometryState'],'blocked')

    def test_clear_synthetic_geometry_never_grants_control_or_review(self):
        result=check_path(synthetic(),[p(-3),p(3)])
        self.assertEqual(result['geometryState'],'clear')
        self.assertFalse(result['executionEligible'])
        self.assertFalse(result['controlApplied'])
        self.assertIn('region_review_pending',result['blockingReasons'])

    def test_thin_obstacle_between_free_endpoints_is_blocked(self):
        region=synthetic()
        region['obstacleVolumes']=[dict(id='thin-wall',min=[-1e-8,-1,-3],max=[1e-8,1,-1])]
        result=check_path(region,[p(-3),p(3)])
        self.assertEqual(result['geometryState'],'blocked')
        self.assertEqual(result['segments'][0]['hits'][0]['volumeId'],'thin-wall')

    def test_tangency_and_vehicle_margin(self):
        region=synthetic()
        region['noEntryVolumes']=[dict(id='fence',min=[-.5,-1,-2],max=[.5,1,-1])]
        self.assertEqual(check_path(region,[p(-3,y=1.1),p(3,y=1.1)])['geometryState'],'blocked')
        self.assertEqual(check_path(region,[p(-3,y=1.101),p(3,y=1.101)])['geometryState'],'clear')

    def test_vertical_middle_of_path_is_checked_in_ned(self):
        region=synthetic()
        region['obstacleVolumes']=[dict(id='ceiling',min=[-1,-1,-2],max=[1,1,-1])]
        self.assertEqual(check_path(region,[p(0,z=-4),p(0,z=1)])['geometryState'],'blocked')

    def test_gap_is_unknown_even_with_known_endpoints(self):
        region=synthetic()
        region['freeVolumes']=[dict(id='left',min=[-10]*3,max=[-1,10,10]),dict(id='right',min=[1,-10,-10],max=[10]*3)]
        result=check_path(region,[p(-3),p(3)])
        self.assertEqual(result['geometryState'],'unknown')
        self.assertTrue(result['segments'][0]['uncoveredIntervals'])

    def test_overlapping_free_union_and_narrow_volume(self):
        region=synthetic()
        region['freeVolumes']=[dict(id='left',min=[-10]*3,max=[1,10,10]),dict(id='right',min=[0,-10,-10],max=[10]*3)]
        self.assertEqual(check_path(region,[p(-3),p(3)])['geometryState'],'clear')
        region['freeVolumes']=[dict(id='too-narrow',min=[-10,-.05,-10],max=[10,.05,10])]
        self.assertEqual(check_path(region,[p(-3),p(3)])['geometryState'],'unknown')

    def test_unknown_volume_overrides_declared_free(self):
        region=synthetic()
        region['unknownVolumes']=[dict(id='occluded',min=[-1,-1,-2],max=[1,1,-1])]
        self.assertEqual(check_path(region,[p(-3),p(3)])['geometryState'],'unknown')

    def test_all_segments_and_zero_length_are_checked(self):
        region=synthetic()
        self.assertEqual(check_path(region,[p(0),p(0)])['geometryState'],'clear')
        result=check_path(region,[p(0),p(1),p(12)])
        self.assertEqual([s['state'] for s in result['segments']],['clear','blocked'])

    def test_invalid_frame_coordinates_and_size_reject(self):
        for bad in (p(True),p(float('nan')),p(float('inf')),p(1e308),dict(x=0,y=0),dict(x=0,y=0,z=0,approved=True)):
            with self.subTest(bad=bad),self.assertRaises(ValueError): check_path(synthetic(),[p(0),bad])
        for points in ([],[p(0)],[p(0)]*65):
            with self.assertRaises(ValueError): check_path(synthetic(),points)
        with self.assertRaises(ValueError): check_path(synthetic(),[p(0),p(1)],'enu')


class RuntimePathTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.runtime=Runtime(ROOT,self.temp.name,capture=lambda r: self.fail('No capture or movement allowed'))

    def tearDown(self):
        self.runtime.close()
        self.temp.cleanup()

    def draft(self,limit=20,**kwargs):
        return self.runtime.create(dict(text='检查施工路口，不要降落',parser='offline',
            runConfigId='city_local_geometry_shadow_v1',budget=dict(maxPathChecks=limit),**kwargs))

    def check(self,mission,**kwargs):
        return self.runtime.check_path(mission['id'],dict(startSource='hypothetical',waypoints=[p(0),p(2)],**kwargs))

    def body_observation(self,mission):
        current,_=self.runtime.store.start(mission['id'])
        image=Path(self.temp.name)/'missions'/mission['id']/'observations'/'synthetic.png'
        image.parent.mkdir(parents=True,exist_ok=True)
        image.write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/l9sAAAAASUVORK5CYII='))
        packet=dict(capture_context(current),observationId='synthetic-body',imageRef=str(image),sha256=hashlib.sha256(image.read_bytes()).hexdigest(),
            clockSessionId=self.runtime.session,pose=p(100),bodyEstimateAfter=dict(available=True,
            source='getMultirotorState.kinematics_estimated',frame='airsim_ned',pose=p(0,z=1.6),
            receivedMonotonicNs=time.monotonic_ns(),synchronizedWithImage=False))
        self.runtime.store.change(mission['id'],'observation_captured',packet,latestObservation=packet,observationCount=1)
        return packet

    def test_draft_check_is_persisted_without_start_or_result_mutation(self):
        mission=self.draft()
        result=self.check(mission)
        after=self.runtime.store.get(mission['id'])
        self.assertEqual(result['geometryState'],'unknown')
        self.assertEqual(after['result'],mission['result'])
        self.assertEqual(after['state'],'draft')
        self.assertIsNone(after['runId'])
        self.assertIsNone(self.runtime.store.active())
        self.assertEqual(after['usage']['pathCheckRequests'],1)
        self.assertEqual(after['usage']['sensorFrameRequests'],0)
        self.assertEqual(self.runtime.store.events(mission['id'])[-1]['payload'],result)

    def test_default_and_legacy_tasks_are_not_silently_rebound(self):
        mission=self.runtime.create(dict(text='施工路口',parser='offline'))
        old=copy.deepcopy(mission)
        with self.assertRaises(Conflict): self.check(mission)
        self.assertEqual(self.runtime.store.get(mission['id']),old)

    def test_concurrent_budget_is_serialized(self):
        mission=self.draft(limit=2)
        def attempt(_):
            try: self.check(mission); return True
            except BudgetExceeded: return False
        with ThreadPoolExecutor(max_workers=6) as pool: successes=list(pool.map(attempt,range(8)))
        self.assertEqual(sum(successes),2)
        self.assertEqual(self.runtime.store.get(mission['id'])['usage']['pathCheckRequests'],2)

    def test_client_cannot_override_region_or_send_actions(self):
        mission=self.draft()
        for extra in (dict(regionSnapshot=synthetic()),dict(execute=True),dict(action='move'),dict(marginsMeters=0)):
            with self.assertRaises(ValueError): self.check(mission,**extra)
        self.assertEqual(self.runtime.store.get(mission['id'])['usage']['pathCheckRequests'],0)

    def test_region_snapshot_and_changed_asset_cannot_rebind_draft(self):
        mission=self.draft()
        current=copy.deepcopy(mission['contract']['runConfiguration'])
        current['regionSnapshot']['notes'].append('changed synthetic asset')
        current['regionDigest']=region_digest(current['regionSnapshot'])
        with patch('autms_runtime.engine.resolve_configuration',return_value=current),self.assertRaises(Conflict):
            self.runtime.start(mission['id'])
        self.assertEqual(mission['contract']['runConfiguration'],resolve_configuration(ROOT,'city_local_geometry_shadow_v1'))

    def test_recorded_start_is_body_not_camera_and_age_is_only_diagnostic(self):
        mission=self.draft()
        packet=self.body_observation(mission)
        result=self.runtime.check_path(mission['id'],dict(startSource='recorded_body',waypoints=[p(0)]))
        self.assertEqual(result['waypoints'][0],packet['bodyEstimateAfter']['pose'])
        self.assertNotEqual(result['waypoints'][0],packet['pose'])
        self.assertEqual(result['geometryState'],'blocked')
        self.assertFalse(result['executionEligible'])
        self.assertEqual(result['baseObservationId'],'synthetic-body')
        self.assertIn('historical_pose_not_execution_authority',result['blockingReasons'])

    def test_missing_or_foreign_body_observation_never_uses_camera(self):
        mission=self.draft()
        with self.assertRaises(ValueError):
            self.runtime.check_path(mission['id'],dict(startSource='recorded_body',waypoints=[p(0)]))
        packet=self.body_observation(mission)
        packet['bodyEstimateAfter']['available']=False
        with patch('autms_runtime.engine.observation',return_value=(packet,None)),self.assertRaises(ValueError):
            self.runtime.check_path(mission['id'],dict(startSource='recorded_body',waypoints=[p(0)]))
        with self.assertRaises(ValueError):
            self.runtime.check_path(mission['id'],dict(startSource='recorded_body',observationId='foreign',waypoints=[p(0)]))

    def test_old_clock_never_claims_fresh_body(self):
        mission=self.draft()
        packet=self.body_observation(mission)
        packet['clockSessionId']='other-runtime'
        with patch('autms_runtime.engine.observation',return_value=(packet,None)):
            result=self.runtime.check_path(mission['id'],dict(startSource='recorded_body',waypoints=[p(0)]))
        self.assertIsNone(result['bodyAgeSeconds'])
        self.assertIn('body_pose_not_current',result['blockingReasons'])

    def test_tampered_region_snapshot_rejected(self):
        mission=self.draft()
        contract=copy.deepcopy(mission['contract'])
        contract['runConfiguration']['regionSnapshot']['bounds']['max'][0]=100
        self.runtime.store.change(mission['id'],'synthetic_tampering',contract=contract)
        with self.assertRaises(ValueError): self.check(mission)


if __name__=='__main__': unittest.main()
