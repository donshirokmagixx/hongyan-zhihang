"""Synthetic coordinator tests; no service, AirSim, flight, or model calls."""
from concurrent.futures import ThreadPoolExecutor
import copy
import json
import math
from pathlib import Path
import tempfile
import threading
import time
import unittest

from autms_runtime.camera_collection import CameraCollections
from autms_runtime.camera_geometry import orientation_for_world_angles
from autms_runtime.configuration import capture_context
from autms_runtime.engine import Runtime
from autms_runtime.store import Conflict


POSE = dict(pose=dict(x=0., y=0., z=0.),
            orientation=dict(w=1., x=0., y=0., z=0.))


class MemoryStore:
    def __init__(self):
        self.records = {}
        self.jobs = {}
        self.events = []
        self.active_camera = None
        self.other_lease = False
        self.recoveries = []
        self.lock = threading.RLock()

    def pending_recoveries(self):
        return copy.deepcopy(self.recoveries)

    def get(self, mid):
        with self.lock:
            return copy.deepcopy(self.records[mid])

    def change(self, mid, kind, payload=None, **changes):
        with self.lock:
            self.records[mid].update(copy.deepcopy(changes))
            self.events.append(dict(kind=kind, payload=copy.deepcopy(payload or {})))
            return self.get(mid)

    def reserve_camera(self, owner, mid, plan):
        with self.lock:
            if self.other_lease or self.active_camera:
                raise Conflict('busy')
            jid = 'camera-job-' + str(len(self.jobs))
            self.jobs[jid] = dict(id=jid, missionId=mid, ownerInstance=owner,
                                 plan=copy.deepcopy(plan), state='reserved')
            self.active_camera = jid
            return self.camera_job(jid)

    def camera_job(self, jid):
        with self.lock:
            return copy.deepcopy(self.jobs[jid])

    def active_camera_job(self):
        with self.lock:
            return self.active_camera

    def update_job(self, jid, **fields):
        with self.lock:
            self.jobs[jid].update(copy.deepcopy(fields))

    def complete(self, jid):
        with self.lock:
            self.update_job(jid, state='completed', restoreVerified=True)
            self.active_camera = None


class FakeRuntime:
    def __init__(self):
        self.session = 'synthetic-coordinator-session'
        self.closed = threading.Event()
        self.operations = threading.RLock()
        self.store = MemoryStore()
        self.health = dict(available=True, connected=True, quarantined=False,
            phase='idle', diagnosticId=None, cameraJob=None,
            telemetry=dict(landed=True, apiControl=False, speed=0.))
        self.created = []
        self.requests = []
        self.request_lock = threading.Lock()
        self.fail_begin = False
        self.fail_start = False
        self.restore_mode = 'completed'
        self.begin_mode = 'waiting'
        self.point_mode = 'pointed'
        self.on_restore = None

    def ensure_writable(self):
        if self.closed.is_set():
            raise Conflict('closed')

    def executor_status(self):
        return copy.deepcopy(self.health)

    def create(self, payload):
        self.created.append(copy.deepcopy(payload))
        mid = 'mission-' + str(len(self.created))
        self.store.records[mid] = dict(id=mid, state='draft', observationCount=0,
            usage=dict(sensorFrameRequests=0), contract=copy.deepcopy(payload))
        return self.store.get(mid)

    def start(self, mid):
        if self.fail_start:
            raise Conflict('start refused')
        return self.store.change(mid, 'mission_started', state='running')

    def executor_request(self, route, payload):
        with self.request_lock:
            self.requests.append((route, copy.deepcopy(payload)))
        jid = payload['cameraJobId']
        if route == 'camera/begin':
            if self.fail_begin:
                raise TimeoutError('ambiguous HTTP delivery')
            self.store.update_job(jid, state=self.begin_mode, bodyOrigin=copy.deepcopy(POSE))
            return dict(cameraJobId=jid, token='private-synthetic-token')
        if payload.get('token') != 'private-synthetic-token':
            raise Conflict('wrong token')
        if route == 'camera/heartbeat':
            return dict(accepted=True)
        if route != 'camera/command':
            raise AssertionError(route)
        if payload['command'] == 'point':
            self.store.update_job(jid, state=self.point_mode, viewIndex=payload['index'],
                pointingVerified=self.point_mode == 'pointed',
                verifiedCameraPose=copy.deepcopy(POSE), pointedSensorTimestampNs='100')
        else:
            if self.on_restore:
                self.on_restore(jid)
            elif self.restore_mode in ('completed', 'completed_http_error'):
                self.store.complete(jid)
            else:
                self.store.update_job(jid, state=self.restore_mode, restoreVerified=False)
            if self.restore_mode == 'completed_http_error':
                raise TimeoutError('response lost after successful restore')
        return dict(accepted=True)


class CameraCollectionsTests(unittest.TestCase):
    def setUp(self):
        self.runtime = FakeRuntime()
        self.helper = CameraCollections(self.runtime)
        self.helper.WAIT_SECONDS = .08
        self.helper.POLL_SECONDS = .002
        self.helper.HEARTBEAT_SECONDS = .005

    def tearDown(self):
        for mid in list(self.helper._heartbeats):
            self.helper._stop_heartbeat(mid)

    def start(self):
        result = self.helper.start({})
        return result['mission']

    def packet(self):
        body = dict(copy.deepcopy(POSE), available=True, landedState=0, sensorTimestampNs='101',
                    source='getMultirotorState.kinematics_estimated', frame='airsim_ned',
                    linearVelocity=dict(x=0., y=0., z=0.),
                    synchronizedWithImage=False)
        return dict(copy.deepcopy(POSE), depthPose=copy.deepcopy(POSE['pose']),
            depthOrientation=copy.deepcopy(POSE['orientation']),
            sensorTimestampNs='101', depthTimestampNs='102', landedState=0,
            bodyEstimateBefore=copy.deepcopy(body), bodyEstimateAfter=copy.deepcopy(body))

    def point(self):
        record = self.start()
        receipt = self.helper.before_capture(record, 0)
        return record, receipt

    def commands(self, command):
        return [payload for route, payload in self.runtime.requests
                if route == 'camera/command' and payload['command'] == command]

    def test_start_creates_fresh_offline_fixed_profile_three_views(self):
        mission = self.start()
        payload = self.runtime.created[0]
        self.assertEqual(payload['text'], '检查施工路口，不要降落')
        self.assertEqual(payload['parser'], 'offline')
        self.assertEqual(payload['mode'], 'shadow')
        self.assertEqual(payload['runConfigId'], 'city_local_geometry_shadow_v1')
        self.assertEqual(payload['budget'], dict(maxSensorFrames=3, maxSeconds=90))
        job = self.runtime.store.camera_job(mission['cameraJobId'])
        self.assertEqual(job['plan'], [dict(yawDegrees=-130, pitchDegrees=80),
            dict(yawDegrees=-12, pitchDegrees=60), dict(yawDegrees=100, pitchDegrees=60)])
        self.assertEqual(mission['state'], 'running')
        self.helper.after_collection(mission['id'])
        second = self.start()
        self.assertNotEqual(mission['id'], second['id'])
        self.assertNotEqual(mission['cameraJobId'], second['cameraJobId'])

    def test_overrides_rejected_before_create(self):
        for payload in ([1], 'x', {'yawDegrees': 0}, {'plan': []},
                        {'budget': {'maxSensorFrames': 10}}, {'parser': 'online'}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.helper.start(payload)
        self.assertEqual(self.runtime.created, [])
        self.assertEqual(self.runtime.requests, [])

    def test_only_idle_grounded_released_executor_is_accepted(self):
        bad = [dict(available=False), dict(connected=False), dict(quarantined=True),
            dict(phase='waiting'), dict(diagnosticId='other'), dict(cameraJob={'id': 'other'})]
        bad += [dict(telemetry=dict(landed=landed, apiControl=api, speed=speed))
            for landed, api, speed in ((False, False, 0), (1, False, 0),
                (True, True, 0), (True, 0, 0), (True, False, .1),
                (True, False, -1), (True, False, True), (True, False, math.nan))]
        original = copy.deepcopy(self.runtime.health)
        for changes in bad:
            self.runtime.health = dict(original, **changes)
            with self.subTest(changes=changes), self.assertRaises(Conflict):
                self.helper.start()
        self.assertEqual(self.runtime.created, [])

    def test_pending_recovery_blocks_collection(self):
        self.runtime.store.recoveries = [{'missionId': 'old'}]
        with self.assertRaises(Conflict):
            self.helper.start()
        self.assertEqual(self.runtime.created, [])

    def test_exclusive_reservation_refuses_existing_control_owner(self):
        self.runtime.store.other_lease = True
        with self.assertRaises(Conflict):
            self.helper.start()
        self.assertEqual(self.runtime.requests, [])

    def test_ambiguous_begin_preserves_active_job_and_records_no_token(self):
        self.runtime.fail_begin = True
        with self.assertRaises(TimeoutError):
            self.helper.start()
        self.assertIsNotNone(self.runtime.store.active_camera_job())
        self.assertEqual(self.runtime.store.get('mission-1')['state'], 'failed')
        self.assertEqual(self.commands('restore'), [])
        self.assertEqual(self.helper._credentials, {})

    def test_failed_runtime_start_attempts_verified_restore(self):
        self.runtime.fail_start = True
        with self.assertRaises(Conflict):
            self.helper.start()
        self.assertIsNone(self.runtime.store.active_camera_job())
        self.assertEqual(len(self.commands('restore')), 1)
        self.assertEqual(self.runtime.store.get('mission-1')['state'], 'failed')
        self.assertEqual(self.helper._credentials, {})

    def test_waiting_timeout_attempts_restore_and_never_starts_capture(self):
        self.runtime.begin_mode = 'queued'
        with self.assertRaises(TimeoutError):
            self.helper.start()
        self.assertEqual(self.runtime.store.get('mission-1')['state'], 'failed')
        self.assertFalse(any(e['kind'] == 'mission_started' for e in self.runtime.store.events))
        self.assertEqual(len(self.commands('restore')), 1)

    def test_point_waits_for_actual_verification_without_using_sensor_budget(self):
        record, receipt = self.point()
        self.assertEqual(receipt['viewIndex'], 0)
        self.assertTrue(receipt['pointingVerified'])
        self.assertEqual(self.runtime.store.get(record['id'])['usage']['sensorFrameRequests'], 0)
        self.assertEqual(self.runtime.store.get(record['id'])['observationCount'], 0)

    def test_repeat_verified_view_is_idempotent_after_pause_before_reservation(self):
        record, receipt = self.point()
        again = self.helper.before_capture(record, 0)
        self.assertEqual(receipt, again)
        self.assertEqual(len(self.commands('point')), 1)

    def test_all_three_views_are_bounded_and_independently_pointed(self):
        record = self.start()
        for index in range(3):
            self.runtime.store.records[record['id']]['usage']['sensorFrameRequests'] = index
            self.assertEqual(self.helper.before_capture(record, index)['viewIndex'], index)
        for index in (-1, 3, True, 1.0):
            with self.subTest(index=index), self.assertRaises(Conflict):
                self.helper.before_capture(record, index)
        self.assertEqual([item['index'] for item in self.commands('point')], [0, 1, 2])

    def test_unverified_point_times_out_and_aborted_point_exits_early(self):
        record = self.start()
        self.runtime.point_mode = 'pointing'
        with self.assertRaises(TimeoutError):
            self.helper.before_capture(record, 0)
        self.runtime.store.change(record['id'], 'task_aborted', state='aborted')
        with self.assertRaises(Conflict):
            self.helper.before_capture(record, 0)

    def test_foreign_job_or_lost_reservation_cannot_point(self):
        record = self.start()
        self.runtime.store.update_job(record['cameraJobId'], ownerInstance='other')
        with self.assertRaises(Conflict):
            self.helper.before_capture(record, 0)
        self.runtime.store.update_job(record['cameraJobId'], ownerInstance=self.runtime.session)
        self.runtime.store.active_camera = None
        with self.assertRaises(Conflict):
            self.helper.before_capture(record, 0)
        self.assertEqual(self.commands('point'), [])

    def test_owns_requires_private_credential_and_matching_active_binding(self):
        record = self.start()
        self.assertTrue(self.helper.owns(record['id']))
        self.assertFalse(CameraCollections(self.runtime).owns(record['id']))
        self.runtime.store.update_job(record['cameraJobId'], missionId='other')
        self.assertFalse(self.helper.owns(record['id']))
        self.runtime.store.update_job(record['cameraJobId'], missionId=record['id'])
        self.helper.after_collection(record['id'])
        self.assertFalse(self.helper.owns(record['id']))

    def test_capture_validates_both_poses_and_preserves_timing_limit(self):
        record, receipt = self.point()
        packet = self.packet()
        original = copy.deepcopy(packet)
        packet['orientation'] = dict(w=-1., x=0., y=0., z=0.)
        verified = self.helper.validate_capture(record, packet, receipt)
        self.assertTrue(verified['groundedBeforeAndAfter'])
        self.assertTrue(verified['bodyEnvelopeChecks']['bodyEstimateBefore']['poseCheck']['matches'])
        self.assertFalse(verified['bodyReadsSynchronizedWithImage'])
        self.assertNotIn('inspection_complete', verified)
        self.assertEqual(packet['bodyEstimateBefore'], original['bodyEstimateBefore'])

    def test_capture_rejects_pose_orientation_time_and_grounding_mismatches(self):
        record, receipt = self.point()
        changes = [dict(pose=dict(x=.031, y=0, z=0)),
            dict(depthPose=dict(x=0, y=.031, z=0)),
            dict(orientation=dict(w=0., x=1., y=0., z=0.)),
            dict(depthOrientation=dict(w=0., x=0., y=0., z=0.)),
            dict(sensorTimestampNs='99'), dict(depthTimestampNs='99'),
            dict(sensorTimestampNs=True), dict(depthTimestampNs='NaN'),
            dict(landedState=1), dict(landedState=False),
            dict(bodyEstimateBefore=dict(available=False)),
            dict(bodyEstimateAfter=dict(available=True, landedState=1, sensorTimestampNs='101')),
            dict(bodyEstimateBefore=dict(available=True, landedState=0, sensorTimestampNs='99'))]
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.helper.validate_capture(record, dict(self.packet(), **change), receipt)

    def test_capture_rejects_stale_view_receipt_and_changed_executor_state(self):
        record, receipt = self.point()
        for change in (dict(cameraJobId='other'), dict(viewIndex=1),
                       dict(pointedSensorTimestampNs='99')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.helper.validate_capture(record, self.packet(), dict(receipt, **change))
        self.runtime.store.update_job(record['cameraJobId'], state='restoring')
        with self.assertRaises(ValueError):
            self.helper.validate_capture(record, self.packet(), receipt)

    def test_capture_rejects_bracketing_body_drift_speed_or_invalid_coordinates(self):
        record, receipt = self.point()
        changes = [dict(pose=dict(x=.031, y=0., z=0.)),
            dict(orientation=dict(w=0., x=1., y=0., z=0.)),
            dict(linearVelocity=dict(x=.051, y=0., z=0.)),
            dict(linearVelocity=dict(x=True, y=0., z=0.)),
            dict(linearVelocity=dict(x=math.nan, y=0., z=0.)),
            dict(linearVelocity=None), dict(source='simGetVehiclePose'), dict(frame='enu')]
        for key in ('bodyEstimateBefore', 'bodyEstimateAfter'):
            for change in changes:
                packet = self.packet()
                packet[key].update(change)
                with self.subTest(key=key, change=change), self.assertRaises(ValueError):
                    self.helper.validate_capture(record, packet, receipt)

    def test_restoration_runs_after_runtime_closes_and_repeated_finish_is_idempotent(self):
        record, receipt = self.point()
        self.runtime.closed.set()
        result = self.helper.after_collection(record['id'])
        self.assertEqual(result, self.helper.after_collection(record['id']))
        self.assertEqual(len(self.commands('restore')), 1)
        self.assertIsNone(self.runtime.store.active_camera_job())
        self.assertEqual(self.helper._credentials, {})
        self.assertEqual(self.helper._heartbeats, {})

    def test_heartbeat_remains_alive_until_restore_is_verified(self):
        record = self.start()
        restoring = threading.Event()
        self.runtime.on_restore = lambda jid: (self.runtime.store.update_job(jid, state='restoring'),
                                               restoring.set())
        self.helper.WAIT_SECONDS = 1
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.helper.after_collection, record['id'])
            self.assertTrue(restoring.wait(.5))
            before = sum(route == 'camera/heartbeat' for route, _ in self.runtime.requests)
            deadline = time.monotonic() + .5
            while time.monotonic() < deadline:
                after = sum(route == 'camera/heartbeat' for route, _ in self.runtime.requests)
                if after > before:
                    break
                time.sleep(.002)
            self.assertGreater(after, before)
            self.runtime.store.complete(record['cameraJobId'])
            self.assertTrue(future.result(timeout=1)['restoreVerified'])

    def test_concurrent_finish_issues_only_one_restore(self):
        record = self.start()
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(self.helper.after_collection, [record['id']] * 4))
        self.assertTrue(all(item['restoreVerified'] for item in results))
        self.assertEqual(len(self.commands('restore')), 1)

    def test_lost_restore_http_response_is_resolved_only_by_persisted_verification(self):
        record = self.start()
        self.runtime.restore_mode = 'completed_http_error'
        self.assertTrue(self.helper.after_collection(record['id'])['restoreVerified'])
        self.assertEqual(len(self.commands('restore')), 1)

    def test_restore_failure_retains_reservation_and_drops_private_credentials(self):
        for state in ('restoring', 'quarantined'):
            with self.subTest(state=state):
                rt = FakeRuntime()
                helper = CameraCollections(rt)
                helper.WAIT_SECONDS = .01
                helper.POLL_SECONDS = .001
                record = helper.start()['mission']
                rt.restore_mode = state
                with self.assertRaises((TimeoutError, Conflict)):
                    helper.after_collection(record['id'])
                self.assertEqual(rt.store.active_camera_job(), record['cameraJobId'])
                self.assertEqual(helper._credentials, {})
                self.assertEqual(helper._heartbeats, {})
                self.assertEqual(len([1 for route, data in rt.requests
                    if route == 'camera/command' and data['command'] == 'restore']), 1)

    def test_credentials_never_appear_in_mission_job_events_or_receipts(self):
        record, receipt = self.point()
        validation = self.helper.validate_capture(record, self.packet(), receipt)
        restored = self.helper.after_collection(record['id'])
        public = json.dumps([record, receipt, validation, restored,
            self.runtime.store.jobs, self.runtime.store.events])
        self.assertNotIn('private-synthetic-token', public)
        self.assertNotIn('"token"', public)

    def test_non_camera_mission_hooks_are_noops(self):
        record = self.runtime.create(dict(parser='offline'))
        self.assertIsNone(self.helper.before_capture(record, 0))
        self.assertIsNone(self.helper.validate_capture(record, {}, None))
        self.assertIsNone(self.helper.after_collection(record['id']))
        self.assertEqual(self.runtime.requests, [])


class StoredExecutor:
    """Synthetic executor boundary using real SQLite state, never an RPC client."""
    def __init__(self, runtime):
        self.runtime = runtime
        self.pointed = threading.Event()
        self.hold_point = False
        self.commands = []

    def request(self, route, payload):
        jid = payload['cameraJobId']
        store = self.runtime.store
        if route == 'camera/begin':
            store.camera_job_change(jid, state='waiting', bodyOrigin=copy.deepcopy(POSE))
            return dict(cameraJobId=jid, token='private-sqlite-fixture-token')
        if payload.get('token') != 'private-sqlite-fixture-token':
            raise Conflict('wrong token')
        if route == 'camera/heartbeat':
            return dict(accepted=True)
        if route != 'camera/command':
            raise AssertionError(route)
        self.commands.append(copy.deepcopy(payload))
        if payload['command'] == 'restore':
            store.camera_job_change(jid, active=False, state='completed', restoreVerified=True)
        else:
            index = payload['index']
            target = store.camera_job(jid)['plan'][index]
            camera = orientation_for_world_angles(POSE, target['yawDegrees'],
                target['pitchDegrees'], POSE['pose'])
            store.camera_job_change(jid, state='pointing' if self.hold_point else 'pointed',
                viewIndex=index, pointingVerified=not self.hold_point,
                verifiedCameraPose=camera, pointedSensorTimestampNs=str(100 + index))
            self.pointed.set()
        return dict(accepted=True)


class CameraCollectionRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(__file__).resolve().parents[1]
        self.runtime = Runtime(root, self.tmp.name, capture=self.capture)
        self.executor = StoredExecutor(self.runtime)
        self.runtime.executor_request = self.executor.request
        self.runtime.executor_status = lambda: copy.deepcopy(FakeRuntime().health)
        self.captured = []
        self.packet_changes = {}
        self.capture_gate = None
        self.capture_entered = threading.Event()

    def tearDown(self):
        if self.capture_gate:
            self.capture_gate.set()
        self.runtime.close()
        for mid in list(self.runtime.camera_collections._heartbeats):
            self.runtime.camera_collections._stop_heartbeat(mid)
        self.tmp.cleanup()

    def capture(self, record):
        self.capture_entered.set()
        if self.capture_gate and not self.captured:
            self.capture_gate.wait(2)
        job = self.runtime.store.camera_job(record['cameraJobId'])
        camera = job['verifiedCameraPose']
        stamp = str(int(job['pointedSensorTimestampNs']) + 1)
        body = dict(copy.deepcopy(POSE), available=True, landedState=0, sensorTimestampNs=stamp,
                    source='getMultirotorState.kinematics_estimated', frame='airsim_ned',
                    linearVelocity=dict(x=0., y=0., z=0.),
                    synchronizedWithImage=False)
        packet = dict(capture_context(record), **copy.deepcopy(camera),
            observationId='synthetic-obs-' + str(job['viewIndex']),
            depthPose=copy.deepcopy(camera['pose']),
            depthOrientation=copy.deepcopy(camera['orientation']),
            receivedMonotonicNs=time.monotonic_ns(), clockSessionId=self.runtime.session,
            sensorTimestampNs=stamp, depthTimestampNs=stamp, landedState=0,
            bodyEstimateBefore=copy.deepcopy(body), bodyEstimateAfter=copy.deepcopy(body),
            sourceMode='synthetic_test')
        packet.update(self.packet_changes)
        self.captured.append(copy.deepcopy(packet))
        return packet

    def finished(self, mid):
        worker = self.runtime.threads[mid]
        worker.join(timeout=4)
        self.assertFalse(worker.is_alive(), 'Synthetic camera collection did not settle')
        return self.runtime.store.get(mid)

    def test_actual_runtime_collects_three_distinct_verified_views_then_restores(self):
        started = self.runtime.camera_collections.start()
        mission = self.finished(started['mission']['id'])
        job = self.runtime.store.camera_job(mission['cameraJobId'])
        self.assertEqual(mission['state'], 'unconfirmed')
        self.assertEqual(mission['observationCount'], 3)
        self.assertEqual(mission['usage']['sensorFrameRequests'], 3)
        self.assertEqual(mission['usage']['acceptedObservations'], 3)
        self.assertEqual(mission['usage']['llmRequests'], 0)
        self.assertEqual(mission['result']['mission_success'], 'unknown')
        self.assertEqual(job['state'], 'completed')
        self.assertTrue(job['restoreVerified'])
        self.assertIsNone(self.runtime.store.active())
        self.assertIsNone(self.runtime.store.active_camera_job())
        self.assertEqual([c['index'] for c in self.executor.commands if c['command'] == 'point'], [0, 1, 2])
        self.assertEqual(len({json.dumps(p['orientation'], sort_keys=True) for p in self.captured}), 3)
        events = self.runtime.store.events(mission['id'])
        restored = next(e['seq'] for e in events if e['eventType'] == 'camera_state_changed'
                        and e['payload']['state'] == 'completed')
        reconciled = next(e['seq'] for e in events if e['eventType'] == 'resource_usage_reconciled')
        self.assertLess(restored, reconciled)
        self.assertNotIn('private-sqlite-fixture-token', json.dumps(events))

    def test_actual_runtime_rejects_ungrounded_frame_but_accounts_and_restores(self):
        self.packet_changes = dict(landedState=1)
        mission = self.finished(self.runtime.camera_collections.start()['mission']['id'])
        self.assertEqual(mission['state'], 'failed')
        self.assertEqual(mission['observationCount'], 0)
        self.assertEqual(mission['usage']['sensorFrameRequests'], 1)
        self.assertEqual(mission['usage']['sensorFramesPersisted'], 1)
        self.assertEqual(mission['usage']['discardedObservations'], 1)
        self.assertTrue(self.runtime.store.camera_job(mission['cameraJobId'])['restoreVerified'])
        self.assertIsNone(self.runtime.store.active())

    def test_actual_runtime_abort_during_point_never_charges_sensor_capture(self):
        self.executor.hold_point = True
        mission = self.runtime.camera_collections.start()['mission']
        self.assertTrue(self.executor.pointed.wait(1))
        self.runtime.command(mission['id'], dict(command='abort'))
        mission = self.finished(mission['id'])
        self.assertEqual(mission['state'], 'aborted')
        self.assertEqual(mission['usage']['sensorFrameRequests'], 0)
        self.assertEqual(self.captured, [])
        self.assertTrue(self.runtime.store.camera_job(mission['cameraJobId'])['restoreVerified'])
        self.assertIsNone(self.runtime.store.active())

    def test_actual_runtime_pause_discards_frame_and_preserves_three_request_limit(self):
        self.capture_gate = threading.Event()
        mission = self.runtime.camera_collections.start()['mission']
        self.assertTrue(self.capture_entered.wait(1))
        self.runtime.command(mission['id'], dict(command='pause'))
        self.capture_gate.set()
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            if self.runtime.store.get(mission['id'])['usage']['discardedObservations'] == 1:
                break
            time.sleep(.005)
        self.runtime.command(mission['id'], dict(command='resume'))
        mission = self.finished(mission['id'])
        self.assertEqual(mission['state'], 'unconfirmed')
        self.assertEqual(mission['usage']['sensorFrameRequests'], 3)
        self.assertEqual(mission['usage']['discardedObservations'], 1)
        self.assertEqual(mission['observationCount'], 2)
        self.assertEqual([c['index'] for c in self.executor.commands if c['command'] == 'point'], [0, 1, 2])
        self.assertTrue(self.runtime.store.camera_job(mission['cameraJobId'])['restoreVerified'])


if __name__ == '__main__':
    unittest.main()
