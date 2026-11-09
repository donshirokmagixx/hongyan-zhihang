"""Synthetic monitor timelines; no AirSim, service or control RPC."""
import copy
import unittest

from autms_runtime.vertical_guard import GuardConflict,VerticalGuard


class Clock:
    def __init__(self):self.now=10.
    def __call__(self):return self.now
    def step(self,value=.1):self.now+=value;return self.now


def binding():
    return dict(executorInstance='executor-a',runId='run-a',commandId='command-a',planSha256='a'*64,
        sceneGeneration=dict(pid=123,creationTicks='134376000000000001',executable='E:/scene/CityEnviron.exe'))


def limits():
    return dict(reviewState='reviewed',riseMeters=3.,maxHorizontalDriftMeters=.3,maxSpeedMetersPerSecond=1.,
        maxTiltDegrees=10.,heartbeatTtlSeconds=3.,maxTelemetryAgeSeconds=1.,settleSeconds=.3,
        stationarySpeedMetersPerSecond=.05,maxDescentMeters=.12,targetToleranceMeters=.1,landingAllowed=False)


def sample(stamp,**changes):
    result=dict(sensorTimestampNs=str(stamp),position=dict(x=0.,y=0.,z=-1.),speed=0.,
        tiltDeg=0.,landed=False,apiControl=True)
    result.update(changes)
    return result


class VerticalGuardTests(unittest.TestCase):
    def setUp(self):
        self.clock=Clock();self.binding=binding()
        self.guard=VerticalGuard(self.binding,dict(x=0.,y=0.,z=0.),limits(),clock=self.clock)
        self.counter=0

    def observe(self,**changes):
        self.counter+=1
        return self.guard.observe(sample(self.counter,**changes),self.binding,self.clock.now)

    def stop_sent(self):
        request=self.guard.abort(self.binding)['stopRequestId']
        return self.guard.note_stop_sent(self.binding,'receipt-a',request)

    def settle(self,**changes):
        self.observe(**changes);self.clock.step(.4)
        return self.observe(**changes)

    def test_explicit_reviewed_bounded_limits_and_identity_required(self):
        for field,value in [('reviewState','pending'),('riseMeters',3.1),('riseMeters',float('nan')),
            ('maxHorizontalDriftMeters',True),('heartbeatTtlSeconds',0),('landingAllowed',1)]:
            bad=limits();bad[field]=value
            with self.subTest(field=field,value=value),self.assertRaises(ValueError):
                VerticalGuard(self.binding,dict(x=0,y=0,z=0),bad,clock=self.clock)
        bad=copy.deepcopy(self.binding);bad['sceneGeneration']['creationTicks']='0'
        with self.assertRaises(ValueError):VerticalGuard(bad,dict(x=0,y=0,z=0),limits(),clock=self.clock)

    def test_monitored_airborne_motion_is_not_a_permit_or_success(self):
        status=self.observe(speed=.5)
        self.assertEqual(status['decision'],'monitor')
        self.assertTrue(status['retainOwnership'])
        self.assertFalse(status['executionEligible'])
        self.assertFalse(status['controlApplied'])
        self.assertEqual(status['missionSuccess'],'unknown')

    def test_deadline_expiry_and_late_heartbeat_cannot_revive(self):
        self.observe();self.clock.step(3.)
        status=self.guard.status()
        self.assertTrue(status['heartbeatExpired'])
        self.assertIn('heartbeat_expired',status['reasons'])
        self.assertEqual(status['suggestedActions'],['stop','hold'])
        with self.assertRaises(GuardConflict):self.guard.heartbeat(self.binding)
        self.assertTrue(self.guard.status()['retainOwnership'])

    def test_fresh_heartbeat_extends_deadline_but_never_resumes_aborted_motion(self):
        request=self.guard.abort(self.binding)['stopRequestId']
        self.clock.step(.5);self.observe()
        status=self.guard.heartbeat(self.binding)
        self.assertEqual(status['stopRequestId'],request)
        self.assertEqual(status['state'],'stop_requested')
        self.assertIn('operator_abort',status['reasons'])

    def test_repeated_abort_and_same_receipt_are_idempotent(self):
        first=self.stop_sent()
        second=self.guard.abort(self.binding)
        third=self.guard.note_stop_sent(self.binding,'receipt-a',first['stopRequestId'])
        self.assertEqual(first['stopRequestId'],second['stopRequestId'])
        self.assertEqual(third['reasons'].count('operator_abort'),1)
        with self.assertRaises(GuardConflict):
            self.guard.note_stop_sent(self.binding,'another-receipt',first['stopRequestId'])

    def test_transport_receipt_does_not_confirm_motion_stopped(self):
        status=self.stop_sent()
        self.assertTrue(status['stopSent'])
        self.assertFalse(status['stopConfirmed'])
        self.assertFalse(status['releaseEligible'])
        self.assertEqual(status['decision'],'await_stop_confirmation')
        self.clock.step(.5)
        status=self.observe(speed=.8)
        self.assertFalse(status['stopConfirmed'])

    def test_stationary_without_stop_receipt_is_not_stop_confirmation(self):
        self.guard.abort(self.binding)
        status=self.settle()
        self.assertFalse(status['stopConfirmed'])
        self.assertFalse(status['releaseEligible'])

    def test_airborne_stationary_stop_keeps_ownership_and_never_lands(self):
        self.stop_sent();status=self.settle()
        self.assertTrue(status['stopConfirmed'])
        self.assertTrue(status['retainOwnership'])
        self.assertFalse(status['releaseEligible'])
        self.assertFalse(status['landingProposed'])
        self.assertNotIn('land',status['suggestedActions'])

    def test_release_requires_ground_stationary_released_in_same_fresh_samples(self):
        self.stop_sent()
        status=self.settle(landed=True,apiControl=True)
        self.assertTrue(status['stopConfirmed']);self.assertFalse(status['releaseEligible'])
        self.clock.step(.1)
        status=self.observe(landed=True,apiControl=False)
        self.assertTrue(status['releaseEligible'])
        self.assertFalse(status['retainOwnership'])
        self.assertEqual(status['decision'],'ground_confirmed_release_eligible')

    def test_velocity_increase_invalidates_previous_stop_confirmation(self):
        self.stop_sent();self.settle(landed=True,apiControl=False)
        self.clock.step(.1)
        status=self.observe(speed=.1,landed=True,apiControl=False)
        self.assertFalse(status['stopConfirmed']);self.assertFalse(status['releaseEligible'])

    def test_ground_and_release_flags_from_different_samples_are_not_combined(self):
        self.stop_sent();self.settle(landed=True,apiControl=True)
        self.clock.step(.1)
        status=self.observe(landed=False,apiControl=False)
        self.assertTrue(status['stopConfirmed'])
        self.assertFalse(status['releaseEligible'])
        self.assertTrue(status['retainOwnership'])

    def test_corrupt_telemetry_cannot_release_previously_confirmed_ground(self):
        self.stop_sent();self.settle(landed=True,apiControl=False)
        self.clock.step(.1)
        status=self.observe(speed=float('nan'),landed=True,apiControl=False)
        self.assertEqual(status['state'],'quarantined')
        self.assertFalse(status['stopConfirmed'])
        self.assertFalse(status['releaseEligible'])

    def test_cached_sample_age_or_future_receive_time_is_rejected(self):
        self.clock.step(.5)
        for received in (self.clock.now-2.,self.clock.now+1.):
            with self.subTest(received=received):
                status=self.guard.observe(sample(1),self.binding,received)
                self.assertEqual(status['state'],'quarantined')
                self.assertFalse(status['releaseEligible'])

    def test_first_trusted_recent_cache_can_precede_guard_construction(self):
        status=self.guard.observe(sample(1),self.binding,self.clock.now-.2)
        self.assertEqual(status['state'],'monitoring')
        self.assertEqual(status['decision'],'monitor')

    def test_new_fault_invalidates_old_stop_receipt_and_requests_fresh_stop(self):
        old=self.stop_sent()['stopRequestId']
        self.clock.step(.1)
        status=self.observe(speed=1.1)
        self.assertFalse(status['stopSent'])
        self.assertNotEqual(status['stopRequestId'],old)
        self.assertEqual(status['suggestedActions'],['stop','hold'])
        with self.assertRaises(GuardConflict):
            self.guard.note_stop_sent(self.binding,'old-receipt',old)

    def test_motion_resuming_after_confirmation_does_not_reuse_old_receipt(self):
        old=self.stop_sent()['stopRequestId'];self.settle()
        self.clock.step(.1)
        status=self.observe(speed=.1)
        self.assertFalse(status['stopConfirmed'])
        self.assertFalse(status['stopSent'])
        self.assertNotEqual(status['stopRequestId'],old)
        self.assertIn('motion_resumed_after_stop_confirmation',status['reasons'])

    def test_frozen_and_reversed_sensor_clock_quarantine(self):
        self.observe()
        for stamp in (1,0):
            status=self.guard.observe(sample(stamp),self.binding,self.clock.now)
            self.assertEqual(status['state'],'quarantined')
            self.assertIn('telemetry_invalid_stale_or_reversed',status['reasons'])
            self.assertFalse(status['stopConfirmed'])

    def test_lost_telemetry_invalidates_a_previous_release_eligible_result(self):
        self.stop_sent();self.settle(landed=True,apiControl=False)
        self.clock.step(1.1)
        status=self.guard.status()
        self.assertFalse(status['releaseEligible'])
        self.assertTrue(status['retainOwnership'])
        self.assertEqual(status['state'],'quarantined')

    def test_changed_plan_executor_or_scene_generation_cannot_reuse_monitor(self):
        for key in ('planSha256','executorInstance','sceneGeneration'):
            other=copy.deepcopy(self.binding)
            if key=='planSha256':other[key]='b'*64
            elif key=='sceneGeneration':other[key]['creationTicks']='134376000000000002'
            else:other[key]='executor-b'
            with self.subTest(key=key):
                status=self.guard.observe(sample(1),other,self.clock.now)
                self.assertEqual(status['state'],'quarantined')
                self.assertIn('execution_binding_changed',status['reasons'])
                self.assertFalse(status['releaseEligible'])
                with self.assertRaises(GuardConflict):self.guard.heartbeat(other)

    def test_rise_drift_tilt_speed_and_descent_limits_request_stop(self):
        cases=[(dict(position=dict(x=0,y=0,z=-3.01)),'vertical_rise_limit_exceeded'),
            (dict(position=dict(x=.31,y=0,z=-1)),'horizontal_drift_limit_exceeded'),
            (dict(tiltDeg=11),'tilt_limit_exceeded'),(dict(speed=1.1),'speed_limit_exceeded'),
            (dict(position=dict(x=0,y=0,z=.13)),'descent_below_origin_limit')]
        for values,reason in cases:
            guard=VerticalGuard(self.binding,dict(x=0,y=0,z=0),limits(),clock=self.clock)
            with self.subTest(reason=reason):
                status=guard.observe(sample(1,**values),self.binding,self.clock.now)
                self.assertIn(reason,status['reasons'])
                self.assertEqual(status['suggestedActions'],['stop','hold'])
                self.assertFalse(status['releaseEligible'])

    def test_reaching_vertical_target_requests_hold_without_task_success(self):
        status=self.observe(position=dict(x=0,y=0,z=-2.95))
        self.assertIn('vertical_target_reached',status['reasons'])
        self.assertEqual(status['suggestedActions'],['stop','hold'])
        self.assertEqual(status['missionSuccess'],'unknown')

    def test_restart_is_quarantined_with_fresh_stop_request_and_no_motion_replay(self):
        old=self.stop_sent()['stopRequestId']
        new=VerticalGuard(self.binding,dict(x=0,y=0,z=0),limits(),clock=self.clock,restored=True)
        status=new.status()
        self.assertEqual(status['state'],'quarantined')
        self.assertNotEqual(status['stopRequestId'],old)
        self.assertFalse(status['motionReplayAllowed'])
        self.assertFalse(status['releaseEligible'])
        with self.assertRaises(GuardConflict):new.note_stop_sent(self.binding,'old-receipt',old)
        with self.assertRaises(GuardConflict):new.heartbeat(self.binding)

    def test_monotonic_clock_reversal_cannot_refresh_any_confirmation(self):
        self.observe();self.clock.now-=1
        status=self.guard.status()
        self.assertEqual(status['state'],'quarantined')
        self.assertIn('monotonic_clock_reversed',status['reasons'])
        self.assertFalse(status['releaseEligible'])

    def test_handoff_keeps_exact_existing_heartbeat_deadline(self):
        self.observe();deadline=self.guard.export_lease_deadline()
        self.clock.step(.2)
        inherited=VerticalGuard(self.binding,dict(x=0,y=0,z=0),limits(),clock=self.clock,
            initial_heartbeat_deadline=deadline)
        self.assertEqual(inherited.export_lease_deadline(),deadline)
        self.assertLess(deadline,self.clock.now+limits()['heartbeatTtlSeconds'])

    def test_past_inherited_deadline_is_expired_without_a_new_lease(self):
        inherited=VerticalGuard(self.binding,dict(x=0,y=0,z=0),limits(),clock=self.clock,
            initial_heartbeat_deadline=self.clock.now-.1)
        self.assertTrue(inherited.status()['heartbeatExpired'])
        self.assertEqual(inherited.export_lease_deadline(require_live=False),self.clock.now-.1)
        with self.assertRaises(GuardConflict):inherited.heartbeat(self.binding)
        with self.assertRaises(GuardConflict):inherited.export_lease_deadline()

    def test_handoff_rejects_deadline_beyond_one_existing_ttl(self):
        for deadline in (self.clock.now+limits()['heartbeatTtlSeconds']+.001,True,float('nan'),-1.):
            with self.subTest(deadline=deadline),self.assertRaises(ValueError):
                VerticalGuard(self.binding,dict(x=0,y=0,z=0),limits(),clock=self.clock,
                    initial_heartbeat_deadline=deadline)

    def test_export_expired_or_quarantined_requires_explicit_failure_handoff(self):
        self.clock.step(3.)
        with self.assertRaises(GuardConflict):self.guard.export_lease_deadline()
        self.assertEqual(self.guard.export_lease_deadline(require_live=False),13.)
        with self.assertRaises(ValueError):self.guard.export_lease_deadline(require_live=1)


if __name__=='__main__':unittest.main()
