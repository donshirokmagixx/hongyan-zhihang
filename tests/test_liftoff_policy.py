"""Synthetic phase/contact counterexamples, no RPC, clock reads or live files."""
import copy
import math
import unittest

from autms_runtime.liftoff_policy import analyze_liftoff,compute_grid_digest,_CHECKS
from test_contact_geometry import fixture

BODY=dict(x=0.,y=0.,z=0.)
ENVELOPE=dict(bodyRadiusMeters=.75,localizationXYMeters=.5,localizationZMeters=.3,
    safetyMeters=.25,reviewState='provisional')
SCENE=dict(pid=101,creationTicks='123456789',executable='E:/synthetic/CityEnviron.exe')
NOW='10000000000'
CONFIG='a'*64


def reviewed_facts(grid):
    digest=compute_grid_digest(grid)
    return dict(sceneGeneration=copy.deepcopy(SCENE),gridSceneGeneration=copy.deepcopy(SCENE),
        envelopeSceneGeneration=copy.deepcopy(SCENE),gridDigest=digest,configurationSha256=CONFIG,
        gridSensorTimestampNs=NOW,evaluatedSensorTimestampNs=NOW,
        checks={key:True for key in _CHECKS},
        contactSupport=dict(state='reviewed',attribution='reviewed_ground_support',
            sceneGeneration=copy.deepcopy(SCENE),gridDigest=digest,configurationSha256=CONFIG,
            currentContactVerified=True,observationSensorTimestampNs=NOW,
            evidenceRefs=['synthetic-reviewed-floor'],normalNed=[0.,0.,-1.],
            groundTopIntervalNed=dict(min=.25,max=.5),
            cellIndices=[index for index,value in enumerate(grid['cellValues']) if value]))


class LiftoffPolicyTests(unittest.TestCase):
    def setUp(self):
        self.grid=fixture(lambda x,y,z:z>=.25,dict(min=[-4.,-4.,-5.],max=[4.,4.,5.]))

    def test_default_partitions_full_rise_and_never_removes_contact_occupancy(self):
        before=copy.deepcopy(self.grid)
        result=analyze_liftoff(self.grid,BODY,ENVELOPE)
        self.assertEqual(result['envelope']['xyMarginMeters'],1.5)
        self.assertEqual(result['envelope']['zMarginMeters'],1.3)
        self.assertEqual([p['phase'] for p in result['phases']],['initial_contact','liftoff','airborne'])
        first,liftoff,airborne=result['phases']
        self.assertEqual(first['startPose'],BODY)
        self.assertEqual(first['endPose'],BODY)
        self.assertEqual(liftoff['startPose'],BODY)
        self.assertEqual(liftoff['endPose'],airborne['startPose'])
        self.assertEqual(airborne['endPose'],dict(BODY,z=-3.))
        self.assertEqual(first['result']['status'],'blocked')
        self.assertEqual(liftoff['result']['status'],'blocked')
        self.assertEqual(airborne['result']['status'],'free_sampled')
        self.assertEqual(result['handover']['riseMeters'],1.25)
        self.assertFalse(result['conditionalReadiness'])
        self.assertIn('current_contact_support_review_missing',result['missingPrerequisites'])
        self.assertEqual(result['occupiedCellsRetained'],sum(self.grid['cellValues']))
        self.assertEqual(self.grid,before)

    def test_bound_reviewed_floor_is_interpreted_without_rewriting_raw_blocked(self):
        result=analyze_liftoff(self.grid,BODY,dict(ENVELOPE,reviewState='reviewed'),
            dict(facts=reviewed_facts(self.grid)))
        self.assertTrue(result['conditionalReadiness'])
        self.assertEqual(result['missingPrerequisites'],[])
        self.assertEqual([p['geometricCheck'] for p in result['phases']],
            ['contact_explained','contact_explained','free_sampled'])
        for phase in result['phases'][:2]:
            self.assertEqual(phase['result']['status'],'blocked')
            self.assertEqual(phase['allowedContact']['unexplainedIntersections'],0)
            self.assertGreater(phase['allowedContact']['classifiedGroundIntersections'],0)
            self.assertTrue(phase['allowedContact']['rawCollisionResultUnchanged'])
        self.assertFalse(result['actionEligibility'])
        self.assertFalse(result['executionEligible'])
        self.assertFalse(result['acceptedAsCompletionEvidence'])
        self.assertFalse(result['controlApplied'])
        self.assertFalse(result['handover']['completeTakeoffPathVerified'])

    def test_annular_candidate_or_historical_collision_is_not_current_review(self):
        for value in (dict(state='candidate'),dict(state='historical_event',currentContactVerified=False)):
            facts=reviewed_facts(self.grid);facts['contactSupport']=value
            result=analyze_liftoff(self.grid,BODY,ENVELOPE,dict(facts=facts))
            self.assertFalse(result['contactSupport']['usable'])
            self.assertEqual(result['phases'][0]['geometricCheck'],'blocked')
            self.assertFalse(result['conditionalReadiness'])

    def test_side_or_self_cells_above_ground_remain_unexplained_even_if_listed(self):
        for obstacle in (lambda x,y,z:abs(x)<.3 and abs(y)<.3 and -.3<z<.25,
                         lambda x,y,z:1.<x<1.5 and abs(y)<.25 and -1.5<z<-1.):
            grid=fixture(lambda x,y,z:z>=.25 or obstacle(x,y,z))
            result=analyze_liftoff(grid,BODY,dict(ENVELOPE,reviewState='reviewed'),
                dict(handoverRiseMeters=1.25,facts=reviewed_facts(grid)))
            self.assertEqual(result['phases'][1]['geometricCheck'],'blocked')
            self.assertGreater(result['phases'][1]['allowedContact']['unexplainedIntersections'],0)
            self.assertFalse(result['conditionalReadiness'])

    def test_obstacle_between_clear_endpoints_blocks_continuous_airborne_segment(self):
        grid=fixture(lambda x,y,z:abs(x)<.25 and abs(y)<.25 and -1.75<z<-1.25)
        small=dict(bodyRadiusMeters=.1,localizationXYMeters=.05,localizationZMeters=.05,
            safetyMeters=.05,reviewState='provisional')
        result=analyze_liftoff(grid,BODY,small,dict(handoverRiseMeters=.25))
        airborne=result['phases'][2]
        self.assertEqual(airborne['result']['status'],'blocked')
        self.assertEqual(airborne['geometricCheck'],'blocked')
        self.assertEqual(airborne['startPose']['z'],-.25)
        self.assertEqual(airborne['endPose']['z'],-3.)

    def test_airborne_collision_cannot_use_ground_contact_allowance(self):
        facts=reviewed_facts(self.grid)
        result=analyze_liftoff(self.grid,BODY,dict(ENVELOPE,reviewState='reviewed'),
            dict(handoverRiseMeters=0.,facts=facts))
        phase=result['phases'][2]
        self.assertFalse(phase['allowedContact']['applicableDuringPhase'])
        self.assertEqual(phase['allowedContact']['classifiedGroundIntersections'],0)
        self.assertEqual(phase['geometricCheck'],'blocked')

    def test_unregistered_frame_cannot_look_free_or_explained(self):
        grid=fixture(lambda x,y,z:False,registered=False)
        result=analyze_liftoff(grid,BODY,ENVELOPE)
        self.assertTrue(all(p['result']['status']=='unknown' for p in result['phases']))
        self.assertIn('vehicle_frame_registration_missing',result['missingPrerequisites'])
        self.assertFalse(result['conditionalReadiness'])

    def test_partial_grid_coverage_never_becomes_complete_reviewed_contact(self):
        grid=fixture(lambda x,y,z:z>=.25,dict(min=[-1.,-1.,-4.],max=[1.,1.,4.]))
        result=analyze_liftoff(grid,BODY,dict(ENVELOPE,reviewState='reviewed'),dict(facts=reviewed_facts(grid)))
        self.assertFalse(result['phases'][0]['result']['coverageComplete'])
        self.assertNotEqual(result['phases'][0]['geometricCheck'],'contact_explained')
        self.assertFalse(result['conditionalReadiness'])

    def test_stale_future_generation_digest_and_review_gates_are_explicit(self):
        mutations=[('gridSensorTimestampNs','1','grid_observation_stale_future_or_missing'),
            ('gridSensorTimestampNs','20000000000','grid_observation_stale_future_or_missing'),
            ('gridDigest','b'*64,'grid_digest_mismatch_or_missing'),
            ('gridSceneGeneration',dict(SCENE,creationTicks='999'),'grid_scene_generation_mismatch_or_missing'),
            ('envelopeSceneGeneration',dict(SCENE,pid=999),'envelope_scene_generation_mismatch_or_missing')]
        for key,value,reason in mutations:
            with self.subTest(key=key,value=value):
                facts=reviewed_facts(self.grid);facts[key]=value
                result=analyze_liftoff(self.grid,BODY,dict(ENVELOPE,reviewState='reviewed'),dict(facts=facts))
                self.assertIn(reason,result['missingPrerequisites'])
                self.assertFalse(result['conditionalReadiness'])
        result=analyze_liftoff(self.grid,BODY,ENVELOPE,dict(facts=reviewed_facts(self.grid)))
        self.assertIn('geometry_envelope_review_pending',result['missingPrerequisites'])

    def test_missing_current_contact_or_reviewed_cell_binding_is_rejected(self):
        changes=[('currentContactVerified',False),('gridDigest','c'*64),
            ('configurationSha256','c'*64),('observationSensorTimestampNs','1'),
            ('normalNed',[0.,0.,1.]),('evidenceRefs',[]),('cellIndices',[True]),
            ('cellIndices',[0,0]),('groundTopIntervalNed',dict(min=.25,max=1.))]
        for key,value in changes:
            with self.subTest(key=key):
                facts=reviewed_facts(self.grid);facts['contactSupport'][key]=value
                result=analyze_liftoff(self.grid,BODY,dict(ENVELOPE,reviewState='reviewed'),dict(facts=facts))
                self.assertFalse(result['contactSupport']['usable'])
                self.assertFalse(result['conditionalReadiness'])

    def test_grid_digest_binds_cells_and_frame_request(self):
        digest=compute_grid_digest(self.grid)
        altered=copy.deepcopy(self.grid)
        altered['cellValues']=bytes([1-self.grid['cellValues'][0]])+self.grid['cellValues'][1:]
        self.assertNotEqual(compute_grid_digest(altered),digest)
        altered=copy.deepcopy(self.grid)
        altered['request']['frameRegistration']['evidenceRefs']=['different-proof']
        self.assertNotEqual(compute_grid_digest(altered),digest)

    def test_zero_rise_is_diagnostic_only_and_explicit_split_is_bounded(self):
        result=analyze_liftoff(self.grid,BODY,ENVELOPE,dict(riseMeters=0.))
        self.assertIn('zero_rise_not_a_liftoff_action',result['missingPrerequisites'])
        self.assertEqual(result['targetPose'],BODY)
        with self.assertRaises(ValueError):analyze_liftoff(self.grid,BODY,ENVELOPE,dict(riseMeters=1.,handoverRiseMeters=2.))

    def test_request_rejects_horizontal_descent_boolean_and_nonfinite_values(self):
        for request in (dict(riseMeters=True),dict(riseMeters=-1.),dict(riseMeters=3.1),
                        dict(riseMeters=math.inf),dict(riseMeters=math.nan),dict(riseMeters=10**1000),
                        dict(targetPose=dict(x=1.,y=0.,z=-3.)),dict(targetPose=dict(x=0.,y=0.,z=1.)),
                        dict(unrestricted=True)):
            with self.subTest(request=request),self.assertRaises(ValueError):
                analyze_liftoff(self.grid,BODY,ENVELOPE,request)

    def test_invalid_grid_or_age_policy_is_not_accepted(self):
        changed=copy.deepcopy(self.grid);changed['coverageGlobalNed']['min'][0]+=.5
        with self.assertRaises(ValueError):analyze_liftoff(changed,BODY,ENVELOPE)
        for age in (0.,31.,True,math.nan):
            with self.subTest(age=age),self.assertRaises(ValueError):
                analyze_liftoff(self.grid,BODY,ENVELOPE,dict(facts=dict(maxObservationAgeSeconds=age)))


if __name__=='__main__':unittest.main()
