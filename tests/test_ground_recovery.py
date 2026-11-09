"""Archived ground-recovery checks; temporary files only, no live SDK or OS."""
import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from autms_runtime import ground_recovery as recovery
from autms_runtime.vertical_trial import _crosscheck, make_validated_grant
from test_vertical_trial import binding, limits


class GroundRecoveryArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = SimpleNamespace(root=self.root)
        self.run_id = binding()['runId']
        self.scene = binding()['sceneGeneration']
        self.folder = self.root / 'vertical_trials' / self.run_id
        self.folder.mkdir(parents=True)
        self.now = datetime(2026, 10, 29, tzinfo=timezone.utc)
        self.start_time = self.now - timedelta(seconds=60)
        self.origin = dict(x=0., y=0., z=1.6)
        bounded = limits()
        bounded.update(settleSeconds=1., maxTelemetryAgeSeconds=.5,
                       maxSpeedMetersPerSecond=3., maxTiltDegrees=15., maxDescentMeters=.05)
        grant = make_validated_grant(binding(), self.origin, bounded,
                                    dict(id='admission-a', artifactSha256='b' * 64), 'c' * 64)
        self.receipt = 'vertical-receipt-' + '3' * 32
        self.intent = dict(action='land', parameters={}, receiptId=self.receipt)
        self.events = [self.event('trial_reserved', 0., state='queued'),
                       self.event('control_intent', 1., **self.intent, poseClamp=False),
                       self.event('control_returned', 1.01, action='land', receiptId=self.receipt,
                                  completionStillUnconfirmed=True)]
        # The actual failure had speed .203 in its only true collision frame;
        # the next frame had a newer contact timestamp but a false collision flag.
        self.events.append(self.observation(2., speed=.203, collided=True, z=1.6198,
                                            reference_z=1.6127, collision='1900000000'))
        for index in range(1, 11):
            self.events.append(self.observation(2. + .2 * index, collision='2000000000'))
        self.events.append(self.event('quarantined', 4.1, state='quarantined', reason='landing_not_confirmed'))
        self.state = dict(runId=self.run_id, grant=grant._data, state='quarantined', quarantined=True,
                          reason='landing_not_confirmed', commandsSent=1, lastIntent=self.intent,
                          landingCommandSent=True, landingAttempts=1, landingCollisionBaselineNs='1000000000',
                          lastTelemetry=copy.deepcopy(self.events[-2]['sample']))
        self.clock = patch.object(recovery, '_now_utc', return_value=self.now)
        self.utc_now = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.factory = patch('autms_runtime.vertical_trial.make_ground_recovery_proof', create=True,
                             side_effect=lambda *args: dict(binding=args[0], point=args[1], reference=args[2], stamp=args[3]))
        self.make = self.factory.start()
        self.addCleanup(self.factory.stop)

    def event(self, kind, at, state='landing', **fields):
        return dict(kind=kind, recordedAt=(self.start_time + timedelta(seconds=at)).isoformat(),
                    monotonicSeconds=10. + at, runId=self.run_id, state=state, **fields)

    def observation(self, at, speed=0., collided=False, z=1.6127, reference_z=None, collision='2000000000'):
        point = dict(x=0., y=0., z=z)
        sample = dict(position=point, speed=speed, tiltDeg=0., landed=False, apiControl=True,
                      sensorTimestampNs=str(round(at * 1e9)), collisionTimestampNs=collision,
                      hasCollided=collided, referencePosition=dict(point, z=z if reference_z is None else reference_z),
                      positionSampleSkewSeconds=.02, simulatorPaused=False)
        _, cross = _crosscheck(sample)
        return self.event('telemetry', at, sample=sample, positionCrosscheck=cross)

    def write(self, state=None, marker=None, events=None):
        state = self.state if state is None else state
        marker = state if marker is None else marker
        events = self.events if events is None else events
        (self.folder / 'state.json').write_text(json.dumps(state), encoding='utf-8')
        (self.root / 'vertical_trial_unresolved.json').write_text(json.dumps(marker), encoding='utf-8')
        (self.folder / 'events.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in events), encoding='utf-8')

    def build(self):
        return recovery.build_ground_recovery_proof(self.store, self.run_id, 'executor-new', self.scene)

    def change_sample(self, index, **changes):
        self.events[index]['sample'].update(changes)
        _, cross = _crosscheck(self.events[index]['sample'])
        self.events[index]['positionCrosscheck'] = cross

    def test_true_impact_frame_then_false_flags_produces_bound_read_only_proof(self):
        self.write()
        before = {p: p.read_bytes() for p in (self.folder / 'state.json', self.folder / 'events.jsonl', self.root / 'vertical_trial_unresolved.json')}
        proof = self.build()
        self.assertEqual(proof['binding']['executorInstance'], 'executor-new')
        self.assertEqual(proof['binding']['planSha256'], self.state['grant']['binding']['planSha256'])
        self.assertEqual(proof['point'], dict(x=0., y=0., z=1.6127))
        self.assertEqual(proof['stamp'], '1900000000')
        path = self.folder / 'events.jsonl'
        self.assertEqual(proof['reference'], dict(path=str(path.resolve()), sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.assertEqual(self.make.call_count, 1)

    def test_windows_scene_path_normalization_does_not_rebind_generation(self):
        self.scene = dict(self.scene, executable='E:\\SCENE\\CityEnviron.EXE')
        self.write()
        self.assertEqual(self.build()['binding']['sceneGeneration']['executable'], 'e:/scene/cityenviron.exe')
        for field, value in (('pid', 124), ('creationTicks', '134376000000000002')):
            self.scene = dict(binding()['sceneGeneration'], **{field: value})
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'scene generation'):
                self.build()

    def test_real_internal_proof_enters_only_a_fresh_ground_watch(self):
        self.factory.stop()
        from autms_runtime.vertical_trial import GroundRecoveryProof, VerticalTrial
        self.write()
        proof = self.build()
        self.assertIsInstance(proof, GroundRecoveryProof)
        self.assertEqual(proof._data['scope'], 'ground_stop_disarm_release_only')
        self.assertEqual(proof._data['binding']['executorInstance'], 'executor-new')
        trial = VerticalTrial(self.root, clock=lambda: 10.)
        live = self.observation(4.2)['sample']
        result = trial.begin_ground_recovery(proof, live)
        self.assertEqual(result['state'], 'ground_recovery_verifying')
        self.assertEqual(result['groundRecovery']['permittedActions'], ['stop', 'hover', 'disarm', 'release'])
        self.assertFalse(result['groundRecovery']['oldFlightLeaseRevived'])

    def test_real_driver_rechecks_frozen_archive_before_recovery_watch(self):
        self.factory.stop()
        from autms_runtime.vertical_trial import VerticalTrial, VerticalTrialConflict
        self.write()
        proof = self.build()
        path = self.folder / 'events.jsonl'
        path.write_bytes(path.read_bytes() + b'\n')
        trial = VerticalTrial(self.root, clock=lambda: 10.)
        with self.assertRaisesRegex(VerticalTrialConflict, 'changed after verification'):
            trial.begin_ground_recovery(proof, self.observation(4.2)['sample'])
        self.assertEqual(trial.status()['state'], 'quarantined')
        self.assertTrue(trial.marker.exists())

    def test_marker_state_and_trial_association_must_agree(self):
        marker = copy.deepcopy(self.state)
        marker['grant']['binding']['commandId'] = 'other-command'
        self.write(marker=marker)
        with self.assertRaisesRegex(ValueError, 'disagree'):
            self.build()
        self.events[-1]['runId'] = 'vertical-' + '9' * 32
        self.write()
        with self.assertRaisesRegex(ValueError, 'misassociated'):
            self.build()
        self.make.assert_not_called()

    def test_no_contact_old_contact_and_lost_api_never_create_a_proof(self):
        original = copy.deepcopy(self.events)
        for change in ('no_contact', 'old_contact', 'lost_api'):
            self.events = copy.deepcopy(original)
            if change == 'no_contact':
                for row in self.events:
                    if row['kind'] == 'telemetry':
                        row['sample'].update(hasCollided=False,collisionTimestampNs='1000000000')
            elif change == 'old_contact':
                for row in self.events:
                    if row['kind'] == 'telemetry':
                        row['sample']['collisionTimestampNs'] = '1000000000'
            else:
                self.change_sample(5, apiControl=False)
            self.write()
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.build()
        self.make.assert_not_called()

    def test_contact_does_not_establish_support_without_one_second_stable(self):
        self.events = self.events[:7]
        self.state['lastTelemetry'] = copy.deepcopy(self.events[-1]['sample'])
        self.write()
        with self.assertRaisesRegex(ValueError, 'one second'):
            self.build()
        self.make.assert_not_called()

    def test_impact_must_settle_within_two_seconds(self):
        self.events = self.events[:4]
        for index in range(1, 21):
            self.events.append(self.observation(2. + .2 * index, speed=.1 if index < 12 else 0.))
        self.events.append(self.event('quarantined', 6.1, state='quarantined', reason='landing_not_confirmed'))
        self.state['lastTelemetry'] = copy.deepcopy(self.events[-2]['sample'])
        self.write()
        with self.assertRaisesRegex(ValueError, 'bounded contact window'):
            self.build()

    def test_motion_or_displacement_after_settling_invalidates_contact(self):
        original = copy.deepcopy(self.events)
        for change in ('speed', 'position', 'tilt'):
            self.events = copy.deepcopy(original)
            if change == 'speed':
                self.change_sample(6, speed=.051)
            elif change == 'position':
                point = dict(x=.0201, y=0., z=1.6127)
                self.change_sample(6, position=point, referencePosition=point)
            else:
                self.change_sample(6, tiltDeg=5.01)
            self.write()
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.build()
        self.make.assert_not_called()

    def test_sample_gap_and_reversed_sensor_time_are_rejected(self):
        original = copy.deepcopy(self.events)
        for change in ('gap', 'sensor'):
            self.events = copy.deepcopy(original)
            if change == 'gap':
                self.events[6]['monotonicSeconds'] += .4
            else:
                self.events[6]['sample']['sensorTimestampNs'] = self.events[5]['sample']['sensorTimestampNs']
            self.write()
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.build()

    def test_inconsistent_reference_and_paused_observation_cannot_support_recovery(self):
        original = copy.deepcopy(self.events)
        for change in ('reference', 'paused', 'skew'):
            self.events = copy.deepcopy(original)
            if change == 'reference':
                self.events[5]['positionCrosscheck']['zDiscrepancyMeters'] = .2
            elif change == 'paused':
                self.events[5]['sample']['simulatorPaused'] = True
            else:
                self.events[5]['sample']['positionSampleSkewSeconds'] = .101
            self.write()
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.build()

    def test_post_contact_control_or_incomplete_receipt_never_grants_recovery(self):
        self.events.insert(-1, self.event('control_intent', 4.05, action='hover', parameters={},
                                        receiptId='vertical-receipt-' + '4' * 32, poseClamp=False))
        self.events.insert(-1, self.event('control_returned', 4.06, action='hover',
                                        receiptId='vertical-receipt-' + '4' * 32))
        self.state.update(commandsSent=2, lastIntent={key: self.events[-3][key] for key in ('action', 'parameters', 'receiptId')})
        self.write()
        with self.assertRaisesRegex(ValueError, 'later control intent'):
            self.build()
        self.events.pop(-2)
        self.write()
        with self.assertRaisesRegex(ValueError, 'Incomplete'):
            self.build()

    def test_unfinished_native_landing_and_future_event_clocks_are_rejected(self):
        self.write()
        self.utc_now.return_value = self.start_time + timedelta(seconds=10.)
        with self.assertRaisesRegex(ValueError, 'still be running'):
            self.build()
        self.utc_now.return_value = self.start_time + timedelta(seconds=3.)
        with self.assertRaisesRegex(ValueError, 'future'):
            self.build()

    def test_disallowed_or_wrong_quarantine_state_is_rejected(self):
        original = copy.deepcopy(self.state)
        for field, value in (('reason', 'rpc_failure'), ('state', 'passed'), ('quarantined', False)):
            self.state = copy.deepcopy(original)
            self.state[field] = value
            self.write()
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.build()
        self.state = copy.deepcopy(original)
        self.state['grant']['limits']['landingAllowed'] = False
        self.write()
        with self.assertRaisesRegex(ValueError, 'permission'):
            self.build()

    def test_last_sample_and_command_ledger_must_match_state(self):
        self.state['lastTelemetry']['speed'] = .01
        self.write()
        with self.assertRaisesRegex(ValueError, 'last archived'):
            self.build()
        self.state['lastTelemetry'] = copy.deepcopy(self.events[-2]['sample'])
        self.state['commandsSent'] = 2
        self.write()
        with self.assertRaisesRegex(ValueError, 'ledger'):
            self.build()

    def test_partial_and_unknown_json_records_are_rejected(self):
        self.write()
        path = self.folder / 'events.jsonl'
        path.write_bytes(path.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, 'partial'):
            self.build()
        self.events[-1]['kind'] = 'unknown_recovery_override'
        self.write()
        with self.assertRaisesRegex(ValueError, 'Unknown'):
            self.build()
        path.write_bytes(b'{"kind":"trial_reserved","kind":"telemetry"}\n')
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            self.build()

    def test_archive_change_during_verification_is_rejected_before_factory(self):
        self.write()
        original = recovery._read
        calls = []
        def changing(path, root, maximum):
            value = original(path, root, maximum)
            calls.append(path)
            return value + b' ' if len(calls) == 6 else value
        with patch.object(recovery, '_read', side_effect=changing):
            with self.assertRaisesRegex(ValueError, 'changed during'):
                self.build()
        self.make.assert_not_called()

    def test_path_escape_is_rejected_before_any_archive_read(self):
        for run_id in ('../outside', 'vertical-../../outside', 'vertical-' + 'a' * 31):
            with self.subTest(run_id=run_id), self.assertRaisesRegex(ValueError, 'identity'):
                recovery.build_ground_recovery_proof(self.store, run_id, 'executor-new', self.scene)


class PersistentCollisionTimeRecoveryTests(unittest.TestCase):
    event=GroundRecoveryArchiveTests.event
    observation=GroundRecoveryArchiveTests.observation
    build=GroundRecoveryArchiveTests.build
    change_sample=GroundRecoveryArchiveTests.change_sample

    def setUp(self):
        GroundRecoveryArchiveTests.setUp(self)
        self.factory.stop()
        self.contact_stamp='1948998912'  # 51.001088ms before the first observed new native timestamp.
        self.events.insert(3,self.observation(1.8,speed=.20299388468265533,z=1.6096266508102417,
            reference_z=1.6053632497787476,collision=self.state['landingCollisionBaselineNs']))
        self.events[4]=self.observation(2.,z=1.6127333641052246,collision=self.contact_stamp)
        for row in self.events[5:]:
            if row['kind']=='telemetry':row['sample'].update(hasCollided=False,collisionTimestampNs=self.contact_stamp)
        self.initial_events=copy.deepcopy(self.events)

    def write(self):
        self.state['lastTelemetry']=copy.deepcopy([row for row in self.events if row['kind']=='telemetry'][-1]['sample'])
        GroundRecoveryArchiveTests.write(self)

    def prove(self):
        self.write();return self.build()

    def test_false_flag_and_advanced_native_timestamp_preserve_the_actual_observed_basis(self):
        proof=self.prove();data=proof._data;detail=data['nativeCollisionObservation']
        self.assertEqual(data['supportBasis'],'archived_fresh_landing_contact')
        self.assertEqual(data['supportBasisDetail'],'native_collision_timestamp_advanced_then_continuous_support')
        self.assertEqual(detail['supportBasis'],data['supportBasisDetail'])
        self.assertFalse(detail['originalHasCollided']);self.assertFalse(detail['collisionFlagRewritten'])
        self.assertEqual(detail['previousTimestampNs'],'1000000000')
        self.assertEqual(detail['currentTimestampNs'],self.contact_stamp)
        self.assertAlmostEqual(detail['ageSeconds'],.051001088)
        self.assertTrue(detail['timestampAdvancedSincePreviousLandingObservation'])
        self.assertTrue(all(row['sample']['hasCollided'] is False for row in self.events if row['kind']=='telemetry'))
        self.assertEqual(data['contactTimestampNs'],self.contact_stamp)
        path=self.folder/'events.jsonl';before=path.read_bytes()
        self.build();self.assertEqual(before,path.read_bytes())

    def test_timestamp_proof_uses_existing_four_argument_factory_and_ground_only_watch(self):
        from autms_runtime.vertical_trial import make_ground_recovery_proof,VerticalTrial
        calls=[]
        def old_factory(*args):
            self.assertEqual(len(args),4);calls.append(args);return make_ground_recovery_proof(*args)
        with patch('autms_runtime.vertical_trial.make_ground_recovery_proof',side_effect=old_factory):proof=self.prove()
        self.assertEqual(len(calls),1)
        trial=VerticalTrial(self.root,clock=lambda:10.)
        status=trial.begin_ground_recovery(proof,self.observation(4.2)['sample'])
        self.assertEqual(status['state'],'ground_recovery_verifying')
        self.assertEqual(status['groundRecovery']['permittedActions'],['stop','hover','disarm','release'])
        requested=json.loads((self.folder/'events.jsonl').read_text(encoding='utf-8').splitlines()[-1])
        self.assertEqual(requested['proof']['nativeCollisionObservation']['originalHasCollided'],False)

    def test_old_future_stale_nonadvancing_or_missing_preceding_time_cannot_establish_contact(self):
        for change in ('old','future','stale','nonadvancing','missing_previous','missing_previous_timestamp'):
            self.events=copy.deepcopy(self.initial_events)
            if change=='old':
                for row in self.events:
                    if row['kind']=='telemetry':row['sample']['collisionTimestampNs']='1000000000'
            elif change=='future':
                for row in self.events[4:]:
                    if row['kind']=='telemetry':row['sample']['collisionTimestampNs']='2100000000'
            elif change=='stale':
                for row in self.events:
                    if row['kind']=='telemetry':row['sample']['sensorTimestampNs']=str(int(row['sample']['sensorTimestampNs'])+3000000000)
            elif change=='nonadvancing':self.events[3]['sample']['collisionTimestampNs']=self.contact_stamp
            elif change=='missing_previous':self.events.pop(3)
            else:self.events[3]['sample'].pop('collisionTimestampNs')
            with self.subTest(change=change),self.assertRaises(ValueError):self.prove()

    def test_timestamp_advance_must_be_bracketed_by_fresh_landing_observations(self):
        prior=self.events[3]
        prior['monotonicSeconds']=11.4;prior['recordedAt']=(self.start_time+timedelta(seconds=1.4)).isoformat()
        prior['sample']['sensorTimestampNs']='1400000000'
        with self.assertRaisesRegex(ValueError,'No new native'):self.prove()

    def test_missing_land_baseline_and_contact_away_from_origin_are_rejected(self):
        self.state.pop('landingCollisionBaselineNs')
        with self.assertRaisesRegex(ValueError,'baseline'):self.prove()
        self.state['landingCollisionBaselineNs']='1000000000'
        for mode in ('position','reference','vertical'):
            self.events=copy.deepcopy(self.initial_events)
            point=dict(x=.201,y=0.,z=1.6127333641052246)
            if mode=='position':self.change_sample(4,position=point,referencePosition=point)
            elif mode=='reference':self.change_sample(4,referencePosition=point)
            else:
                point=dict(x=0.,y=0.,z=self.origin['z']+.121)
                self.change_sample(4,position=point,referencePosition=point)
            with self.subTest(mode=mode),self.assertRaises(ValueError):self.prove()

    def test_persistent_timestamp_does_not_relax_the_subsequent_support_requirements(self):
        for field,value in (('speed',.051),('tiltDeg',5.01),('position',dict(x=.021,y=0.,z=1.6127333641052246))):
            self.events=copy.deepcopy(self.initial_events)
            self.change_sample(6,**{field:value})
            with self.subTest(field=field),self.assertRaises(ValueError):self.prove()

    def test_timestamp_path_still_requires_complete_receipts_and_scene_identity(self):
        self.events.pop(2)
        with self.assertRaises(ValueError):self.prove()
        self.events=copy.deepcopy(self.initial_events);self.scene=dict(self.scene,pid=999)
        with self.assertRaisesRegex(ValueError,'scene generation'):self.prove()

    def test_actual_c3_native_clock_values_need_no_fabricated_boolean(self):
        current_sensor=1793210098996527872;current_collision=1793210098945526784
        previous_sensor=1793210098873525248;old_collision=1793208036755534336
        shift=current_sensor-2000000000
        self.state['landingCollisionBaselineNs']=str(old_collision)
        for row in self.events:
            if row['kind']=='telemetry':
                row['sample']['sensorTimestampNs']=str(int(row['sample']['sensorTimestampNs'])+shift)
                row['sample']['collisionTimestampNs']=str(current_collision)
        self.events[3]['sample'].update(sensorTimestampNs=str(previous_sensor),collisionTimestampNs=str(old_collision))
        proof=self.prove();detail=proof._data['nativeCollisionObservation']
        self.assertEqual(detail['currentTimestampNs'],str(current_collision))
        self.assertEqual(detail['previousSensorTimestampNs'],str(previous_sensor))
        self.assertEqual(detail['originalHasCollided'],False)
        self.assertAlmostEqual(detail['ageSeconds'],.051001088)


class NativeGroundRecoveryArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.store=SimpleNamespace(root=self.root)
        self.run_id=binding()['runId'];self.scene=binding()['sceneGeneration']
        self.folder=self.root/'vertical_trials'/self.run_id;self.folder.mkdir(parents=True)
        self.now=datetime(2026,10,29,tzinfo=timezone.utc);self.start_time=self.now-timedelta(seconds=60)
        self.origin=dict(x=0.,y=0.,z=1.603636384010315)
        bounded=limits();bounded.update(settleSeconds=1.,maxTelemetryAgeSeconds=.5,
            maxSpeedMetersPerSecond=3.,maxTiltDegrees=15.,maxDescentMeters=.05)
        grant=make_validated_grant(binding(),self.origin,bounded,dict(id='admission-a',artifactSha256='b'*64),'c'*64)
        self.initial=self.sample(0.,False)
        _,cross=_crosscheck(self.initial)
        self.events=[self.event('trial_reserved',0.,state='queued',
            groundReference={key:self.initial[key] for key in ('sensorTimestampNs','position','speed','tiltDeg','landed','apiControl')},
            positionCrosscheck=cross),self.observation(.2,False,'queued')]
        self.command('enable',.21,'queued',1)
        self.events.append(self.observation(.4,True,'armed'));self.command('stop',.41,'armed',2);self.command('hover',.43,'armed',3)
        self.events.extend([self.observation(.6,True,'stopping'),self.observation(.8,True,'holding')])
        self.command('stop',.81,'holding',4);self.command('hover',.83,'holding',5)
        self.events.extend(self.observation(at,True,'ground_stopping') for at in (1.,1.2,1.4,1.6))
        self.events.append(self.event('quarantined',1.61,state='quarantined',reason='ground_stop_not_confirmed'))
        self.state=dict(runId=self.run_id,grant=grant._data,state='quarantined',quarantined=True,
            reason='telemetry_receive_timeout',faultReason='ground_stop_not_confirmed',commandsSent=5,
            lastIntent={},landingCommandSent=False,
            initialSensorTimestampNs=self.initial['sensorTimestampNs'],maxHeightMeters=0.,
            maxHorizontalDriftMeters=0.,targetReached=False,lastTelemetry=copy.deepcopy(self.events[-2]['sample']))
        self.sync_state()
        self.clock=patch.object(recovery,'_now_utc',return_value=self.now);self.clock.start();self.addCleanup(self.clock.stop)

    def event(self,kind,at,state='ground_stopping',**fields):
        return dict(kind=kind,recordedAt=(self.start_time+timedelta(seconds=at)).isoformat(),
            monotonicSeconds=10.+at,runId=self.run_id,state=state,**fields)

    def sample(self,at,api=True):
        return dict(position=copy.deepcopy(self.origin),speed=0.,tiltDeg=0.,landed=True,apiControl=api,
            sensorTimestampNs=str(round((1.+at)*1e9)),collisionTimestampNs='500000000',hasCollided=False,
            referencePosition=copy.deepcopy(self.origin),positionSampleSkewSeconds=.02,simulatorPaused=False)

    def observation(self,at,api=True,state='ground_stopping'):
        raw=self.sample(at,api);_,cross=_crosscheck(raw)
        return self.event('telemetry',at,state=state,sample=raw,positionCrosscheck=cross,
            guard=dict(binding=binding()))

    def command(self,name,at,state,serial):
        receipt='vertical-receipt-'+('%032x'%serial)
        self.events.append(self.event('control_intent',at,state=state,action=name,parameters={},receiptId=receipt,poseClamp=False))
        self.events.append(self.event('control_returned',at+.01,state=state,action=name,receiptId=receipt,
            completionStillUnconfirmed=True,response=None))

    def sync_state(self):
        commands=[row for row in self.events if row['kind']=='control_intent']
        self.state['commandsSent']=len(commands)
        self.state['lastIntent']={key:commands[-1][key] for key in ('action','parameters','receiptId')}
        observed=[row for row in self.events if row['kind']=='telemetry']
        self.state['lastTelemetry']=copy.deepcopy(observed[-1]['sample'])

    def write(self):
        self.sync_state()
        for path in (self.folder/'state.json',self.root/'vertical_trial_unresolved.json'):
            path.write_text(json.dumps(self.state),encoding='utf-8')
        (self.folder/'events.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in self.events),encoding='utf-8')

    def build(self):
        self.write()
        return recovery.build_ground_recovery_proof(self.store,self.run_id,'executor-new',self.scene)

    def change_sample(self,index,**changes):
        self.events[index]['sample'].update(changes)
        _,cross=_crosscheck(self.events[index]['sample']);self.events[index]['positionCrosscheck']=cross

    def test_native_ground_is_a_distinct_observation_basis_without_a_collision_claim(self):
        proof=self.build();data=proof._data
        self.assertEqual(data['supportBasis'],'continuous_native_ground_without_takeoff')
        self.assertEqual(data['contactPoint'],self.origin)
        self.assertEqual(data['contactTimestampNs'],self.state['lastTelemetry']['sensorTimestampNs'])
        self.assertNotEqual(data['contactTimestampNs'],self.state['lastTelemetry']['collisionTimestampNs'])
        observation=data['nativeGroundObservation']
        self.assertFalse(observation['collisionEvidenceUsed']);self.assertFalse(observation['flightCommandsPresent'])
        self.assertEqual(observation['timestampMeaning'],'native_ground_observation_not_collision')
        self.assertEqual(data['binding']['planSha256'],self.state['grant']['binding']['planSha256'])
        self.assertEqual(data['binding']['executorInstance'],'executor-new')

    def test_uses_the_existing_four_argument_internal_factory(self):
        from autms_runtime.vertical_trial import make_ground_recovery_proof
        calls=[]
        def old_factory(*args):
            self.assertEqual(len(args),4);calls.append(args)
            return make_ground_recovery_proof(*args)
        with patch('autms_runtime.vertical_trial.make_ground_recovery_proof',side_effect=old_factory):proof=self.build()
        self.assertEqual(len(calls),1);self.assertEqual(proof._data['supportBasis'],'continuous_native_ground_without_takeoff')

    def test_initial_ground_released_observation_and_crosscheck_are_required(self):
        original=copy.deepcopy(self.events)
        for change in ('missing','airborne','owned','moving','reference'):
            self.events=copy.deepcopy(original)
            if change=='missing':self.events[0].pop('groundReference')
            elif change=='airborne':self.events[0]['groundReference']['landed']=False
            elif change=='owned':self.events[0]['groundReference']['apiControl']=True
            elif change=='moving':self.events[0]['groundReference']['speed']=.051
            else:self.events[0]['positionCrosscheck']['referencePosition']['z']+=.021
            with self.subTest(change=change),self.assertRaises((ValueError,TypeError)):self.build()

    def test_any_observed_airborne_motion_bad_reference_or_phase_rejects_the_branch(self):
        original=copy.deepcopy(self.events);index=next(i for i,row in enumerate(self.events) if row['kind']=='telemetry' and row['sample']['apiControl'])
        for change in ('airborne','moving','tilt','position','reference','phase','api'):
            self.events=copy.deepcopy(original)
            if change=='airborne':self.change_sample(index,landed=False)
            elif change=='moving':self.change_sample(index,speed=.051)
            elif change=='tilt':self.change_sample(index,tiltDeg=5.01)
            elif change=='position':self.change_sample(index,position=dict(self.origin,x=.0201))
            elif change=='reference':self.change_sample(index,referencePosition=dict(self.origin,x=.0201))
            elif change=='api':self.change_sample(index,apiControl=False)
            else:self.events[index]['state']='taking_off'
            with self.subTest(change=change),self.assertRaises(ValueError):self.build()

    def test_flight_landing_release_and_duplicate_enable_are_never_accepted(self):
        original=copy.deepcopy(self.events)
        for action in ('takeoff','climb','nudge_vertical','land','disarm','release','enable'):
            self.events=copy.deepcopy(original)
            index=next(i for i,row in enumerate(self.events) if row['kind']=='control_intent' and row['action']=='stop')
            self.events[index]['action']=self.events[index+1]['action']=action
            if action=='climb':self.events[index]['parameters']={'z':self.origin['z']-3.}
            if action=='land':self.events[index]['state']=self.events[index+1]['state']='landing'
            with self.subTest(action=action),self.assertRaises(ValueError):self.build()

    def test_missing_mismatched_or_late_receipts_reject_native_ground_history(self):
        original=copy.deepcopy(self.events);index=next(i for i,row in enumerate(self.events) if row['kind']=='control_returned')
        for change in ('missing','mismatch','state'):
            self.events=copy.deepcopy(original)
            if change=='missing':self.events.pop(index)
            elif change=='mismatch':self.events[index]['receiptId']='vertical-receipt-'+'f'*32
            else:self.events[index]['state']='taking_off'
            with self.subTest(change=change),self.assertRaises(ValueError):self.build()

    def test_wrong_origin_or_reported_height_cannot_be_treated_as_never_airborne(self):
        self.state['grant']['origin']['z']+=.021
        with self.assertRaises(ValueError):self.build()
        self.state['grant']['origin']=copy.deepcopy(self.origin);self.state['maxHeightMeters']=.0201
        with self.assertRaises(ValueError):self.build()
        self.state['maxHeightMeters']=0.;self.state['maxHorizontalDriftMeters']=.0201
        with self.assertRaises(ValueError):self.build()

    def test_a_later_episode_after_quarantine_cannot_reuse_initial_ground(self):
        self.events.extend([self.observation(1.8),self.event('quarantined',1.81,state='quarantined',reason='ground_stop_not_confirmed')])
        with self.assertRaisesRegex(ValueError,'single final quarantine'):self.build()

    def test_final_one_second_tail_must_be_fresh_in_all_three_clocks(self):
        self.events=[row for row in self.events if row['kind']!='telemetry' or row['monotonicSeconds']<10.3 or row['monotonicSeconds']>=11.]
        with self.assertRaisesRegex(ValueError,'one second'):self.build()

    def test_c3_admission_gap_is_not_falsely_claimed_as_fresh_final_support(self):
        # C3 had a .513-second gap after reservation. Its later native-ground
        # tail was continuous; only that final tail establishes fresh support.
        first=next(row for row in self.events if row['kind']=='telemetry')
        first['sample']['sensorTimestampNs']='1513000000'
        # Shift the remaining sensor timeline rather than fabricate a reset.
        for row in self.events:
            if row['kind']=='telemetry' and row is not first:
                row['sample']['sensorTimestampNs']=str(int(row['sample']['sensorTimestampNs'])+400000000)
        proof=self.build()
        self.assertTrue(proof._data['nativeGroundObservation']['allArchivedObservationsGrounded'])
        self.assertGreaterEqual(proof._data['nativeGroundObservation']['finalContinuousSeconds'],1.)

    def test_changed_scene_or_recovery_reason_cannot_use_native_ground_branch(self):
        self.scene=dict(self.scene,pid=999)
        with self.assertRaisesRegex(ValueError,'scene generation'):self.build()
        self.scene=binding()['sceneGeneration'];self.state['reason']='rpc_failure'
        with self.assertRaises(ValueError):self.build()

    def test_native_samples_and_initial_timestamp_must_bind_the_original_plan(self):
        original=copy.deepcopy(self.events)
        index=next(i for i,row in enumerate(self.events) if row['kind']=='telemetry')
        for field,value in (('planSha256','f'*64),('commandId','other-command')):
            self.events=copy.deepcopy(original);self.events[index]['guard']['binding'][field]=value
            with self.subTest(field=field),self.assertRaisesRegex(ValueError,'archived plan'):self.build()
        self.events=copy.deepcopy(original);self.events[index].pop('guard')
        with self.assertRaisesRegex(ValueError,'archived plan'):self.build()
        self.events=copy.deepcopy(original);self.state['initialSensorTimestampNs']='999999999'
        with self.assertRaisesRegex(ValueError,'initial native'):self.build()


if __name__ == '__main__':
    unittest.main()
