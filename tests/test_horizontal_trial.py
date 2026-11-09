"""Sole-controller integration: actual intents, original home and lease handoff."""
import copy
import hashlib
import json
import unittest
from unittest.mock import Mock

from autms_runtime.base_admission import _canonical
from autms_runtime.flight_adapter import AirSimAdapter
from autms_runtime.vertical_trial import make_horizontal_authorization,make_validated_grant,VerticalTrial
from test_horizontal_stage import plan
import test_vertical_trial as fixtures


class HorizontalTrialTests(unittest.TestCase):
    def setUp(self):
        h=fixtures.VerticalTrialTests();h.setUp();self.addCleanup(h.doCleanups);self.h=h;self.x=0.
        self.profile=plan();self.profile.pop('independentReturnAllowed');self.profile.pop('sourceValidUntilMonotonic')
        self.profile.update(id='horizontal-'+'2'*32,sourceBaseAdmission=dict(id='profile-a',artifactSha256='b'*64),
            settingsSha256='c'*64,sceneProcessIdentity=h.bound['sceneGeneration'],originalRegionModified=False)
        self.ref=dict(id=self.profile['id'],artifactSha256=hashlib.sha256(_canonical(self.profile)).hexdigest())
        self.authorization=make_horizontal_authorization(self.profile,self.ref,70.)
        sample=h.sample
        def located(**changes):
            value=sample(**changes)
            value['position']=dict(value['position'],x=self.x)
            value['referencePosition']=dict(value['referencePosition'],x=self.x)
            return value
        h.sample=located
        def start(*args,**kwargs):
            bounded=fixtures.limits();bounded.update(settleSeconds=1.,maxTelemetryAgeSeconds=.5,
                maxSpeedMetersPerSecond=3.,maxTiltDegrees=15.,maxDescentMeters=.05)
            grant=make_validated_grant(h.bound,dict(x=0.,y=0.,z=0.),bounded,
                dict(id='profile-a',artifactSha256='b'*64),'c'*64)
            return h.trial.begin(grant,h.sample(),horizontal_authorization=self.authorization)
        h.start=start
        h.adapter.nudge_horizontal=lambda **params:h.adapter._call('nudge_horizontal',**params)
        h.adapter.brake_hold_z=lambda **params:h.adapter._call('brake_hold_z',**params)

    def enter(self):
        h=self.h;h.ascend();h.send(height=2.805)
        h.run_to('horizontal');self.assertIsNotNone(h.trial.horizontal)

    def advance_to(self,phase,limit=30,heartbeat=True):
        h=self.h
        for _ in range(limit):
            value=h.send(heartbeat=heartbeat)
            if value['state']!='horizontal':return value
            if value['horizontalStatus']['phase']==phase:return value
        self.fail(str(value))

    def return_home(self):
        self.x=.36;value=self.advance_to('checkpoint')
        self.assertEqual(value['horizontalStatus']['checkpoint']['state'],'visited')
        self.assertEqual(value['horizontalStatus']['checkpoint']['evidenceState'],'not_collected')
        self.advance_to('returning');self.h.send()
        self.x=.02
        value=self.advance_to('home_confirmed')
        self.assertEqual(value['state'],'stopping');return value

    def test_complete_out_and_back_keeps_home_and_requires_native_landing(self):
        self.enter();self.return_home();h=self.h
        self.assertTrue(h.trial.current['horizontalCompleted'])
        self.assertEqual(h.trial.current['grant']['origin'],dict(x=0.,y=0.,z=0.))
        result=h.finish_landing()
        self.assertEqual(result['scope'],'native_horizontal_out_and_back_trial_only')
        self.assertEqual(result['missionSuccess'],'unknown')
        names=[n for n,_ in h.adapter.calls]
        self.assertIn('nudge_horizontal',names);self.assertEqual(names.count('land'),1)
        moving=names[names.index('nudge_horizontal'):names.index('land')]
        self.assertTrue(all(n in ('nudge_horizontal','brake_hold_z') for n in moving))
        self.assertFalse(h.trial.marker.exists())

    def test_transport_stop_cannot_skip_checkpoint_stationarity(self):
        self.enter();self.x=.36;self.h.send(speed=.1)
        for _ in range(8):value=self.h.send(speed=.1)
        self.assertEqual(value['horizontalStatus']['checkpoint']['state'],'pending')
        self.assertNotIn('land',[n for n,_ in self.h.adapter.calls])

    def test_real_stop_settle_below_peak_uses_reviewed_altitude_band(self):
        h=self.h;h.ascend();h.send(height=2.801682233810425)
        h.send(height=2.795117139816284);h.run_to('horizontal')
        self.assertAlmostEqual(h.trial.current['horizontalAnchorZ'],-2.795117139816284)
        self.return_home();h.finish_landing()

    def test_abort_away_returns_before_landing_and_keeps_failure(self):
        self.enter();h=self.h;self.x=.25;h.send()
        h.trial.abort(h.bound);self.advance_to('returning');h.send()
        self.x=.02;value=self.advance_to('home_confirmed')
        self.assertEqual(value['state'],'stopping');self.assertEqual(value['reason'],'operator_abort')
        result=h.finish_landing('failed_landed');self.assertFalse(result['horizontalCompleted'])

    def test_collision_away_stops_and_quarantines_without_landing(self):
        self.enter();h=self.h;self.x=.2;h.contact=h.stamp+100000000
        value=h.send();self.assertEqual(value['state'],'quarantined')
        self.assertTrue(h.trial.marker.exists());self.assertNotIn('land',[n for n,_ in h.adapter.calls])
        self.assertEqual([n for n,_ in h.adapter.calls][-1: ],['brake_hold_z'])

    def test_collision_before_stage_is_retained_and_prevents_any_horizontal_pulse(self):
        for phase in ('stopping','holding'):
            with self.subTest(phase=phase):
                # Each instance has a new immutable ownership folder.
                if phase=='holding':self.doCleanups();self.setUp()
                h=self.h;h.ascend();h.send(height=2.805)
                if phase=='holding':h.run_to('holding')
                h.contact=h.stamp+100000000;h.send()
                self.assertEqual(h.trial.current['reason'],'new_collision')
                h.finish_landing('failed_landed')
                self.assertNotIn('nudge_horizontal',[n for n,_ in h.adapter.calls])

    def test_invalid_pose_away_cannot_fall_through_to_vertical_landing(self):
        self.enter();self.x=.6;value=self.h.send()
        self.assertEqual(value['state'],'quarantined')
        self.assertNotIn('land',[n for n,_ in self.h.adapter.calls])

    def test_expired_lease_is_not_renewed_by_home_handoff_or_landing(self):
        self.enter();h=self.h;self.x=.2
        deadline=h.trial.horizontal.status()['heartbeatDeadline']
        for _ in range(22):
            value=h.send(heartbeat=False)
            if value.get('horizontalStatus',{}).get('phase')=='returning':break
        self.assertTrue(value['horizontalStatus']['heartbeatExpired'])
        h.send(heartbeat=False);self.x=.02
        value=self.advance_to('home_confirmed',heartbeat=False)
        self.assertEqual(value['state'],'stopping')
        self.assertEqual(h.trial.guard.export_lease_deadline(require_live=False),deadline)
        self.assertTrue(h.trial.guard.status()['heartbeatExpired'])
        h.finish_landing('failed_landed')

    def test_restart_does_not_reconstruct_stage_or_replay_intents(self):
        self.enter();self.x=.2;self.h.send();before=list(self.h.adapter.calls)
        restored=VerticalTrial(self.h.root,self.h.clock)
        self.assertEqual(restored.status()['state'],'quarantined');self.assertIsNone(restored.horizontal)
        restored.tick(self.h.adapter,self.h.sample(),self.h.bound)
        self.assertEqual(before,self.h.adapter.calls)

    def test_extension_mutation_blocks_command_before_rpc(self):
        self.enter();h=self.h
        value=json.loads(h.trial.marker.read_text());value['horizontalAuthorization']['reference']['artifactSha256']='0'*64
        h.trial.marker.write_text(json.dumps(value));before=len(h.adapter.calls)
        self.x=.2;h.send();self.assertEqual(len(h.adapter.calls),before)
        self.assertTrue(h.trial.status()['quarantined'])

    def test_horizontal_primitive_requires_stage_proposal(self):
        self.h.start()
        with self.assertRaises(ValueError):self.h.trial._command(self.h.adapter,'nudge_horizontal',direction=1,hold_z=-2.8)
        self.assertFalse(self.h.adapter.calls)

    def test_slow_pulse_return_dispatches_new_stop_before_quarantine(self):
        h=self.h
        self.enter()
        def slow(**params):
            result=h.adapter._call('nudge_horizontal',**params);h.clock.step(.6);return result
        h.adapter.nudge_horizontal=slow
        h.send()
        self.assertEqual(h.trial.status()['state'],'quarantined')
        self.assertEqual([n for n,_ in h.adapter.calls][-2:],['nudge_horizontal','brake_hold_z'])
        self.assertNotIn('land',[n for n,_ in h.adapter.calls])

    def test_unknown_pulse_return_attempts_distinct_stop_without_replaying_pulse(self):
        h=self.h
        self.enter()
        def failed(**params):
            h.adapter._call('nudge_horizontal',**params);raise TimeoutError('unknown RPC return')
        h.adapter.nudge_horizontal=failed
        h.send()
        self.assertEqual(h.trial.status()['state'],'quarantined')
        self.assertEqual([n for n,_ in h.adapter.calls][-2:],['nudge_horizontal','brake_hold_z'])

    def test_wrong_reference_or_http_authorization_is_rejected(self):
        with self.assertRaises(ValueError):make_horizontal_authorization(self.profile,dict(self.ref,artifactSha256='0'*64),70.)
        self.authorization={'approved':True}
        with self.assertRaises(ValueError):self.h.start()
        self.assertFalse(self.h.trial.marker.exists())

    def test_adapter_has_fixed_params_and_rejects_bool_or_nonfinite(self):
        a=AirSimAdapter.__new__(AirSimAdapter);a.client=Mock()
        a.nudge_horizontal(-1,-2.805)
        a.client.moveByVelocityZAsync.assert_called_once_with(-.08,0.,-2.805,.2)
        for direction,z in ((True,-2.8),(0,-2.8),(2,-2.8),(1,float('nan'))):
            with self.assertRaises(ValueError):a.nudge_horizontal(direction,z)
        a.client.reset_mock();a.brake_hold_z(-2.795)
        a.client.moveByVelocityZAsync.assert_called_once_with(0.,0.,-2.795,4.)
        a.client.hoverAsync.assert_not_called()
        with self.assertRaises(ValueError):a.brake_hold_z(True)
