"""Synthetic finite-route timelines: no native commands, processes or flight."""
import copy
import unittest

from autms_runtime.horizontal_stage import HorizontalStage
from autms_runtime.vertical_guard import GuardConflict
from test_vertical_guard import Clock, binding


def plan():
    start=dict(x=0.,y=0.,z=-2.8)
    return dict(scope='native_horizontal_out_and_back_trial_only',state='simulation_horizontal_trial_reviewed',
        frame='vehicle_local_ned',routeAxis='vehicle_local_ned_positive_x_not_body_forward',
        nominalRiseMeters=2.8,horizontalOffsetMeters=.4,origin=dict(x=0.,y=0.,z=0.),
        deviationBounds=dict(maxCrossTrackXYMeters=.15,minRiseMeters=2.6,maxRiseMeters=3.),
        airborneRoute=[start,dict(start,x=.4),copy.deepcopy(start)],
        independentReturnAllowed=True,sourceValidUntilMonotonic=70.,rawOccupancyMasked=False,
        generalFlightEnabled=False,executionEligible=False,pathCheck=dict(geometryState='clear'),
        completeSweptVolume=dict(result=dict(status='free_sampled',coverageComplete=True)))


class HorizontalStageTests(unittest.TestCase):
    def test_registered_hold_band_accepts_settled_height_but_rejects_outside(self):
        clock=Clock()
        for z in (-2.6,-2.795117139816284,-3.):
            stage=HorizontalStage(binding(),dict(x=0.,y=0.,z=0.),plan(),z,13.,clock)
            self.assertEqual(stage.anchor_z,z)
        for z in (-2.59,-3.01):
            with self.assertRaises(ValueError):HorizontalStage(binding(),dict(x=0.,y=0.,z=0.),plan(),z,13.,clock)

    def setUp(self):
        self.clock=Clock();self.binding=binding();self.count=0
        self.stage=self.make();self.x=0.;self.y=0.;self.z=-2.8

    def make(self, **changes):
        kwargs=dict(binding=self.binding,origin=dict(x=0.,y=0.,z=0.),reviewed_plan=plan(),
            anchor_z=-2.8,heartbeat_deadline=13.,clock=self.clock)
        kwargs.update(changes);return HorizontalStage(**kwargs)

    def sample(self, **changes):
        self.count+=1
        p=dict(x=self.x,y=self.y,z=self.z)
        result=dict(sensorTimestampNs=str(self.count),position=p,referencePosition=copy.deepcopy(p),
            positionSampleSkewSeconds=.01,speed=0.,tiltDeg=0.,landed=False,apiControl=True)
        result.update(changes);return result

    def step(self, **changes):
        return self.stage.step(self.sample(**changes),self.binding,self.clock.now)

    def advance(self, seconds=.2, heartbeat=True, **changes):
        self.clock.step(seconds)
        if heartbeat:self.stage.heartbeat(self.binding)
        return self.step(**changes)

    def ack(self):
        p=self.stage.status()['pendingProposal'];self.assertIsNotNone(p)
        receipts=({'brake_hold_z':'brake-'+p['id']} if p['action']=='brake_hold_z' else
            {'nudge_horizontal':'nudge-'+p['id']})
        self.stage.ack(p['id'],receipts);return p,receipts

    def settle(self, heartbeat=True):
        for _ in range(6):result=self.advance(heartbeat=heartbeat)
        return result

    def target(self):
        self.step();self.ack();self.x=.36
        status=self.advance();self.assertEqual(status['phase'],'outbound_stopping')
        self.ack();return self.settle()

    def returning(self):
        status=self.target();self.assertEqual(status['phase'],'checkpoint')
        for _ in range(5):status=self.advance()
        self.assertEqual(status['phase'],'returning');return status

    def test_fixed_plan_required_and_no_client_arbitrary_route(self):
        for key,value in [('scope','city'),('state','pending'),('frame','body'),
                ('horizontalOffsetMeters',1.),('independentReturnAllowed',False),
                ('executionEligible',True),('sourceValidUntilMonotonic',10.),
                ('rawOccupancyMasked',True),('generalFlightEnabled',True)]:
            bad=plan();bad[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):self.make(reviewed_plan=bad)
        for key in ('airborneRoute','deviationBounds','pathCheck','completeSweptVolume'):
            bad=plan();bad[key]={}
            with self.subTest(key=key),self.assertRaises(ValueError):self.make(reviewed_plan=bad)

    def test_anchor_and_inherited_lease_cannot_be_loosened(self):
        for kwargs in (dict(anchor_z=-3.1),dict(anchor_z=-2.59),dict(anchor_z=True),
                dict(heartbeat_deadline=13.001),dict(heartbeat_deadline=10.),dict(heartbeat_deadline=True)):
            with self.subTest(kwargs=kwargs),self.assertRaises((ValueError,GuardConflict)):self.make(**kwargs)

    def test_first_motion_is_fixed_typed_proposal_and_retains_ownership(self):
        status=self.step();p=status['pendingProposal']
        self.assertEqual(p['action'],'nudge_horizontal')
        self.assertEqual(p['parameters'],dict(direction=1,hold_z=-2.8))
        self.assertIs(type(p['parameters']['direction']),int)
        self.assertFalse(status['handoffReady']);self.assertTrue(status['retainOwnership'])
        self.assertFalse(status['acceptedAsCompletionEvidence']);self.assertEqual(status['missionSuccess'],'unknown')
        self.assertEqual(status['checkpoint']['evidenceState'],'not_collected')

    def test_repeated_step_before_receipt_does_not_duplicate_proposal(self):
        p=self.step()['pendingProposal'];self.clock.step(.1)
        self.assertEqual(self.step()['pendingProposal'],p)

    def test_exact_ack_idempotent_and_different_receipt_rejected(self):
        self.step();p,r=self.ack();self.stage.ack(p['id'],r)
        self.assertEqual(self.stage.status()['pulseCounts']['outbound'],1)
        with self.assertRaises(GuardConflict):self.stage.ack(p['id'],{'nudge_horizontal':'other'})
        with self.assertRaises(GuardConflict):self.stage.ack('unknown',r)

    def test_receipt_types_and_sets_are_exact(self):
        p=self.step()['pendingProposal']
        for receipts in ({},{'stop':'s'},{'nudge_horizontal':''},{'nudge_horizontal':True},
                {'nudge_horizontal':'n','extra':'x'}):
            with self.subTest(receipts=receipts),self.assertRaises(ValueError):self.stage.ack(p['id'],receipts)

    def test_pulses_are_at_least_point_two_seconds_apart(self):
        self.step();self.ack();status=self.advance(.1)
        self.assertIsNone(status['pendingProposal'])
        self.assertEqual(self.advance(.1)['pendingProposal']['action'],'nudge_horizontal')

    def test_endpoint_stop_receipt_is_not_stationarity(self):
        self.step();self.ack();self.x=.36
        status=self.advance();self.assertFalse(status['stopConfirmed'])
        self.assertEqual(status['pendingProposal']['action'],'brake_hold_z')
        self.ack();self.assertFalse(self.advance()['stopConfirmed'])
        self.assertEqual(self.stage.status()['checkpoint']['state'],'pending')

    def test_entire_route_dwell_return_and_home_handoff(self):
        self.returning();status=self.advance();self.assertEqual(status['pendingProposal']['parameters']['direction'],-1)
        self.ack();self.x=.03;status=self.advance()
        self.assertEqual(status['phase'],'home_stopping');self.ack()
        status=self.settle();self.assertTrue(status['handoffReady']);self.assertTrue(status['completed'])
        self.assertTrue(status['stopConfirmed']);self.assertEqual(status['checkpoint']['state'],'visited')
        self.assertEqual(status['checkpoint']['evidenceState'],'not_collected')
        self.assertIsNone(status['pendingProposal']);self.assertFalse(status['landingProposed'])

    def test_target_requires_both_estimate_and_sim_reference(self):
        self.step();self.ack();self.x=.4
        status=self.advance(referencePosition=dict(x=.3,y=0.,z=-2.8))
        self.assertEqual(status['phase'],'outbound');self.assertEqual(status['checkpoint']['state'],'pending')

    def test_initial_not_home_or_not_stopped_is_quarantined(self):
        for changes in (dict(position=dict(x=.1,y=0.,z=-2.8)),dict(speed=.06)):
            self.stage=self.make();status=self.step(**changes)
            self.assertTrue(status['quarantined']);self.assertFalse(status['handoffReady'])
            self.assertEqual(status['pendingProposal']['action'],'brake_hold_z')

    def test_dual_corridor_bounds_height_speed_tilt_and_ownership(self):
        bad_cases=[dict(position=dict(x=.551,y=0.,z=-2.8)),dict(referencePosition=dict(x=0.,y=.151,z=-2.8)),
            dict(referencePosition=dict(x=0.,y=0.,z=-3.001)),dict(position=dict(x=0.,y=0.,z=-2.59)),
            dict(position=dict(x=0.,y=0.,z=-2.64)),dict(speed=.501),dict(tiltDeg=15.01),
            dict(apiControl=False),dict(landed=True),dict(positionSampleSkewSeconds=.101)]
        for changes in bad_cases:
            self.stage=self.make();status=self.step(**changes)
            with self.subTest(changes=changes):
                self.assertTrue(status['quarantined']);self.assertFalse(status['handoffReady'])
                self.assertEqual(status['pendingProposal']['action'],'brake_hold_z')

    def test_collision_never_blindly_returns_or_hands_off(self):
        self.step();self.ack();self.x=.25;self.clock.step(.2)
        status=self.stage.step(self.sample(),self.binding,self.clock.now,True)
        self.assertTrue(status['quarantined']);self.assertEqual(status['reason'],'new_collision')
        self.ack();status=self.settle(heartbeat=False)
        self.assertFalse(status['handoffReady']);self.assertIsNone(status['pendingProposal'])

    def test_binding_mismatch_requests_stop_only(self):
        other=copy.deepcopy(self.binding);other['commandId']='other'
        status=self.stage.step(self.sample(),other,self.clock.now)
        self.assertTrue(status['quarantined']);self.assertEqual(status['pendingProposal']['action'],'brake_hold_z')

    def test_frozen_or_stale_telemetry_is_quarantined(self):
        t=self.sample();self.stage.step(t,self.binding,self.clock.now);self.clock.step(.1)
        self.assertTrue(self.stage.step(t,self.binding,self.clock.now)['quarantined'])
        self.stage=self.make(heartbeat_deadline=self.clock.now+3.)
        self.assertTrue(self.stage.step(self.sample(),self.binding,self.clock.now-.501)['quarantined'])

    def test_receive_gap_is_not_repaired_by_late_new_sample(self):
        self.step();self.clock.step(.501)
        status=self.step();self.assertTrue(status['quarantined'])
        self.assertEqual(status['reason'],'telemetry_receive_timeout')

    def test_abort_cancels_pending_movement_and_returns_under_separate_policy(self):
        self.step();self.ack();self.x=.2;self.advance();self.stage.abort(self.binding)
        status=self.stage.status();self.assertEqual(status['pendingProposal']['action'],'brake_hold_z')
        self.assertTrue(status['independentRecovery']);self.ack()
        status=self.settle();self.assertEqual(status['phase'],'returning')
        status=self.advance();self.assertEqual(status['pendingProposal']['parameters']['direction'],-1)
        self.ack();self.x=.02;self.advance();self.ack();status=self.settle()
        self.assertTrue(status['handoffReady']);self.assertEqual(status['firstReason'],'operator_abort')
        self.assertEqual(status['checkpoint']['state'],'pending')

    def test_expired_heartbeat_never_revives_but_finite_return_may_proceed(self):
        self.step();self.ack();self.x=.2
        for _ in range(16):self.advance(heartbeat=False)
        status=self.stage.status();self.assertTrue(status['heartbeatExpired'])
        self.assertEqual(status['phase'],'recovery_stopping');self.assertTrue(status['independentRecovery'])
        with self.assertRaises(GuardConflict):self.stage.heartbeat(self.binding)
        self.ack();self.settle(heartbeat=False)
        status=self.advance(heartbeat=False);self.assertEqual(status['pendingProposal']['parameters']['direction'],-1)
        self.ack();self.x=.02;self.advance(heartbeat=False);self.ack();status=self.settle(heartbeat=False)
        self.assertTrue(status['handoffReady']);self.assertEqual(status['firstReason'],'heartbeat_expired')
        self.assertEqual(status['heartbeatDeadline'],13.)

    def test_source_expiry_while_stopped_cannot_create_return(self):
        p=plan();p['sourceValidUntilMonotonic']=10.4;self.stage=self.make(reviewed_plan=p)
        self.step();self.ack();self.x=.2;self.advance();self.stage.abort(self.binding);self.ack()
        status=self.advance(.21,heartbeat=False)
        self.assertTrue(status['quarantined']);self.assertIn('reviewed_source_expired',status['reasons'])
        self.assertFalse(status['handoffReady']);self.assertIsNone(status['pendingProposal'])
        self.assertTrue(status['stopReceiptRecorded']);self.assertEqual(status['brakeAttempts'],1)

    def test_first_reason_is_preserved_when_later_hard_fault_occurs(self):
        self.step();self.stage.abort(self.binding);self.stage.fail('native_command_failed')
        status=self.stage.status();self.assertEqual(status['firstReason'],'operator_abort')
        self.assertTrue(status['quarantined']);self.assertIn('native_command_failed',status['reasons'])

    def test_stop_confirmation_restarts_when_motion_returns(self):
        self.step();self.ack();self.x=.36;self.advance();self.ack();self.advance();self.advance()
        self.advance(speed=.06)
        for _ in range(4):status=self.advance()
        self.assertFalse(status['stopConfirmed']);self.assertEqual(status['checkpoint']['state'],'pending')
        status=self.advance();self.assertEqual(status['checkpoint']['state'],'pending')
        status=self.advance();self.assertEqual(status['checkpoint']['state'],'visited')

    def test_leg_pulse_budget_cannot_loop_forever(self):
        self.step()
        for _ in range(30):
            self.ack();status=self.advance()
            if status['phase']!='outbound':break
        self.assertEqual(status['phase'],'recovery_stopping')
        self.assertEqual(status['reason'],'outbound_budget_exhausted')
        self.assertEqual(status['pulseCounts']['outbound'],30)

    def test_checkpoint_drift_does_not_claim_completed_evidence(self):
        self.target();self.x=.3;status=self.advance()
        self.assertTrue(status['quarantined']);self.assertFalse(status['handoffReady'])
        self.assertEqual(status['checkpoint']['evidenceState'],'not_collected')

    def test_return_budget_stops_without_away_landing_handoff(self):
        self.returning()
        for _ in range(31):
            status=self.advance()
            if status['phase']!='returning':break
            if status['pendingProposal']:self.ack()
        self.assertTrue(status['quarantined']);self.assertEqual(status['reason'],'return_budget_exhausted')
        self.assertFalse(status['handoffReady']);self.assertEqual(status['pendingProposal']['action'],'brake_hold_z')

    def test_elapsed_leg_budget_stops_even_when_no_proposal_was_executed(self):
        self.step()
        for _ in range(41):status=self.advance()
        self.assertEqual(status['phase'],'recovery_stopping')
        self.assertEqual(status['reason'],'outbound_budget_exhausted')
        self.assertEqual(status['pulseCounts']['outbound'],0)

    def test_total_budget_cannot_be_extended_with_heartbeats(self):
        self.step();self.stage.abort(self.binding)
        # With no receipt this remains stop-only while samples and owner stay fresh.
        for _ in range(121):
            self.clock.step(.2)
            try:self.stage.heartbeat(self.binding)
            except GuardConflict:pass
            status=self.step()
        self.assertTrue(status['quarantined']);self.assertIn('horizontal_total_budget_exhausted',status['reasons'])
        self.assertFalse(status['handoffReady']);self.assertEqual(status['pendingProposal']['action'],'brake_hold_z')

    def test_reversed_clock_and_missing_reference_are_quarantined(self):
        self.step();self.clock.now-=.1
        status=self.stage.status();self.assertTrue(status['quarantined'])
        self.assertEqual(status['pendingProposal']['action'],'brake_hold_z')
        self.clock.now=10.;self.stage=self.make()
        status=self.step(referencePosition=None)
        self.assertTrue(status['quarantined']);self.assertEqual(status['pendingProposal']['action'],'brake_hold_z')

    def test_bad_collision_event_type_cannot_be_treated_as_false(self):
        status=self.stage.step(self.sample(),self.binding,self.clock.now,collision_event=0)
        self.assertTrue(status['quarantined']);self.assertEqual(status['pendingProposal']['action'],'brake_hold_z')

    def test_brake_ack_requires_its_exact_native_receipt_before_confirmation(self):
        self.step();self.stage.abort(self.binding);p=self.stage.status()['pendingProposal']
        for receipts in ({'stop':'s'},{'stop':'s','hover':'h'},{'brake_hold_z':'b','hover':'h'},
                {'brake_hold_z':True},{'brake_hold_z':''}):
            with self.subTest(receipts=receipts),self.assertRaises(ValueError):self.stage.ack(p['id'],receipts)
        status=self.settle();self.assertFalse(status['stopConfirmed']);self.assertFalse(status['handoffReady'])

    def test_brake_proposal_is_single_fixed_hold_altitude_command(self):
        self.step();self.ack();self.x=.36
        status=self.advance();p=status['pendingProposal']
        self.assertEqual(p['action'],'brake_hold_z')
        self.assertEqual(p['parameters'],dict(hold_z=-2.8))
        self.assertEqual(status['brakeDurationSeconds'],4.)
        self.assertEqual(status['maxBrakeAttemptsPerEpisode'],2)
        self.assertEqual(status['brakeAttempts'],1)
        self.ack();status=self.advance()
        self.assertIsNone(status['pendingProposal']);self.assertFalse(status['stopConfirmed'])

    def test_brake_timeout_quarantines_and_allows_only_one_finite_fallback(self):
        self.step();self.ack();self.x=.36;self.advance();first,_=self.ack()
        for _ in range(21):
            self.clock.step(.2)
            try:self.stage.heartbeat(self.binding)
            except GuardConflict:pass
            status=self.step(speed=.06)
        self.assertTrue(status['quarantined']);self.assertEqual(status['reason'],'horizontal_brake_not_confirmed')
        self.assertFalse(status['handoffReady']);self.assertEqual(status['checkpoint']['state'],'pending')
        self.assertEqual(status['brakeAttempts'],2)
        fallback=status['pendingProposal'];self.assertEqual(fallback['action'],'brake_hold_z')
        self.assertNotEqual(fallback['id'],first['id']);self.ack()
        for _ in range(22):
            self.clock.step(.2);status=self.step(speed=.06)
        self.assertEqual(status['brakeAttempts'],2);self.assertIsNone(status['pendingProposal'])
        self.assertIn('horizontal_brake_budget_exhausted',status['reasons'])
        for _ in range(4):
            self.stage.fail('additional_fault');self.clock.step(.2);status=self.step(speed=.06)
        self.assertIsNone(status['pendingProposal']);self.assertEqual(status['brakeAttempts'],2)

    def test_multiple_faults_do_not_overwrite_live_brake_or_bypass_episode_cap(self):
        self.step();self.ack();self.x=.36;first=self.advance()['pendingProposal']
        self.stage.abort(self.binding);self.stage.fail('another_fault')
        status=self.stage.status();self.assertEqual(status['pendingProposal'],first)
        self.assertEqual(status['brakeAttempts'],1)
        self.ack();self.stage.fail('second_fault')
        status=self.stage.status();self.assertIsNone(status['pendingProposal'])
        self.assertEqual(status['brakeAttempts'],1);self.assertTrue(status['quarantined'])

    def test_missing_brake_receipt_never_resends_an_ambiguous_command(self):
        self.step();self.stage.abort(self.binding);first=self.stage.status()['pendingProposal']
        for _ in range(21):
            self.clock.step(.2)
            try:self.stage.heartbeat(self.binding)
            except GuardConflict:pass
            status=self.step()
        self.assertTrue(status['quarantined']);self.assertIn('horizontal_brake_receipt_timeout',status['reasons'])
        self.assertEqual(status['pendingProposal'],first);self.assertEqual(status['brakeAttempts'],1)
        self.assertFalse(status['stopConfirmed']);self.assertFalse(status['handoffReady'])

    def test_new_actual_return_movement_starts_new_brake_episode(self):
        self.returning();first_episode=self.stage.status()['brakeEpisode']
        self.advance();self.ack();self.x=.03
        status=self.advance();self.assertEqual(status['brakeEpisode'],first_episode+1)
        self.assertEqual(status['brakeAttempts'],1)
        self.assertEqual(status['pendingProposal']['action'],'brake_hold_z')
        self.ack();status=self.settle();self.assertTrue(status['handoffReady'])

    def test_status_returns_copies_of_binding_and_pending_proposal(self):
        status=self.step();status['pendingProposal']['parameters']['direction']=999
        status['binding']['runId']='mutated';status['checkpoint']['evidenceState']='verified'
        current=self.stage.status();self.assertEqual(current['pendingProposal']['parameters']['direction'],1)
        self.assertEqual(current['binding']['runId'],self.binding['runId']);self.assertEqual(current['checkpoint']['evidenceState'],'not_collected')


if __name__=='__main__':unittest.main()
