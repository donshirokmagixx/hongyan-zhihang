"""Synthetic paused A1/B/A2 causality checks; no RPC or scene mutation."""
import copy
import math
import unittest

from autms_runtime.attribution_geometry import analyze_attribution
from test_contact_geometry import fixture

BODY=dict(x=0.,y=0.,z=0.)
BOUNDS=dict(min=[-4.,-4.,-5.],max=[4.,4.,5.])


def samples(world=None,self_shape=None):
    world=world or (lambda x,y,z:z>=.25)
    self_shape=self_shape or (lambda x,y,z:abs(x)<.3 and abs(y)<.3 and -.3<z<.25)
    excluded=fixture(world,BOUNDS)
    enabled=fixture(lambda x,y,z:world(x,y,z) or self_shape(x,y,z),BOUNDS)
    return enabled,excluded,copy.deepcopy(enabled)


class AttributionGeometryTests(unittest.TestCase):
    def test_causal_difference_keeps_all_background_and_complete_contact_blocked(self):
        grids=samples();before=copy.deepcopy(grids)
        result=analyze_attribution(*grids,BODY)
        self.assertTrue(result['beforeEqualsRestored']);self.assertTrue(result['excludedIsSubset'])
        self.assertGreater(result['selfOnlyDifference']['count'],0)
        self.assertEqual(result['outsideBodyDifference']['count'],0)
        self.assertGreater(result['backgroundWorldWithinBodyEnvelope']['count'],0)
        self.assertEqual(result['backgroundInitial']['result']['status'],'blocked')
        self.assertEqual(result['backgroundFullCorridor']['result']['status'],'blocked')
        self.assertEqual(result['backgroundAboveSupportPlane']['result']['status'],'free_sampled')
        self.assertTrue(result['simulationScopedReviewReady'])
        self.assertEqual(result['backgroundGroundCandidate']['terrainSurfaceIntervalNed'],dict(min=.25,max=.5))
        self.assertEqual(result['supportPlaneClearance']['firstTestedAirborneRiseMeters'],1.25)
        self.assertFalse(result['executionEligible']);self.assertFalse(result['controlApplied'])
        self.assertFalse(result['rawCollisionResultsRewritten'])
        self.assertEqual(grids,before)

    def test_mixed_world_obstruction_within_body_is_not_erased(self):
        grids=samples(lambda x,y,z:z>=.25 or (abs(x)<.2 and abs(y)<.2 and -.6<z<0))
        result=analyze_attribution(*grids,BODY)
        self.assertGreater(result['backgroundWorldWithinBodyEnvelope']['count'],0)
        self.assertEqual(result['backgroundAboveSupportPlane']['result']['status'],'blocked')
        self.assertIn('background_above_support_plane_not_fully_clear_sampled',result['blockingReasons'])
        self.assertFalse(result['simulationScopedReviewReady'])

    def test_nonrestored_enabled_grid_blocks_even_if_background_is_clear(self):
        a,b,c=samples();values=bytearray(c['cellValues']);index=values.index(0);values[index]=1;c['cellValues']=bytes(values)
        result=analyze_attribution(a,b,c,BODY)
        self.assertFalse(result['beforeEqualsRestored'])
        self.assertGreater(result['restoredChangedCells']['count'],0)
        self.assertIn('enabled_state_not_bitwise_restored',result['blockingReasons'])

    def test_added_background_occupancy_is_not_excused_by_actor_toggle(self):
        a,b,c=samples();values=bytearray(b['cellValues']);index=values.index(0);values[index]=1;b['cellValues']=bytes(values)
        result=analyze_attribution(a,b,c,BODY)
        self.assertFalse(result['excludedIsSubset'])
        self.assertIn('excluded_observation_added_occupied_cells',result['blockingReasons'])

    def test_remote_removed_obstacle_is_not_self_even_when_shape_repeats(self):
        grids=samples(self_shape=lambda x,y,z:abs(x-2)<.2 and abs(y)<.2 and -.3<z<.25)
        result=analyze_attribution(*grids,BODY)
        self.assertGreater(result['outsideBodyDifference']['count'],0)
        self.assertIn('removed_cells_outside_registered_body_sphere',result['blockingReasons'])

    def test_zero_difference_cannot_prove_real_setter_effect(self):
        world=fixture(lambda x,y,z:z>=.25,BOUNDS)
        result=analyze_attribution(world,world,world,BODY)
        self.assertEqual(result['selfOnlyDifference']['count'],0)
        self.assertIn('no_actor_collision_dependency_observed',result['blockingReasons'])

    def test_mismatched_request_or_unknown_frame_is_rejected(self):
        a,b,c=samples()
        b=copy.deepcopy(b);b['request']['extraProvenance']='different'
        with self.assertRaisesRegex(ValueError,'identical frozen'):analyze_attribution(a,b,c,BODY)
        unknown=fixture(lambda x,y,z:False,BOUNDS,registered=False)
        with self.assertRaisesRegex(ValueError,'registered'):analyze_attribution(unknown,unknown,unknown,BODY)

    def test_invalid_grid_payload_and_nonfinite_inputs_are_rejected(self):
        a,b,c=samples();bad=copy.deepcopy(a);bad['cellValues']=a['cellValues'][:-1]
        with self.assertRaises(ValueError):analyze_attribution(bad,b,c,BODY)
        for value in (True,0.,-1.,2.01,float('nan'),float('inf'),10**1000):
            with self.subTest(value=value),self.assertRaises(ValueError):analyze_attribution(a,b,c,BODY,value)
        for hint in ({'reviewed':True},{'min':math.nan,'max':1.},{'min':0.,'max':2.}):
            with self.subTest(hint=hint),self.assertRaises(ValueError):analyze_attribution(a,b,c,BODY,support_hint=hint)

    def test_body_cell_boundary_is_checked_as_a_volume_not_only_its_center(self):
        grids=samples(self_shape=lambda x,y,z:.8<x<.95 and 0<y<.2 and -.2<z<0.)
        result=analyze_attribution(*grids,BODY)
        self.assertEqual(result['selfOnlyDifference']['count'],1)
        self.assertEqual(result['outsideBodyDifference']['count'],0)

    def test_nonzero_global_vehicle_translation_keeps_identical_local_classification(self):
        grids=samples();reference=analyze_attribution(*grids,BODY)
        shift=(10.,20.,30.)
        for grid in grids:
            # The synthetic fixture shares the two pose objects initially;
            # detach the global pose so local NED remains unchanged.
            registration=grid['request']['frameRegistration']
            registration['globalBodyPose']=copy.deepcopy(registration['globalBodyPose'])
            for axis,value in zip(('x','y','z'),shift):
                grid['request']['centerGlobalNed'][axis]+=value
                grid['request']['frameRegistration']['globalBodyPose']['pose'][axis]+=value
            for key in ('min','max'):
                grid['coverageGlobalNed'][key]=[a+b for a,b in zip(grid['coverageGlobalNed'][key],shift)]
                grid['request']['requestedBoundsGlobalNed'][key]=[a+b for a,b in zip(grid['request']['requestedBoundsGlobalNed'][key],shift)]
            grid['globalToVehicleNedTranslation']=[-v for v in shift]
        translated=analyze_attribution(*grids,BODY)
        self.assertEqual(translated['selfOnlyDifference'],reference['selfOnlyDifference'])
        self.assertEqual(translated['outsideBodyDifference'],reference['outsideBodyDifference'])
        self.assertEqual(translated['backgroundWorldWithinBodyEnvelope'],reference['backgroundWorldWithinBodyEnvelope'])
        self.assertTrue(translated['simulationScopedReviewReady'])

    def test_support_hint_does_not_replace_actual_background_surface(self):
        grids=samples()
        good=analyze_attribution(*grids,BODY,support_hint=dict(min=.25,max=.5))
        bad=analyze_attribution(*grids,BODY,support_hint=dict(min=0.,max=.25))
        self.assertTrue(good['simulationScopedReviewReady'])
        self.assertFalse(bad['simulationScopedReviewReady'])
        self.assertIn('support_hint_differs_from_counterfactual_background',bad['blockingReasons'])

    def test_coverage_gap_or_sparse_surface_stays_unreviewed(self):
        a,b,c=samples();outside=dict(x=3.,y=0.,z=0.)
        result=analyze_attribution(a,b,c,outside)
        self.assertFalse(result['simulationScopedReviewReady'])
        self.assertIn('background_full_envelope_or_corridor_not_covered',result['blockingReasons'])
        sparse=samples(world=lambda x,y,z:x>1.5 and z>=.25)
        result=analyze_attribution(*sparse,BODY)
        self.assertFalse(result['simulationScopedReviewReady'])
        self.assertIn('background_support_surface_not_supported',result['blockingReasons'])


if __name__=='__main__':unittest.main()
