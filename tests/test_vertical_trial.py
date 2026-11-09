"""Synthetic native-vertical timelines; no simulator, service or flight RPC."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autms_runtime.vertical_guard import GuardConflict
from autms_runtime.vertical_trial import (VerticalTrial,VerticalTrialConflict,make_validated_grant,
    make_ground_recovery_proof)


class Clock:
    def __init__(self):self.now=10.
    def __call__(self):return self.now
    def step(self,value=.2):self.now+=value


def binding():
    return dict(executorInstance='executor-a',runId='vertical-'+'1'*32,commandId='command-a',planSha256='a'*64,
        sceneGeneration=dict(pid=123,creationTicks='134376000000000001',executable='E:/scene/CityEnviron.exe'))


def limits(landing=True):
    return dict(reviewState='reviewed',riseMeters=3.,maxHorizontalDriftMeters=.2,maxSpeedMetersPerSecond=1.,
        maxTiltDegrees=10.,heartbeatTtlSeconds=3.,maxTelemetryAgeSeconds=1.,settleSeconds=.3,
        stationarySpeedMetersPerSecond=.05,maxDescentMeters=.12,targetToleranceMeters=.2,landingAllowed=landing)


class FakeAdapter:
    def __init__(self,root):self.root=Path(root);self.calls=[];self.api=False;self.landed=True
    def _call(self,name,**fields):
        # The exact command intent must be on disk before the first RPC effect.
        lines=(self.root/'vertical_trials'/binding()['runId']/'events.jsonl').read_text(encoding='utf-8').splitlines()
        assert json.loads(lines[-1])['kind']=='control_intent'
        assert json.loads(lines[-1])['action']==name
        marker=json.loads((self.root/'vertical_trial_unresolved.json').read_text(encoding='utf-8'))
        assert marker['lastIntent']['action']==name
        self.calls.append((name,fields));return dict(rpcReturned=True)
    def enable(self):self.api=True;return self._call('enable')
    def takeoff(self):return self._call('takeoff')
    def climb(self,z):return self._call('climb',z=z)
    def end_position_control(self):return self._call('end_position_control')
    def nudge_vertical(self):return self._call('nudge_vertical')
    def stop(self):return self._call('stop')
    def hover(self):return self._call('hover')
    def land(self):return self._call('land')
    def disarm(self):self.landed=True;return self._call('disarm')
    def release(self):self.api=False;return self._call('release')


class VerticalTrialTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.clock=Clock();self.bound=binding();self.stamp=1000000000
        self.trial=VerticalTrial(self.root,self.clock);self.adapter=FakeAdapter(self.root)
        self.height=0.;self.speed=0.;self.contact=0

    def sample(self,**changes):
        self.stamp+=200000000
        value=dict(sensorTimestampNs=str(self.stamp),position=dict(x=0.,y=0.,z=-self.height),
            speed=self.speed,tiltDeg=0.,landed=self.adapter.landed,apiControl=self.adapter.api,
            collisionTimestampNs=str(self.contact),hasCollided=self.contact>0,
            referencePosition=dict(x=0.,y=0.,z=-self.height),positionSampleSkewSeconds=.02)
        value.update(changes);return value

    def start(self,landing=True,production=False):
        bounded=limits(landing)
        if production:bounded.update(settleSeconds=1.,maxTelemetryAgeSeconds=.5,maxSpeedMetersPerSecond=3.,maxTiltDegrees=15.,maxDescentMeters=.05)
        grant=make_validated_grant(self.bound,dict(x=0.,y=0.,z=0.),bounded,dict(id='profile-a',artifactSha256='b'*64),'c'*64)
        return self.trial.begin(grant,self.sample())

    def send(self,height=None,speed=0.,step=.2,heartbeat=True,**changes):
        if height is not None:self.height=height;self.adapter.landed=height==0.
        self.speed=speed;self.clock.step(step)
        if heartbeat:
            try:self.trial.heartbeat(self.bound)
            except (GuardConflict,VerticalTrialConflict):pass
        return self.trial.tick(self.adapter,self.sample(**changes),self.bound)

    def ascend(self,landing=True,production=False):
        self.start(landing,production);self.assertEqual(self.send()['state'],'armed')
        self.assertEqual(self.send()['state'],'taking_off')
        self.assertEqual(self.send(height=1.,speed=.2)['state'],'ascending')

    def run_to(self,state,limit=50,**changes):
        for _ in range(limit):
            status=self.send(**changes)
            if status['state']==state:return status
            if status['state']=='quarantined':self.fail(str(status))
        self.fail('Did not reach '+state+': '+str(self.trial.status()))

    def finish_landing(self,expected='passed'):
        self.run_to('landing')
        # Real descent invalidates the old stop-confirmed receipt in VerticalGuard.
        self.send(height=1.5,speed=.5)
        self.send(height=.4,speed=.3)
        self.contact=self.stamp+100000000
        self.send(height=0.,speed=0.)
        result=self.run_to(expected,limit=40)
        self.assertFalse(result['active']);self.assertTrue(result['apiReleaseConfirmed'])
        self.assertFalse((self.root/'vertical_trial_unresolved.json').exists())
        return result

    def test_grant_rejects_http_boolean_dictionary_or_bad_envelope(self):
        for value in (True,{'admitted':True},None):
            with self.assertRaises(ValueError):self.trial.begin(value,self.sample())
        for key,value in (('riseMeters',3.2),('maxHorizontalDriftMeters',.3),('maxTiltDegrees',16)):
            bounded=limits();bounded[key]=value
            with self.assertRaises(ValueError):make_validated_grant(self.bound,dict(x=0,y=0,z=0),bounded,dict(id='a',artifactSha256='b'*64),'c'*64)

    def test_native_complete_requires_fresh_stop_ground_disarm_and_release(self):
        self.ascend();self.assertEqual(self.send(height=2.85)['state'],'stopping')
        self.assertFalse(self.trial.status()['stopConfirmed'])
        result=self.finish_landing()
        self.assertEqual(result['missionSuccess'],'unknown');self.assertTrue(result['targetReached'])
        self.assertEqual(result['maxHeightMeters'],2.85)
        names=[name for name,_ in self.adapter.calls]
        self.assertEqual(names[:3],['enable','takeoff','climb'])
        self.assertEqual(self.adapter.calls[2][1],dict(z=-3.))
        self.assertGreaterEqual(names.count('stop'),2)
        self.assertLess(names.index('land'),names.index('disarm'));self.assertLess(names.index('disarm'),names.index('release'))
        rows=[json.loads(line) for line in (self.root/'vertical_trials'/self.bound['runId']/'events.jsonl').read_text(encoding='utf-8').splitlines()]
        receipts=[row['receiptId'] for row in rows if row['kind']=='control_returned']
        self.assertEqual(len(receipts),len(set(receipts)))

    def test_stop_transport_is_not_observed_stop(self):
        self.ascend();self.send(height=2.85,speed=.3)
        for _ in range(4):
            status=self.send(speed=.15)
            self.assertEqual(status['state'],'stopping');self.assertFalse(status['stopConfirmed'])
        self.assertNotIn('land',[name for name,_ in self.adapter.calls])

    def test_native_below_target_is_corrected_with_fixed_pulse_and_budget(self):
        self.ascend();self.send(height=2.6);self.run_to('correcting')
        pulses=0
        for _ in range(12):
            self.send(height=2.6+.04*pulses)
            pulses=sum(name=='nudge_vertical' for name,_ in self.adapter.calls)
            if self.trial.status()['state']=='stopping':break
        self.assertGreater(pulses,0);self.assertLessEqual(pulses,20)
        self.assertTrue(self.trial.status()['targetReached'])
        self.assertLessEqual(self.trial.status()['maxHeightMeters'],3.)
        self.finish_landing()
        self.assertTrue(all(not args for name,args in self.adapter.calls if name=='nudge_vertical'))

    def test_correction_budget_exhaustion_lands_failed_without_false_target(self):
        self.ascend();self.send(height=2.6);self.run_to('correcting')
        self.run_to('stopping',limit=30,height=2.6)
        self.assertEqual(self.trial.status()['correctionPulses'],20)
        self.assertEqual(self.trial.status()['reason'],'correction_budget_exhausted')
        result=self.finish_landing('failed_landed');self.assertFalse(result['targetReached'])

    def test_first_pulse_rechecks_speed_after_position_controller_cancel(self):
        self.ascend();self.send(height=2.6);self.run_to('correcting')
        self.send(speed=.2)
        self.assertEqual(self.trial.status()['correctionPulses'],0)
        self.send(speed=.1);self.assertEqual(self.trial.status()['correctionPulses'],1)

    def test_landing_requires_independent_permission_and_keeps_ownership(self):
        self.ascend(landing=False);self.send(height=2.85)
        self.run_to('holding')
        for _ in range(12):self.send()
        self.assertEqual(self.trial.status()['state'],'holding');self.assertTrue(self.trial.status()['active'])
        self.assertTrue(self.trial.marker.exists())
        self.assertNotIn('land',[name for name,_ in self.adapter.calls])
        self.assertNotIn('release',[name for name,_ in self.adapter.calls])

    def test_pre_enable_expired_lease_is_noop_and_late_heartbeat_rejected(self):
        self.start();self.clock.step(3.)
        with self.assertRaises(GuardConflict):self.trial.heartbeat(self.bound)
        result=self.trial.tick(self.adapter,self.sample(),self.bound)
        self.assertEqual(result['state'],'preflight_rejected');self.assertFalse(self.adapter.calls)

    def test_airborne_heartbeat_loss_stops_then_independently_returns(self):
        self.ascend();self.clock.step(3.)
        result=self.trial.tick(self.adapter,self.sample(),self.bound)
        self.assertEqual(result['state'],'stopping')
        with self.assertRaises(GuardConflict):self.trial.heartbeat(self.bound)
        result=self.finish_landing('failed_landed')
        self.assertIn('heartbeat_expired',result['reason'])

    def test_abort_is_idempotent_and_does_not_duplicate_stop_commands(self):
        self.ascend();self.trial.abort(self.bound);self.trial.abort(self.bound)
        self.send();self.trial.abort(self.bound);self.send()
        self.assertEqual(sum(name=='stop' for name,_ in self.adapter.calls),1)
        result=self.finish_landing('failed_landed')
        self.assertEqual(self.trial.abort(self.bound)['state'],result['state'])

    def test_malformed_or_wrong_binding_quarantines_without_rpc(self):
        for bad in ({},dict(self.bound,executorInstance='other')):
            with self.subTest(binding=bad):
                with tempfile.TemporaryDirectory() as root:
                    trial=VerticalTrial(root,self.clock);grant=make_validated_grant(self.bound,dict(x=0,y=0,z=0),limits(),dict(id='a',artifactSha256='b'*64),'c'*64)
                    trial.begin(grant,self.sample());before=len(self.adapter.calls)
                    status=trial.tick(self.adapter,self.sample(),bad)
                    self.assertEqual(status['state'],'quarantined');self.assertEqual(len(self.adapter.calls),before)

    def test_crosscheck_and_skew_faults_stop_and_do_not_claim_calibration(self):
        self.ascend();result=self.send(referencePosition=dict(x=1.,y=0.,z=-1.))
        self.assertEqual(result['state'],'stopping');self.assertIn('discrepancy',result['reason'])
        self.assertIn('not_statistical_calibration',result['positionCrosscheck']['scope'])
        self.send(positionSampleSkewSeconds=.11)
        self.assertEqual(self.trial.status()['state'],'quarantined');self.assertTrue(self.trial.marker.exists())

    def test_frozen_telemetry_keeps_ownership_and_never_releases(self):
        self.ascend();stamp=self.stamp
        self.send(sensorTimestampNs=str(stamp));self.send(sensorTimestampNs=str(stamp))
        self.assertEqual(self.trial.status()['state'],'quarantined');self.assertTrue(self.trial.marker.exists())
        self.assertNotIn('release',[name for name,_ in self.adapter.calls])

    def test_hard_rise_limit_and_far_native_landed_do_not_release(self):
        self.ascend();self.send(height=3.01)
        self.assertEqual(self.trial.status()['state'],'stopping')
        self.run_to('holding',height=3.01)
        self.send(height=3.01,landed=True)
        self.assertTrue(self.trial.status()['active']);self.assertTrue(self.trial.marker.exists())
        self.assertNotIn('release',[name for name,_ in self.adapter.calls])

    def test_restart_quarantines_without_replay_then_requires_precise_ground(self):
        self.ascend();before=list(self.adapter.calls)
        restored=VerticalTrial(self.root,self.clock)
        self.assertEqual(restored.status()['state'],'quarantined')
        restored.tick(self.adapter,self.sample(),self.bound)
        self.assertEqual(self.adapter.calls,before)
        with self.assertRaises(VerticalTrialConflict):restored.heartbeat(self.bound)
        with self.assertRaises(VerticalTrialConflict):restored.reconcile_ground(self.sample())
        self.height=0.;self.speed=0.;self.adapter.landed=True;self.adapter.api=False
        with self.assertRaises(VerticalTrialConflict):
            restored.reconcile_ground(self.sample(position=dict(x=.03,y=0.,z=0.),referencePosition=dict(x=.03,y=0.,z=0.)))
        for _ in range(7):
            self.clock.step(.2);status=restored.reconcile_ground(self.sample())
            if not status['active']:break
        self.assertEqual(status['state'],'interrupted_landed');self.assertEqual(self.adapter.calls,before)
        self.assertFalse(restored.marker.exists())

    def test_sampling_fault_retains_marker_and_rejects_late_heartbeat(self):
        self.ascend();before=list(self.adapter.calls)
        status=self.trial.fault('sample_rpc_failed')
        self.assertTrue(status['active']);self.assertTrue(status['quarantined'])
        self.assertEqual(status['missionSuccess'],'unknown');self.assertTrue(self.trial.marker.exists())
        with self.assertRaises(VerticalTrialConflict):self.trial.heartbeat(self.bound)
        self.assertEqual(self.adapter.calls,before)

    def test_durable_intent_failure_never_calls_the_adapter(self):
        self.start()
        with patch.object(self.trial,'_event',side_effect=OSError('disk unavailable')):
            self.send()
        self.assertFalse(self.adapter.calls);self.assertTrue(self.trial.marker.exists())
        self.assertEqual(self.trial.status()['state'],'quarantined')

    def test_duplicate_runtime_and_mutated_http_copy_cannot_reassign_ownership(self):
        self.start();duplicate=VerticalTrial(self.root,self.clock)
        self.assertTrue(duplicate.status()['quarantined'])
        grant=make_validated_grant(self.bound,dict(x=0,y=0,z=0),limits(),dict(id='a',artifactSha256='b'*64),'c'*64)
        with self.assertRaises(VerticalTrialConflict):duplicate.begin(grant,self.sample())
        exposed=self.trial.status();exposed['grant']['binding']['planSha256']='d'*64
        self.assertEqual(self.trial.status()['grant']['binding']['planSha256'],'a'*64)
        self.assertFalse(self.adapter.calls)

    def test_old_airborne_collision_is_not_new_ground_support(self):
        self.ascend();self.send(height=2.85);self.run_to('landing')
        # A pre-land contact is never current landing support.
        self.contact=int(self.trial.current['landingCollisionBaselineNs'])
        self.send(height=0.,landed=False)
        for _ in range(8):self.send(landed=False)
        self.assertNotIn('disarm',[name for name,_ in self.adapter.calls])
        self.assertTrue(self.trial.marker.exists())

    def test_land_rpc_failure_is_not_retried_and_keeps_ownership(self):
        self.ascend();self.send(height=2.85)
        def failed_land():
            self.adapter._call('land');raise RuntimeError('land transport result unknown')
        with patch.object(self.adapter,'land',side_effect=failed_land):
            for _ in range(50):self.send()
        self.assertEqual(sum(name=='land' for name,_ in self.adapter.calls),1)
        self.assertEqual(self.trial.status()['state'],'quarantined')
        self.assertTrue(self.trial.marker.exists());self.assertFalse(self.trial.status()['apiReleaseConfirmed'])

    def test_heartbeat_loss_during_landing_cannot_report_passed(self):
        self.ascend();self.send(height=2.85);self.run_to('landing')
        self.clock.step(3.)
        self.trial.tick(self.adapter,self.sample(),self.bound)
        with self.assertRaises(GuardConflict):self.trial.heartbeat(self.bound)
        result=self.finish_landing('failed_landed')
        self.assertTrue(result['targetReached']);self.assertEqual(result['reason'],'heartbeat_expired')

    def test_heartbeat_loss_after_api_release_requires_fresh_ground_and_fails_trial(self):
        self.ascend();self.send(height=2.85);self.run_to('landing')
        self.send(height=1.5,speed=.5);self.send(height=0.)
        self.run_to('releasing')
        self.clock.step(3.)
        self.trial.tick(self.adapter,self.sample(),self.bound)
        result=self.run_to('failed_landed')
        self.assertFalse(result['active']);self.assertEqual(result['reason'],'heartbeat_expired')

    def test_ground_crosscheck_failure_resets_continuous_reconciliation(self):
        self.start();self.trial.fault('sample failed')
        self.trial.reconcile_ground(self.sample())
        self.clock.step(.6);self.trial.reconcile_ground(self.sample())
        self.clock.step(.1)
        with self.assertRaises(VerticalTrialConflict):
            self.trial.reconcile_ground(self.sample(positionSampleSkewSeconds=.11))
        self.clock.step(.5)
        self.assertTrue(self.trial.reconcile_ground(self.sample())['active'])
        self.clock.step(.6)
        self.assertTrue(self.trial.reconcile_ground(self.sample())['active'])
        self.clock.step(.5)
        self.assertEqual(self.trial.reconcile_ground(self.sample())['state'],'interrupted_landed')

    def test_api_ownership_loss_quarantines_without_additional_control(self):
        self.ascend();before=list(self.adapter.calls);self.adapter.api=False
        result=self.send()
        self.assertEqual(result['state'],'quarantined');self.assertEqual(self.adapter.calls,before)
        self.assertTrue(self.trial.marker.exists())

    def test_initial_older_sensor_stamp_cannot_start_flight(self):
        self.start();old=self.stamp-1
        result=self.send(sensorTimestampNs=str(old))
        self.assertEqual(result['state'],'preflight_rejected');self.assertFalse(self.adapter.calls)

    def test_first_idle_poll_after_reservation_io_cannot_enable_a_quarantined_guard(self):
        original=self.trial._event
        def reservation_io(kind,**fields):
            # Actual c3: 0.500s after trial_reserved, but that receipt was
            # written after guard construction, so its sample age was >0.5s.
            if kind=='trial_reserved':self.clock.step(.016)
            return original(kind,**fields)
        with patch.object(self.trial,'_event',side_effect=reservation_io):self.start(production=True)
        result=self.send(step=.5,heartbeat=False)
        self.assertEqual(result['state'],'preflight_rejected')
        self.assertEqual(result['reason'],'telemetry_receive_timeout')
        self.assertFalse(self.adapter.calls);self.assertFalse(result['active'])
        self.assertTrue(result['lastTelemetry']['landed']);self.assertFalse(result['lastTelemetry']['apiControl'])
        self.assertFalse(self.trial.marker.exists())

    def test_queued_guard_stop_request_is_rejected_even_without_a_driver_reason(self):
        self.start(production=True)
        self.trial.guard.abort(self.bound)
        self.assertIsNone(self.trial.current['reason'])
        result=self.send(step=.1,heartbeat=False)
        self.assertEqual(result['state'],'preflight_rejected')
        self.assertEqual(result['reason'],'operator_abort');self.assertFalse(self.adapter.calls)

    def abort_while_still_native_grounded(self):
        self.start(production=True);self.send(step=.1)
        self.trial.abort(self.bound)
        result=self.send(step=.1,heartbeat=False)
        self.assertEqual(result['state'],'stopping')
        self.assertEqual(self.adapter.calls[0][0],'enable')
        return result

    def test_ground_stop_rebinds_one_new_expired_request_then_confirms_fresh_ground(self):
        self.abort_while_still_native_grounded();expired_seen=False
        for _ in range(70):
            result=self.send(heartbeat=False)
            self.assertTrue(result['lastTelemetry']['landed'])
            if result['guardStatus']['heartbeatExpired']:
                expired_seen=True
                before=list(self.adapter.calls)
                with self.assertRaises((GuardConflict,VerticalTrialConflict)):self.trial.heartbeat(self.bound)
                self.assertEqual(self.adapter.calls,before)
            if result['state']=='failed_landed':break
            self.assertNotEqual(result['state'],'quarantined',str(result))
        self.assertTrue(expired_seen);self.assertEqual(result['state'],'failed_landed')
        self.assertEqual(result['reason'],'operator_abort');self.assertFalse(result['lastTelemetry']['apiControl'])
        attempts=result['groundStopAttempts']
        self.assertEqual(len(attempts),2);self.assertNotEqual(attempts[0]['requestId'],attempts[1]['requestId'])
        self.assertEqual(result['groundStopRequestId'],attempts[-1]['requestId'])
        self.assertEqual(result['guardStatus']['stopReceiptId'],attempts[-1]['receiptId'])
        self.assertTrue(result['groundStopConfirmed']);self.assertTrue(result['guardStatus']['releaseEligible'])
        self.assertFalse(self.trial.marker.exists())
        names=[name for name,_ in self.adapter.calls]
        self.assertEqual(names,['enable','stop','hover','stop','hover','stop','hover','disarm','release'])

    def test_ground_stop_request_rebind_budget_prevents_unbounded_control_retries(self):
        self.abort_while_still_native_grounded()
        for _ in range(40):
            result=self.send(heartbeat=False)
            if len(result.get('groundStopAttempts',[]))==2:break
        self.assertEqual(len(result['groundStopAttempts']),2)
        before=list(self.adapter.calls)
        # A later telemetry gap invalidates the newly bound receipt once more.
        result=self.send(step=.6,heartbeat=False)
        self.assertEqual(result['state'],'quarantined')
        self.assertEqual(result['faultReason'],'ground_stop_request_budget_exhausted')
        self.assertEqual(self.adapter.calls,before);self.assertTrue(self.trial.marker.exists())
        self.assertEqual(result['reason'],'operator_abort')
        self.assertNotIn('disarm',[name for name,_ in self.adapter.calls])

    def test_ground_stop_same_request_is_not_sent_again(self):
        self.contact_candidate();self.run_to('ground_stopping',hasCollided=False)
        before=list(self.adapter.calls);phase_at=self.trial._phase_at
        self.trial._ground_stop(self.adapter)
        self.assertEqual(self.adapter.calls,before);self.assertEqual(self.trial._phase_at,phase_at)

    def test_ground_stop_lease_expiry_during_rpc_still_requires_new_fresh_confirmation(self):
        self.abort_while_still_native_grounded()
        self.trial.guard._request_stop('fresh_ground_support_stop')
        original=self.adapter.stop
        def slow_stop():
            value=original();self.clock.step(3.1);return value
        with patch.object(self.adapter,'stop',side_effect=slow_stop):self.trial._ground_stop(self.adapter)
        result=self.trial.status()
        self.assertEqual(result['state'],'ground_stopping')
        self.assertEqual(result['groundStopAttempts'][0]['state'],'returned')
        self.assertTrue(self.trial.guard.status()['stopSent'])
        self.assertFalse(self.trial.guard.status()['stopConfirmed'])
        self.assertNotIn('disarm',[name for name,_ in self.adapter.calls])
        for _ in range(50):
            result=self.send(heartbeat=False)
            if result['state']=='failed_landed':break
            self.assertNotEqual(result['state'],'quarantined',str(result))
        self.assertEqual(result['state'],'failed_landed')
        self.assertEqual(len(result['groundStopAttempts']),1)
        self.assertTrue(result['lastTelemetry']['landed']);self.assertFalse(result['lastTelemetry']['apiControl'])
        self.assertTrue(result['groundStopConfirmed'])

    def contact_candidate(self):
        self.ascend(production=True);self.send(height=2.85);self.run_to('landing')
        self.send(height=1.5,speed=.5);self.send(height=.1,speed=.2)
        self.contact=self.stamp+100000000
        self.height=0.;self.adapter.landed=False
        result=self.send(hasCollided=True)
        self.assertEqual(result['state'],'landing')
        self.assertEqual(result['contactSupportCandidate']['state'],'candidate')
        return result

    def test_production_settle_single_contact_frame_qualifies_then_disarms_and_confirms_native_ground(self):
        self.contact_candidate()
        for _ in range(60):
            result=self.send(hasCollided=False)
            if result['state']=='passed':break
            self.assertNotEqual(result['state'],'quarantined',str(result))
        self.assertEqual(result['state'],'passed');self.assertTrue(result['apiReleaseConfirmed'])
        self.assertFalse(self.trial.marker.exists());self.assertEqual(result['missionSuccess'],'unknown')
        self.assertEqual(result['contactSupportCandidate']['state'],'qualified')
        self.assertGreater(self.stamp-self.contact,2000000000)
        self.assertEqual(result['groundSupport']['supportMethod'],'qualified_contact_with_continuous_stationary_support')
        rows=[json.loads(line) for line in (self.root/'vertical_trials'/self.bound['runId']/'events.jsonl').read_text(encoding='utf-8').splitlines()]
        landing_samples=[row['sample'] for row in rows if row['kind']=='telemetry' and row['state'] in ('landing','ground_stopping')]
        self.assertTrue(landing_samples);self.assertTrue(all(not item['landed'] for item in landing_samples))
        self.assertEqual(sum(item['hasCollided'] is True for item in landing_samples),1)
        self.assertTrue(any(item['speed']>.05 for item in landing_samples))
        self.assertEqual(sum(name=='disarm' for name,_ in self.adapter.calls),1)

    def test_contact_candidate_displacement_invalidation_keeps_lease_and_does_not_disarm(self):
        self.contact_candidate();before=list(self.adapter.calls)
        result=self.send(hasCollided=False,position=dict(x=.021,y=0.,z=0.),referencePosition=dict(x=.021,y=0.,z=0.))
        self.assertEqual(result['state'],'quarantined');self.assertEqual(result['contactSupportCandidate']['state'],'invalid')
        self.assertEqual(self.adapter.calls,before);self.assertTrue(self.trial.marker.exists())
        self.assertNotIn('disarm',[name for name,_ in self.adapter.calls])

    def test_contact_candidate_requires_continuous_low_speed_and_tilt(self):
        self.contact_candidate();result=self.send(speed=.051,hasCollided=False)
        self.assertEqual(result['state'],'quarantined');self.assertEqual(result['reason'],'contact_support_continuity_lost')
        self.assertTrue(self.trial.marker.exists());self.assertNotIn('disarm',[name for name,_ in self.adapter.calls])

    def test_contact_candidate_gap_invalidation_keeps_ownership(self):
        self.contact_candidate();result=self.send(step=.6,hasCollided=False)
        self.assertEqual(result['state'],'quarantined');self.assertTrue(self.trial.marker.exists())
        self.assertEqual(result['contactSupportCandidate']['state'],'invalid')
        self.assertNotIn('disarm',[name for name,_ in self.adapter.calls])

    def test_qualified_contact_latch_still_enforces_continuity_during_ground_stop(self):
        self.contact_candidate();self.run_to('ground_stopping',hasCollided=False)
        result=self.send(tiltDeg=5.1,hasCollided=False)
        self.assertEqual(result['state'],'quarantined');self.assertTrue(self.trial.marker.exists())
        self.assertEqual(result['contactSupportCandidate']['state'],'invalid')
        self.assertNotIn('disarm',[name for name,_ in self.adapter.calls])

    def impact_candidate(self):
        self.ascend(production=True);self.send(height=2.85);self.run_to('landing')
        self.send(height=1.5,speed=.5);self.send(height=.1,speed=.2)
        self.contact=self.stamp+100000000;self.height=0.;self.adapter.landed=False
        result=self.send(speed=.20299376547336578,hasCollided=True,
            position=dict(x=0.,y=0.,z=.0070798397064208984),referencePosition=dict(x=0.,y=0.,z=0.))
        self.assertEqual(result['state'],'landing')
        self.assertEqual(result['contactSupportCandidate']['state'],'waiting_for_settle')
        return result

    def test_real_impact_then_one_false_frame_with_new_stamp_can_qualify(self):
        self.impact_candidate()
        # Real AirSim: the next collision timestamp advances once more even
        # though hasCollided is already False and impact velocity has settled.
        self.contact+=30000000
        for _ in range(60):
            result=self.send(hasCollided=False)
            if result['state']=='passed':break
            self.assertNotEqual(result['state'],'quarantined',str(result))
        self.assertEqual(result['state'],'passed')
        self.assertEqual(result['contactSupportCandidate']['state'],'qualified')
        self.assertEqual(result['contactSupportCandidate']['contactPoint'],dict(x=0.,y=0.,z=0.))
        self.assertAlmostEqual(result['contactSupportCandidate']['impactSpeedMetersPerSecond'],.20299376547336578)
        self.assertTrue(result['groundStopConfirmed']);self.assertTrue(result['apiReleaseConfirmed'])

    def test_impact_candidate_must_settle_and_qualify_within_two_seconds(self):
        self.impact_candidate()
        for _ in range(14):
            result=self.send(speed=.2,hasCollided=False)
            if result['state']=='quarantined':break
        self.assertEqual(result['state'],'quarantined')
        self.assertEqual(result['contactSupportCandidate']['state'],'invalid')
        self.assertNotIn('disarm',[name for name,_ in self.adapter.calls])

    def landing_before_collision_event(self):
        self.ascend(production=True);self.send(height=2.85);self.run_to('landing')
        self.send(height=1.5,speed=.5);self.send(height=.1,speed=.2)
        self.height=0.;self.adapter.landed=False

    def false_flag_collision_candidate(self):
        self.landing_before_collision_event()
        # Actual 0.4.12 receipt: timestamp advanced while hasCollided=False.
        # sensor 1793210098996527872 - collision 1793210098945526784.
        actual_age_ns=51001088
        self.contact=self.stamp+200000000-actual_age_ns
        # Actual body/reference settled .009096980m below the initial origin.
        self.height=-(1.6127333641052246-1.603636384010315)
        result=self.send(hasCollided=False)
        self.assertEqual(result['state'],'landing')
        candidate=result['contactSupportCandidate'];event=candidate['collisionEvent']
        self.assertEqual(candidate['state'],'candidate');self.assertFalse(candidate['originalHasCollided'])
        self.assertTrue(event['eventAccepted']);self.assertFalse(event['hasCollided'])
        self.assertAlmostEqual(event['ageSeconds'],actual_age_ns/1e9)
        self.assertGreater(int(event['timestampNs']),int(event['previousAcceptedTimestampNs']))
        self.assertIn('timestamp_advanced',candidate['basis'])
        return result

    def test_actual_false_hit_flag_with_fresh_timestamp_advancement_completes_native_ground_chain(self):
        self.false_flag_collision_candidate()
        for _ in range(60):
            result=self.send(hasCollided=False)
            if result['state']=='passed':break
            self.assertNotEqual(result['state'],'quarantined',str(result))
        self.assertEqual(result['state'],'passed');self.assertTrue(result['groundStopConfirmed'])
        self.assertTrue(result['lastTelemetry']['landed']);self.assertFalse(result['lastTelemetry']['apiControl'])
        self.assertTrue(result['apiReleaseConfirmed']);self.assertFalse(self.trial.marker.exists())
        self.assertEqual(result['contactSupportCandidate']['state'],'qualified')
        self.assertFalse(result['contactSupportCandidate']['collisionEvent']['hasCollided'])

    def test_newly_observed_contact_from_before_landing_cannot_be_reused_at_the_origin(self):
        self.landing_before_collision_event()
        # Even a newly observed timestamp with a fresh age must be later than
        # the descent intent; moving into its old location is not new contact.
        self.contact=int(self.trial.current['landingStartedSensorTimestampNs'])-1
        result=self.send(hasCollided=False)
        self.assertTrue(result['collisionObservation']['eventAccepted'])
        self.assertNotIn('contactSupportCandidate',result)
        self.assertEqual(result['state'],'landing')
        self.assertNotIn('disarm',[name for name,_ in self.adapter.calls])

    def test_same_collision_timestamp_does_not_create_another_contact_when_hit_flag_is_true(self):
        self.contact=1000000000
        self.landing_before_collision_event()
        result=self.send(hasCollided=True)
        self.assertFalse(result['collisionObservation']['eventAccepted'])
        self.assertEqual(result['collisionObservation']['state'],'unchanged')
        self.assertNotIn('contactSupportCandidate',result)
        self.assertNotIn('disarm',[name for name,_ in self.adapter.calls])

    def test_future_collision_timestamp_stays_pending_until_a_new_valid_sensor_pair(self):
        self.landing_before_collision_event();self.contact=self.stamp+300000000
        previous=self.trial.current['lastAcceptedCollisionTimestampNs']
        result=self.send(hasCollided=False)
        self.assertEqual(result['collisionObservation']['state'],'future_pending')
        self.assertFalse(result['collisionObservation']['eventAccepted'])
        self.assertEqual(result['lastAcceptedCollisionTimestampNs'],previous)
        self.assertNotIn('contactSupportCandidate',result)
        result=self.send(hasCollided=False)
        self.assertTrue(result['collisionObservation']['eventAccepted'])
        self.assertEqual(result['collisionObservation']['previousObservedTimestampNs'],str(self.contact))
        self.assertEqual(result['collisionObservation']['previousAcceptedTimestampNs'],previous)
        self.assertEqual(result['contactSupportCandidate']['state'],'candidate')
        self.assertGreaterEqual(result['collisionObservation']['ageSeconds'],0.)

    def test_inflight_fresh_timestamp_advancement_stops_even_when_transient_flag_was_reset(self):
        self.ascend(production=True);before=len(self.adapter.calls)
        self.contact=self.stamp+100000000
        result=self.send(height=1.1,speed=.2,hasCollided=False)
        self.assertEqual(result['state'],'stopping');self.assertEqual(result['reason'],'new_collision')
        self.assertTrue(result['collisionObservation']['eventAccepted'])
        self.assertFalse(result['collisionObservation']['hasCollided'])
        self.assertEqual([name for name,_ in self.adapter.calls[before:]],['stop','hover'])

    def test_preflight_old_collision_timestamp_and_true_flag_do_not_block_normal_takeoff(self):
        self.contact=1000000000
        self.ascend(production=True)
        result=self.send(height=1.5,speed=.3,hasCollided=True)
        self.assertEqual(result['state'],'ascending');self.assertIsNone(result['reason'])
        self.assertFalse(result['collisionObservation']['eventAccepted'])
        self.assertEqual([name for name,_ in self.adapter.calls],['enable','takeoff','climb'])

    def test_frozen_sensor_cannot_pair_a_new_collision_timestamp_for_contact(self):
        self.landing_before_collision_event();before=list(self.adapter.calls)
        stamp=self.trial.current['lastTelemetry']['sensorTimestampNs']
        self.contact=int(stamp)-1
        result=self.send(sensorTimestampNs=stamp,hasCollided=False)
        self.assertEqual(result['state'],'quarantined');self.assertNotIn('contactSupportCandidate',result)
        self.assertEqual(self.adapter.calls,before);self.assertTrue(self.trial.marker.exists())

    def test_bad_contact_reference_cannot_be_repaired_by_reusing_the_same_event_later(self):
        self.landing_before_collision_event();self.contact=self.stamp+100000000
        result=self.send(hasCollided=False,referencePosition=dict(x=.03,y=0.,z=0.))
        self.assertTrue(result['collisionObservation']['eventAccepted'])
        self.assertNotIn('contactSupportCandidate',result)
        result=self.send(hasCollided=False)
        self.assertFalse(result['collisionObservation']['eventAccepted'])
        self.assertNotIn('contactSupportCandidate',result)
        self.assertNotIn('disarm',[name for name,_ in self.adapter.calls])

    def test_contact_support_checks_reference_continuity_as_well_as_estimated_position(self):
        result=self.false_flag_collision_candidate();point=result['contactSupportCandidate']['contactPoint']
        before=list(self.adapter.calls)
        result=self.send(hasCollided=False,referencePosition=dict(point,x=point['x']+.021))
        self.assertEqual(result['state'],'quarantined')
        self.assertEqual(result['contactSupportCandidate']['state'],'invalid')
        self.assertEqual(self.adapter.calls,before);self.assertNotIn('disarm',[name for name,_ in self.adapter.calls])

    def test_invalid_or_future_initial_collision_timestamp_cannot_create_a_trial_owner(self):
        bound=self.bound;grant=make_validated_grant(bound,dict(x=0.,y=0.,z=0.),limits(),dict(id='profile-a',artifactSha256='b'*64),'c'*64)
        for bad in ('18446744073709551616','not-a-stamp',None,'9999999999999999999'):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):self.trial.begin(grant,self.sample(collisionTimestampNs=bad))
                self.assertFalse(self.trial.marker.exists());self.assertEqual(self.adapter.calls,[])

    def recovery_proof(self,changes=None,archive=None):
        path=(self.root/'vertical_trials'/self.bound['runId']/'events.jsonl').resolve()
        reference=archive or dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        rebound=dict(self.bound,executorInstance='executor-recovered')
        rebound.update(changes or {})
        return make_ground_recovery_proof(rebound,dict(x=0.,y=0.,z=0.),reference,str(self.stamp-100000000))

    def unresolved_ground(self,landing=True):
        self.ascend(landing=landing,production=True)
        self.trial.fault('landing_not_confirmed')
        self.height=0.;self.speed=0.;self.adapter.landed=False
        return self.trial.status()

    def begin_recovery(self):
        self.unresolved_ground();proof=self.recovery_proof()
        rebound=dict(self.bound,executorInstance='executor-recovered')
        result=self.trial.begin_ground_recovery(proof,self.sample(simulatorPaused=False))
        self.bound=rebound
        return result

    def recovery_tick(self,**changes):
        self.clock.step(.2)
        sample=self.sample(simulatorPaused=False,**changes)
        return self.trial.tick(self.adapter,sample,self.bound,received_at=self.clock())

    def test_ground_recovery_has_a_new_typed_contract_and_no_flight_lease(self):
        self.unresolved_ground();before=list(self.adapter.calls)
        for bad in (True,{},None):
            with self.assertRaises(ValueError):self.trial.begin_ground_recovery(bad,self.sample(simulatorPaused=False))
        proof=self.recovery_proof(changes=dict(planSha256='e'*64))
        with self.assertRaises(VerticalTrialConflict):self.trial.begin_ground_recovery(proof,self.sample(simulatorPaused=False))
        self.assertEqual(self.adapter.calls,before);self.assertTrue(self.trial.marker.exists())

    def test_ground_recovery_native_ground_basis_is_explicit_and_old_four_arguments_remain_valid(self):
        self.unresolved_ground();proof=self.recovery_proof()
        self.assertEqual(proof._data['supportBasis'],'archived_fresh_landing_contact')
        reference=proof._data['archiveReference'];bound=proof._data['binding'];stamp=proof._data['contactTimestampNs']
        native=make_ground_recovery_proof(bound,dict(x=0.,y=0.,z=0.),reference,stamp,
            support_basis='continuous_native_ground_without_takeoff')
        native._data['nativeGroundObservation']=dict(sensorTimestampNs=stamp,
            timestampMeaning='native_ground_observation_not_collision',collisionEvidenceUsed=False)
        result=self.trial.begin_ground_recovery(native,self.sample(simulatorPaused=False))
        self.assertEqual(result['groundRecovery']['supportBasis'],'continuous_native_ground_without_takeoff')
        self.assertEqual(result['groundRecovery']['nativeGroundObservation'],native._data['nativeGroundObservation'])
        with self.assertRaises(ValueError):
            make_ground_recovery_proof(bound,dict(x=0.,y=0.,z=0.),reference,stamp,support_basis='client_approved')

    def test_ground_recovery_legacy_typed_proof_without_basis_uses_contact_evidence_default(self):
        self.unresolved_ground();proof=self.recovery_proof();proof._data.pop('supportBasis')
        result=self.trial.begin_ground_recovery(proof,self.sample(simulatorPaused=False))
        self.assertEqual(result['groundRecovery']['supportBasis'],'archived_fresh_landing_contact')

    def test_ground_recovery_generic_contact_basis_preserves_false_flag_native_event_details(self):
        self.unresolved_ground();proof=self.recovery_proof()
        proof._data['supportBasisDetail']='native_collision_timestamp_advanced'
        proof._data['nativeCollisionObservation']=dict(originalHasCollided=False,
            previousTimestampNs='1',timestampNs='2',ageSeconds=.051001088)
        result=self.trial.begin_ground_recovery(proof,self.sample(simulatorPaused=False))
        self.assertEqual(result['groundRecovery']['supportBasis'],'archived_fresh_landing_contact')
        self.assertEqual(result['groundRecovery']['supportBasisDetail'],'native_collision_timestamp_advanced')
        self.assertEqual(result['groundRecovery']['nativeCollisionObservation'],proof._data['nativeCollisionObservation'])

    def test_ground_recovery_checks_archive_exact_path_and_freezes_its_bytes(self):
        self.unresolved_ground();before=list(self.adapter.calls)
        elsewhere=self.root/'other.jsonl';elsewhere.write_text('anything',encoding='utf-8')
        proof=self.recovery_proof(archive=dict(path=str(elsewhere.resolve()),sha256=hashlib.sha256(elsewhere.read_bytes()).hexdigest()))
        with self.assertRaises(VerticalTrialConflict):self.trial.begin_ground_recovery(proof,self.sample(simulatorPaused=False))
        proof=self.recovery_proof()
        path=self.root/'vertical_trials'/self.bound['runId']/'events.jsonl'
        with path.open('a',encoding='utf-8') as stream:stream.write('\n')
        with self.assertRaises(VerticalTrialConflict):self.trial.begin_ground_recovery(proof,self.sample(simulatorPaused=False))
        self.assertEqual(self.adapter.calls,before);self.assertEqual(self.trial.status()['state'],'quarantined')

    def test_ground_recovery_requires_permission_freshness_and_live_support_before_any_action(self):
        self.unresolved_ground();proof=self.recovery_proof();before=list(self.adapter.calls)
        for changes in (dict(apiControl=False),dict(simulatorPaused=True),dict(sensorTimestampNs=str(self.trial._last_stamp)),
            dict(speed=.051),dict(tiltDeg=5.01),dict(referencePosition=dict(x=.021,y=0.,z=0.))):
            value=self.sample(simulatorPaused=False);value.update(changes)
            with self.subTest(changes=changes),self.assertRaises(VerticalTrialConflict):self.trial.begin_ground_recovery(proof,value)
        self.assertEqual(self.adapter.calls,before)
        self.trial.current['grant']['limits']['landingAllowed']=False
        with self.assertRaises(VerticalTrialConflict):self.trial.begin_ground_recovery(proof,self.sample(simulatorPaused=False))

    def test_ground_recovery_stop_disarm_native_ground_release_never_reports_passed(self):
        result=self.begin_recovery();before=len(self.adapter.calls)
        original_grant=copy.deepcopy(result['grant'])
        self.assertFalse(result['quarantined']);self.assertFalse(result['groundRecovery']['oldFlightLeaseRevived'])
        self.assertEqual(len(self.adapter.calls),before)
        with self.assertRaises(VerticalTrialConflict):self.trial.heartbeat(self.bound)
        for _ in range(40):
            result=self.recovery_tick()
            if result['state']=='interrupted_landed':break
            self.assertNotEqual(result['state'],'quarantined',str(result))
        self.assertEqual(result['state'],'interrupted_landed');self.assertFalse(result['active'])
        self.assertEqual(result['reason'],'landing_not_confirmed');self.assertEqual(result['grant'],original_grant)
        self.assertEqual([name for name,_ in self.adapter.calls[before:]],['stop','hover','disarm','release'])
        self.assertTrue(result['groundRecovery']['stopConfirmed']);self.assertTrue(result['groundRecovery']['apiReleaseConfirmed'])
        self.assertTrue(result['lastTelemetry']['landed']);self.assertFalse(result['lastTelemetry']['apiControl'])
        self.assertFalse(self.trial.marker.exists());self.assertEqual(result['missionSuccess'],'unknown')
        self.assertGreater(self.clock()-self.trial._phase_at,1.)

    def test_ground_recovery_waits_one_full_fresh_second_before_control(self):
        self.begin_recovery();before=list(self.adapter.calls)
        for _ in range(4):self.recovery_tick()
        self.assertEqual(self.adapter.calls,before)
        for _ in range(4):
            result=self.recovery_tick()
            if result['state']=='ground_recovery_stopping':break
        self.assertEqual(result['state'],'ground_recovery_stopping')
        self.assertEqual([name for name,_ in self.adapter.calls[len(before):]],['stop','hover'])

    def test_ground_recovery_continuity_loss_does_not_send_any_new_control(self):
        self.begin_recovery();before=list(self.adapter.calls)
        result=self.recovery_tick(speed=.051)
        self.assertEqual(result['state'],'quarantined');self.assertEqual(self.adapter.calls,before)
        self.assertTrue(self.trial.marker.exists())

    def test_ground_recovery_wrong_executor_binding_keeps_ownership_without_rpc(self):
        self.begin_recovery();before=list(self.adapter.calls);self.clock.step(.2)
        result=self.trial.tick(self.adapter,self.sample(simulatorPaused=False),dict(self.bound,executorInstance='third-owner'))
        self.assertEqual(result['state'],'quarantined');self.assertEqual(self.adapter.calls,before)
        self.assertTrue(self.trial.marker.exists())

    def test_ground_recovery_frozen_sensor_cannot_qualify_support(self):
        self.begin_recovery();before=list(self.adapter.calls)
        stamp=self.trial.current['groundRecovery']['lastSensorTimestampNs']
        result=self.recovery_tick(sensorTimestampNs=stamp)
        self.assertEqual(result['state'],'quarantined');self.assertEqual(self.adapter.calls,before)

    def test_ground_recovery_observation_gap_cannot_be_counted_as_stationary_time(self):
        self.begin_recovery();before=list(self.adapter.calls);self.clock.step(.51)
        result=self.trial.tick(self.adapter,self.sample(simulatorPaused=False),self.bound)
        self.assertEqual(result['state'],'quarantined');self.assertEqual(self.adapter.calls,before)

    def test_ground_recovery_does_not_release_without_new_native_landed_state(self):
        self.begin_recovery();before=len(self.adapter.calls)
        self.adapter.disarm=lambda:self.adapter._call('disarm')
        for _ in range(45):
            result=self.recovery_tick()
            if result['state']=='quarantined':break
        self.assertEqual(result['state'],'quarantined')
        self.assertEqual([name for name,_ in self.adapter.calls[before:]],['stop','hover','disarm'])
        self.assertTrue(self.trial.marker.exists());self.assertFalse(result['apiReleaseConfirmed'])

    def test_ground_recovery_stale_driver_copy_cannot_replace_an_existing_recovery_owner(self):
        self.unresolved_ground();other=VerticalTrial(self.root,self.clock)
        self.trial.begin_ground_recovery(self.recovery_proof(),self.sample(simulatorPaused=False))
        before=list(self.adapter.calls)
        with self.assertRaises(VerticalTrialConflict):
            other.begin_ground_recovery(self.recovery_proof(),self.sample(simulatorPaused=False))
        self.assertEqual(self.adapter.calls,before)

    def test_ground_recovery_restart_does_not_replay_any_command_or_restore_old_lease(self):
        self.begin_recovery();before=list(self.adapter.calls)
        restored=VerticalTrial(self.root,self.clock)
        self.assertTrue(restored.status()['quarantined'])
        restored.tick(self.adapter,self.sample(simulatorPaused=False),self.bound)
        self.assertEqual(self.adapter.calls,before)
        with self.assertRaises(VerticalTrialConflict):restored.begin_ground_recovery(self.recovery_proof(),self.sample(simulatorPaused=False))

    def test_ground_recovery_rpc_failure_is_not_retried_or_released(self):
        self.begin_recovery();before=len(self.adapter.calls)
        def failed_stop():
            self.adapter._call('stop');raise RuntimeError('stop result unavailable')
        with patch.object(self.adapter,'stop',side_effect=failed_stop):
            for _ in range(12):self.recovery_tick()
        self.assertEqual([name for name,_ in self.adapter.calls[before:]],['stop'])
        self.assertEqual(self.trial.status()['state'],'quarantined');self.assertTrue(self.trial.marker.exists())

    def test_ground_recovery_primitive_guard_forbids_any_flight_method(self):
        self.begin_recovery();before=list(self.adapter.calls)
        for action in ('enable','takeoff','climb','land','nudge_vertical'):
            with self.subTest(action=action),self.assertRaises(VerticalTrialConflict):self.trial._command(self.adapter,action)
        self.assertEqual(self.adapter.calls,before)


if __name__=='__main__':unittest.main()
