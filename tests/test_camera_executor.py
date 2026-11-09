"""Camera executor fixtures never connect to AirSim or invoke flight APIs."""

import copy
import json
from pathlib import Path
import tempfile
import unittest

from autms_runtime.camera_executor import CameraExecutor
from autms_runtime.camera_geometry import (compare_poses, orientation_for_world_angles,
                                          relative_to_world)
from autms_runtime.store import Conflict


IDENTITY = dict(pose=dict(x=0., y=0., z=0.), orientation=dict(w=1., x=0., y=0., z=0.))


class Clock:
    def __init__(self):
        self.value = 100.

    def __call__(self):
        return self.value

    def advance(self, seconds=.1):
        self.value += seconds


class CameraStore:
    def __init__(self, folder):
        self.root = Path(folder)
        self.active = 'camera-' + 'a' * 32
        self.record = dict(id=self.active, missionId='mission-' + 'b' * 32,
                           ownerInstance='runtime-owner', state='reserved', cameraWrites=0,
                           recoveryAttempts=0, restoreVerified=False,
                           plan=[dict(yawDegrees=yaw, pitchDegrees=pitch)
                                 for yaw, pitch in ((-80, -25), (0, -35), (70, -45))],
                           flightControlApplied=False, controlScope='ground_camera_only')
        self.events = []

    def active_camera_job(self):
        return self.active

    def camera_job(self, jobid):
        if jobid != self.record['id']:
            raise KeyError(jobid)
        return copy.deepcopy(self.record)

    def camera_job_change(self, jobid, active=True, event=None, **fields):
        if jobid != self.record['id']:
            raise KeyError(jobid)
        self.record.update(copy.deepcopy(fields))
        self.active = jobid if active else None
        self.events.append(dict(kind=event, record=copy.deepcopy(self.record)))
        return copy.deepcopy(self.record)


class CameraAdapter:
    def __init__(self):
        self.body = copy.deepcopy(IDENTITY)
        self.body['pose'] = dict(x=10., y=20., z=-.1)
        # Full attitude compensation is tested with body yaw=50, pitch=17.
        self.body['orientation'] = orientation_for_world_angles(IDENTITY, 50, 17, IDENTITY['pose'])['orientation']
        self.relative = copy.deepcopy(IDENTITY)
        self.relative['pose'] = dict(x=.46, y=.02, z=-.01)
        self.mount_parent=copy.deepcopy(IDENTITY)
        self.original = relative_to_world(self.body, self.relative)
        self.settings = 'c' * 64
        self.timestamp = 1000
        self.attempts = []
        self.flight_calls = []
        self.fail_write = False
        self.invalid_camera = False
        self.snapshot_calls = 0
        self.landed = True
        self.api_control = False
        self.speed = 0.
        self.freeze_timestamp = False
        self.ignore_writes = False

    def _stamp(self):
        if not self.freeze_timestamp:
            self.timestamp += 1
        return str(self.timestamp)

    def sample(self):
        return dict(landed=self.landed, apiControl=self.api_control, speed=self.speed,
                    position=copy.deepcopy(self.body['pose']),
                    orientation=copy.deepcopy(self.body['orientation']), sensorTimestampNs=self._stamp())

    def camera_snapshot(self):
        self.snapshot_calls += 1
        camera = relative_to_world(relative_to_world(self.body,self.mount_parent), self.relative)
        if self.invalid_camera:
            camera['orientation']['w'] = float('nan')
        return dict(bodyPose=copy.deepcopy(self.body), cameraPose=camera,
                    settingsSha256=self.settings, fovDegrees=90., sensorTimestampNs=self._stamp(),
                    mountParent=copy.deepcopy(self.mount_parent))

    def set_camera_pose(self, relative):
        self.attempts.append(copy.deepcopy(relative))
        if not self.ignore_writes:
            self.relative = copy.deepcopy(relative)
        if self.fail_write:
            raise RuntimeError('synthetic RPC timeout after possible mutation')
        return dict(rpcReturned=True)

    def __getattr__(self, name):
        if name in ('enable', 'takeoff', 'climb', 'land', 'stop', 'hover', 'disarm',
                    'enableApiControl', 'simSetVehiclePose'):
            self.flight_calls.append(name)
            raise AssertionError('Camera executor attempted flight action: ' + name)
        raise AttributeError(name)


class CameraExecutorTests(unittest.TestCase):
    def test_builtin_child_parent_offset_is_not_written_twice(self):
        self.adapter.mount_parent['pose']=dict(x=.46,y=0.,z=0.)
        self.adapter.relative=copy.deepcopy(IDENTITY)
        original=relative_to_world(relative_to_world(self.adapter.body,self.adapter.mount_parent),self.adapter.relative)
        self.tick()
        self.assertAlmostEqual(self.executor.current['originalRelative']['pose']['x'],.46)
        self.assertAlmostEqual(self.executor.current['originalCommand']['pose']['x'],0)
        for index in range(3): self.point(index)
        self.command('restore'); self.tick(4)
        self.assertTrue(self.store.record['restoreVerified'])
        self.assertTrue(compare_poses(original,self.store.record['restoredCameraPose'])['matches'])
        self.assertEqual(len(self.adapter.attempts),4)
        for command in self.adapter.attempts:
            self.assertAlmostEqual(command['pose']['x'],0)

    def test_explicit_legacy_frame_recovery_infers_parent_from_confirmed_command(self):
        self.adapter.relative['pose']=dict(x=.46,y=0.,z=0.)
        self.tick()
        self.executor.current.update(originalCommand=None,mountParent=None)
        self.executor.current.update(cameraWrites=2,normalCameraWrites=2,
            lastSubmittedRelativePose=copy.deepcopy(self.adapter.relative),lastCameraReceipt=dict(rpcReturned=True))
        self.adapter.mount_parent['pose']=dict(x=.46,y=0.,z=0.)
        self.executor._quarantine('legacy command parent mismatch')
        self.executor.recover(); self.tick(4)
        self.assertTrue(self.store.record['restoreVerified'])
        self.assertAlmostEqual(self.store.record['originalCommand']['pose']['x'],0)
        self.assertEqual(len(self.adapter.attempts),1)
        self.assertEqual(self.store.record['cameraWrites'],3)
        self.assertTrue(any(e['kind']=='camera_mount_frame_recovered' for e in self.store.events))

    def test_legacy_mount_inference_must_match_registered_parent_before_any_write(self):
        self.tick()
        self.executor.current.update(originalCommand=None,mountParent=None)
        self.executor.current.update(cameraWrites=2,lastSubmittedRelativePose=copy.deepcopy(IDENTITY),
            lastCameraReceipt=dict(rpcReturned=True))
        self.executor._quarantine('legacy mismatch')
        self.executor.recover(); self.tick()
        self.assertEqual(self.store.record['state'],'quarantined')
        self.assertEqual(self.adapter.attempts,[])
        self.assertEqual(self.store.active,self.jobid)

    def test_explicit_recovery_clears_unaccepted_reservation_without_camera_write(self):
        self.executor.current=self.executor.lease=None
        self.store.record['state']='reserved'
        accepted=self.executor.recover()
        self.assertEqual(accepted['cameraJobId'],self.jobid)
        self.executor.tick(self.adapter.sample(),self.adapter)
        self.assertEqual(self.store.record['state'],'cancelled')
        self.assertTrue(self.store.record['restoreVerified'])
        self.assertTrue(self.store.record['noCameraMutationVerified'])
        self.assertIsNone(self.store.active)
        self.assertEqual(self.adapter.attempts,[])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = CameraStore(self.temp.name)
        self.clock = Clock()
        self.adapter = CameraAdapter()
        self.jobid = self.store.active
        self.store.active = None
        self.executor = CameraExecutor(self.store, 'executor-one', self.clock)
        self.store.active = self.jobid
        self.credentials = self.executor.begin(self.jobid, 'runtime-owner')
        self.token = self.credentials['token']

    def tick(self, count=1, step=.1):
        for _ in range(count):
            self.clock.advance(step)
            self.executor.tick(self.adapter.sample(), self.adapter)

    def command(self, command, index=None):
        return self.executor.command(self.jobid, self.token, 'runtime-owner', command, index)

    def point(self, index):
        self.command('point', index)
        self.tick(4)
        self.assertEqual(self.executor.current['state'], 'pointed')

    def test_three_fixed_views_and_restore_require_three_fresh_matches(self):
        self.tick()
        original_relative = copy.deepcopy(self.executor.current['originalRelative'])
        self.assertAlmostEqual(original_relative['pose']['x'], .46)
        for index in range(3):
            self.command('point', index)
            self.assertEqual(len(self.adapter.attempts), index)
            self.tick()
            self.assertEqual(len(self.adapter.attempts), index + 1)
            self.tick(2)
            self.assertEqual(self.executor.current['state'], 'pointing')
            self.assertFalse(self.executor.current['pointingVerified'])
            self.tick()
            current = self.executor.current
            self.assertEqual(current['state'], 'pointed')
            self.assertTrue(current['pointingVerified'])
            self.assertEqual(current['viewIndex'], index)
            self.assertTrue(current['pointedSensorTimestampNs'].isdigit())
            self.assertTrue(compare_poses(current['expectedCameraPose'], current['verifiedCameraPose'])['matches'])
            self.assertTrue(self.executor.marker.exists())
        self.command('restore')
        self.assertEqual(len(self.adapter.attempts), 3)
        self.tick(4)
        self.assertIsNone(self.executor.current)
        self.assertIsNone(self.store.active)
        self.assertTrue(self.store.record['restoreVerified'])
        self.assertEqual(self.store.record['state'], 'completed')
        self.assertEqual(self.store.record['cameraWrites'], 4)
        self.assertTrue(compare_poses(self.adapter.original,
                                     relative_to_world(self.adapter.body, self.adapter.relative))['matches'])
        self.assertFalse(self.executor.marker.exists())
        self.assertFalse(self.adapter.flight_calls)
        self.assertNotIn(self.token, json.dumps(self.store.events))
        self.assertNotIn(self.token, json.dumps(self.executor.status()))
        submitted = [event for event in self.store.events if event['kind'] == 'camera_point_submitted']
        self.assertEqual(len(submitted), 3)
        self.assertTrue(all(event['record']['originalRelative'] for event in submitted))

    def test_point_is_sequential_and_idempotent_without_duplicate_rpc(self):
        self.tick()
        with self.assertRaises(Conflict):
            self.command('point', 1)
        for invalid in (True, False, -1, 3, .5, '0'):
            with self.subTest(index=invalid), self.assertRaises(ValueError):
                self.command('point', invalid)
        self.command('point', 0)
        self.assertTrue(self.command('point', 0)['idempotent'])
        with self.assertRaises(Conflict):
            self.command('point', 1)
        self.tick(4)
        self.assertTrue(self.command('point', 0)['idempotent'])
        self.assertEqual(len(self.adapter.attempts), 1)
        with self.assertRaises(ValueError):
            self.command('set_pose')

    def test_expired_lease_restores_without_issuing_any_flight_command(self):
        self.tick()
        self.point(0)
        self.clock.advance(3.01)
        with self.assertRaises(Conflict):
            self.command('point', 1)
        with self.assertRaises(Conflict):
            self.executor.heartbeat(self.jobid, self.token, 'runtime-owner')
        self.tick()
        self.assertEqual(self.executor.current['state'], 'restoring')
        self.tick(3)
        self.assertIsNone(self.store.active)
        self.assertTrue(self.store.record['restoreVerified'])
        self.assertEqual(self.store.record['reason'], 'camera_heartbeat_lost')
        self.assertEqual(len(self.adapter.attempts), 2)
        self.assertFalse(self.adapter.flight_calls)

    def test_expired_lease_token_can_request_only_restore(self):
        self.tick()
        self.point(0)
        self.clock.advance(3.01)
        self.command('restore')
        self.tick(4)
        self.assertTrue(self.store.record['restoreVerified'])
        self.assertIsNone(self.store.active)

    def test_restart_is_quarantined_without_replay_until_explicit_recovery(self):
        self.tick()
        self.point(0)
        before = len(self.adapter.attempts)
        self.executor = CameraExecutor(self.store, 'executor-two', self.clock)
        self.assertEqual(self.executor.current['state'], 'quarantined')
        self.tick(4)
        self.assertEqual(len(self.adapter.attempts), before)
        with self.assertRaises(Conflict):
            self.executor.command(self.jobid, self.token, 'runtime-owner', 'restore')
        self.executor.recover()
        self.assertEqual(len(self.adapter.attempts), before)
        self.tick(4)
        self.assertIsNone(self.store.active)
        self.assertEqual(self.store.record['recoveryAttempts'], 1)
        self.assertTrue(self.store.record['restoreVerified'])

    def test_restart_before_first_write_cancels_without_camera_mutation(self):
        self.executor = CameraExecutor(self.store, 'executor-two', self.clock)
        self.executor.recover()
        self.tick()
        self.assertEqual(self.store.record['state'], 'cancelled')
        self.assertTrue(self.store.record['noCameraMutationVerified'])
        self.assertIsNone(self.store.active)
        self.assertFalse(self.adapter.attempts)

    def test_body_drift_quarantines_and_retains_lock_without_auto_restore(self):
        self.tick()
        self.point(0)
        self.adapter.body['pose']['x'] += .031
        self.tick()
        self.assertEqual(self.executor.current['state'], 'quarantined')
        self.assertEqual(self.store.active, self.jobid)
        self.assertTrue(self.executor.marker.exists())
        self.clock.advance(4)
        self.tick()
        self.assertEqual(len(self.adapter.attempts), 1)
        self.executor.recover()
        self.tick()
        self.assertEqual(self.executor.current['state'], 'quarantined')
        self.assertEqual(len(self.adapter.attempts), 1)
        self.assertFalse(self.adapter.flight_calls)

    def test_airborne_api_control_or_speed_change_never_calls_flight_api(self):
        for name, value in (('landed', False), ('api_control', True), ('speed', .051)):
            with self.subTest(name=name):
                setattr(self.adapter, name, value)
                self.tick()
                self.assertEqual(self.executor.current['state'], 'quarantined')
                self.assertEqual(self.store.active, self.jobid)
                self.assertFalse(self.adapter.attempts)
                self.assertFalse(self.adapter.flight_calls)
                setattr(self.adapter, name, True if name == 'landed' else (False if name == 'api_control' else 0.))
                self.executor.recover()
                self.tick()
                # Start another reservation for the next independent guard.
                self.store.active = self.jobid
                self.store.record.update(state='reserved', recoveryAttempts=0)
                # A fresh store with no active job avoids restart quarantine.
                self.store.active = None
                self.executor = CameraExecutor(self.store, 'executor-one', self.clock)
                self.store.active = self.jobid
                self.credentials = self.executor.begin(self.jobid, 'runtime-owner')
                self.token = self.credentials['token']

    def test_rpc_failure_keeps_uncertain_write_active_and_can_only_restore(self):
        self.tick()
        self.command('point', 0)
        self.adapter.fail_write = True
        self.tick()
        self.assertEqual(self.executor.current['state'], 'quarantined')
        self.assertEqual(self.store.record['cameraWrites'], 1)
        self.assertEqual(self.store.active, self.jobid)
        self.assertTrue(self.executor.marker.exists())
        with self.assertRaises(Conflict):
            self.command('point', 1)
        self.adapter.fail_write = False
        self.command('restore')
        self.tick(4)
        self.assertIsNone(self.store.active)
        self.assertTrue(self.store.record['restoreVerified'])
        self.assertEqual(self.store.record['recoveryAttempts'], 1)

    def test_recovery_attempts_and_write_failures_are_bounded(self):
        self.tick()
        self.command('point', 0)
        self.adapter.fail_write = True
        self.tick()
        for _ in range(2):
            self.executor.recover()
            self.tick()
            self.assertEqual(self.executor.current['state'], 'quarantined')
        with self.assertRaises(Conflict):
            self.executor.recover()
        self.assertEqual(len(self.adapter.attempts), 3)
        self.assertEqual(self.store.record['recoveryAttempts'], 2)
        self.assertEqual(self.store.active, self.jobid)

    def test_changed_settings_or_invalid_camera_quaternion_prevent_write(self):
        self.tick()
        self.command('point', 0)
        self.adapter.settings = 'd' * 64
        self.tick()
        self.assertEqual(self.executor.current['state'], 'quarantined')
        self.assertFalse(self.adapter.attempts)
        self.adapter.settings = 'c' * 64
        self.executor.recover()
        self.tick()
        self.assertIsNone(self.store.active)
        self.store.active = None
        self.store.record.update(state='reserved', recoveryAttempts=0)
        self.executor = CameraExecutor(self.store, 'executor-one', self.clock)
        self.store.active = self.jobid
        self.executor.begin(self.jobid, 'runtime-owner')
        self.adapter.invalid_camera = True
        self.tick()
        self.assertEqual(self.executor.current['state'], 'quarantined')
        self.assertFalse(self.adapter.attempts)

    def test_reversed_telemetry_does_not_count_as_stable_verification(self):
        self.tick()
        self.command('point', 0)
        self.tick()
        self.adapter.freeze_timestamp = True
        self.tick()
        self.tick()
        self.assertEqual(self.executor.current['state'], 'quarantined')
        self.assertEqual(self.store.active, self.jobid)
        self.assertEqual(len(self.adapter.attempts), 1)

    def test_pointing_timeout_quarantines_without_rpc_retries(self):
        self.tick()
        self.adapter.ignore_writes = True
        self.command('point', 0)
        self.tick()
        for _ in range(11):
            self.executor.heartbeat(self.jobid, self.token, 'runtime-owner')
            self.tick(step=1.)
            if self.executor.current['state'] == 'quarantined':
                break
        self.assertEqual(self.executor.current['state'], 'quarantined')
        self.assertEqual(len(self.adapter.attempts), 1)
        self.assertEqual(self.store.active, self.jobid)


if __name__ == '__main__':
    unittest.main()
