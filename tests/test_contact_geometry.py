"""Synthetic contact/airborne counterexamples; no RPC, motion, or data mutation."""
import copy
import math
import unittest

from autms_runtime.contact_geometry import analyze_contact
from autms_runtime.voxel_geometry import request_from_bounds,decode_binvox,query_aabb

BODY=dict(x=0.,y=0.,z=0.)
TARGET=dict(x=0.,y=0.,z=-2.)
ENVELOPE=dict(bodyRadiusMeters=.3,localizationXYMeters=.1,localizationZMeters=.1,
              safetyMeters=.1,reviewState='provisional')


def fixture(occupied,bounds=None,res=.25,registered=True):
    bounds=bounds or dict(min=[-4.,-4.,-4.],max=[4.,4.,4.])
    pose=dict(pose=BODY,orientation=dict(w=1.,x=0.,y=0.,z=0.))
    registration=dict(state='verified',method='paired_vehicle_actor_pose',actorName='fixture',sameActorConfirmed=True,
        stationaryVerified=True,globalBodyPose=pose,vehicleBodyPose=pose,evidenceRefs=['synthetic']) if registered else dict(state='unknown')
    request=request_from_bounds(bounds,res,registration)
    nx,ny,nz=(int(round(request['sizeMeters'][axis]/res)) for axis in ('x','y','z'))
    values=[]
    # Independent physical fixture coordinates for a symmetric requested box.
    for j in range(ny):
        y=bounds['min'][1]+(j+.5)*res
        for k in range(nz):
            z=bounds['max'][2]-(k+.5)*res
            for i in range(nx):
                x=bounds['min'][0]+(i+.5)*res
                values.append(int(bool(occupied(x,y,z))))
    encoded=bytearray();value=values[0];count=0
    for bit in values:
        if bit!=value or count==255:
            encoded.extend((value,count));value=bit;count=0
        count+=1
    encoded.extend((value,count))
    header=('#binvox 1\ndim %d %d %d\ntranslate 0 0 0\nscale 1\ndata\n'%(nx,nz,ny)).encode()
    return decode_binvox(header+bytes(encoded),request)


class ContactGeometryTests(unittest.TestCase):
    def test_flat_surface_is_an_interval_candidate_not_registered_ground(self):
        grid=fixture(lambda x,y,z:z>=.25)
        before=copy.deepcopy(grid)
        result=analyze_contact(grid,BODY,ENVELOPE,TARGET)
        surface=result['supportCandidate']
        self.assertEqual(surface['state'],'candidate')
        self.assertEqual(surface['terrainSurfaceIntervalNed'],dict(min=.25,max=.5))
        self.assertEqual(surface['supportedColumns'],surface['expectedColumns'])
        self.assertGreaterEqual(surface['expectedColumns'],100)
        self.assertEqual(result['contact']['result']['status'],'blocked')
        # A center rising .25m still touches the occupied .25m face with a .5m
        # envelope. .5m is the first tested full segment without that contact.
        self.assertEqual(result['airborneCandidates'][1]['result']['status'],'blocked')
        self.assertEqual(result['handoverSuggestion']['minimumTestedRiseMeters'],.5)
        self.assertFalse(result['handoverSuggestion']['completeTakeoffPathVerified'])
        self.assertTrue(result['handoverSuggestion']['contactPhaseGap']['unresolved'])
        self.assertEqual(grid,before)

    def test_own_center_occupancy_is_retained_and_raises_the_sampled_threshold(self):
        grid=fixture(lambda x,y,z:z>=.25 or (abs(x)<.3 and abs(y)<.3 and -.3<z<.25))
        result=analyze_contact(grid,BODY,ENVELOPE,TARGET)
        self.assertEqual(result['supportCandidate']['terrainSurfaceIntervalNed'],dict(min=.25,max=.5))
        self.assertEqual(result['handoverSuggestion']['minimumTestedRiseMeters'],1.)
        self.assertEqual(result['handoverSuggestion']['contactPhaseGap']['result']['status'],'blocked')
        self.assertEqual(result['occupiedCellsRetained'],grid['occupiedCellCount'])
        self.assertIn('own_vehicle_collision',result['unresolved'])

    def test_step_and_sloping_support_are_not_flat_ground_candidates(self):
        for occupied in (lambda x,y,z:z>=(0. if x<0 else .75),
                         lambda x,y,z:z>=(.25+.25*x)):
            with self.subTest(occupied=occupied):
                result=analyze_contact(fixture(occupied),BODY,ENVELOPE,TARGET)
                self.assertEqual(result['supportCandidate']['state'],'unknown')
                self.assertIn('annular_surface_not_flat_at_grid_resolution',result['supportCandidate']['reasons'])
                self.assertEqual(result['handoverSuggestion']['state'],'unknown')

    def test_sparse_support_does_not_register_a_surface_or_handover(self):
        result=analyze_contact(fixture(lambda x,y,z:x>1.5 and z>=.25),BODY,ENVELOPE,TARGET)
        self.assertLess(result['supportCandidate']['supportRatio'],.9)
        self.assertEqual(result['supportCandidate']['state'],'unknown')
        self.assertEqual(result['handoverSuggestion']['state'],'unknown')

    def test_ring_or_vertical_search_coverage_gap_remains_unknown(self):
        grid=fixture(lambda x,y,z:z>=.25,dict(min=[-1.,-1.,-2.],max=[1.,1.,2.]))
        result=analyze_contact(grid,BODY,ENVELOPE,dict(x=0.,y=0.,z=-1.))
        self.assertFalse(result['supportCandidate']['coverageComplete'])
        self.assertGreater(result['supportCandidate']['expectedColumns'],result['supportCandidate']['coveredColumns'])
        self.assertEqual(result['supportCandidate']['state'],'unknown')
        self.assertEqual(result['handoverSuggestion']['state'],'unknown')

    def test_unknown_registration_never_queries_as_if_global_equals_local(self):
        result=analyze_contact(fixture(lambda x,y,z:z>=.25,registered=False),BODY,ENVELOPE,TARGET)
        self.assertFalse(result['bodyInsideCoverage'])
        self.assertEqual(result['supportCandidate']['reasons'],['global_vehicle_frame_unregistered'])
        self.assertTrue(all(row['result']['status']=='unknown' for row in result['airborneCandidates']))
        self.assertEqual(result['handoverSuggestion']['state'],'unknown')

    def test_body_outside_recorded_grid_has_no_handover(self):
        result=analyze_contact(fixture(lambda x,y,z:z>=.25),dict(x=10.,y=0.,z=0.),ENVELOPE,dict(x=10.,y=0.,z=-2.))
        self.assertFalse(result['bodyInsideCoverage'])
        self.assertEqual(result['handoverSuggestion']['state'],'unknown')

    def test_obstacle_between_clear_endpoints_blocks_whole_segment(self):
        grid=fixture(lambda x,y,z:z>=.75 or (abs(x)<.25 and abs(y)<.25 and -1.75<z<-1.25))
        envelope=dict(bodyRadiusMeters=.1,localizationXYMeters=.05,localizationZMeters=.05,safetyMeters=.05,reviewState='provisional')
        result=analyze_contact(grid,BODY,envelope,dict(x=0.,y=0.,z=-3.))
        row=result['airborneCandidates'][1]
        for center in (row['centerPose'],result['targetPose']):
            endpoint=dict(id='endpoint',min=[center[a]-.2 for a in ('x','y','z')],max=[center[a]+.2 for a in ('x','y','z')])
            self.assertEqual(query_aabb(grid,endpoint)['status'],'free_sampled')
        self.assertEqual(row['result']['status'],'blocked')

    def test_fixed_budget_and_all_phase_results_never_become_flight_authority(self):
        result=analyze_contact(fixture(lambda x,y,z:z>=.25),BODY,ENVELOPE,TARGET)
        self.assertEqual([r['riseMeters'] for r in result['airborneCandidates']],[n*.25 for n in range(13)])
        self.assertFalse(result['executionEligible'])
        self.assertFalse(result['acceptedAsCompletionEvidence'])
        self.assertTrue(all(not r['executionEligible'] and not r['result']['executionEligible'] for r in result['airborneCandidates']))
        self.assertFalse(result['handoverSuggestion']['executionEligible'])

    def test_large_ring_is_bounded_instead_of_exploding_computation(self):
        grid=fixture(lambda x,y,z:False,dict(min=[-.5,-.5,-.5],max=[.5,.5,.5]),res=.05)
        envelope=dict(ENVELOPE,bodyRadiusMeters=10.)
        result=analyze_contact(grid,BODY,envelope,TARGET)
        self.assertEqual(result['supportCandidate']['reasons'],['surface_column_budget_exceeded'])
        self.assertEqual(result['handoverSuggestion']['state'],'unknown')

    def test_invalid_points_envelopes_and_grid_metadata_are_rejected(self):
        grid=fixture(lambda x,y,z:False)
        for body in (dict(x=True,y=0,z=0),dict(x=math.nan,y=0,z=0),dict(x=10**1000,y=0,z=0),dict(x=0,y=0)):
            with self.subTest(body=body),self.assertRaises(ValueError): analyze_contact(grid,body,ENVELOPE,TARGET)
        for envelope in (dict(ENVELOPE,bodyRadiusMeters=0),dict(ENVELOPE,safetyMeters=-1),dict(ENVELOPE,reviewState='assumed')):
            with self.subTest(envelope=envelope),self.assertRaises(ValueError): analyze_contact(grid,BODY,envelope,TARGET)
        with self.assertRaises(ValueError): analyze_contact(grid,BODY,ENVELOPE,dict(x=0,y=0,z=1))
        changed=copy.deepcopy(grid);changed['coverageGlobalNed']['min'][0]+=1
        with self.assertRaises(ValueError): analyze_contact(changed,BODY,ENVELOPE,TARGET)
        changed=copy.deepcopy(grid);changed['cellValues']=b'\2'+changed['cellValues'][1:]
        with self.assertRaises(ValueError): analyze_contact(changed,BODY,ENVELOPE,TARGET)

if __name__=='__main__': unittest.main()
