"""Camera RPC boundary tests with synthetic clients; never connects to AirSim."""
import copy
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from autms_runtime.camera_collection import PLAN
from autms_runtime.engine import Runtime
from autms_runtime.flight_adapter import AirSimAdapter
from autms_runtime.store import Conflict


def vector(x=0., y=0., z=0.):
    return NS(x_val=x, y_val=y, z_val=z)


def quaternion(x=0., y=0., z=0., w=1.):
    return NS(x_val=x, y_val=y, z_val=z, w_val=w)


class SyntheticClient:
    def __init__(self):
        self.api = False
        self.states = 0
        self.shift_after = False
        self.settings = {'CameraDefaults': {}}
        self.writes = []

    def getMultirotorState(self):
        self.states += 1
        position = vector(x=.1 if self.shift_after and self.states > 1 else 0.)
        return NS(timestamp=self.states, landed_state=0,
                  kinematics_estimated=NS(position=position, linear_velocity=vector(),
                                          orientation=quaternion()))

    def simGetCollisionInfo(self):
        return NS(time_stamp=0, has_collided=False)

    def isApiControlEnabled(self):
        return self.api

    def simGetCameraInfo(self, camera, vehicle_name):
        return NS(pose=NS(position=vector(.46, 0., 0.), orientation=quaternion()), fov=90.)

    def getSettingsString(self):
        return json.dumps(self.settings)

    def simSetCameraPose(self, camera, pose, vehicle_name):
        self.writes.append((camera, pose, vehicle_name))


class CameraAdapterBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.adapter = AirSimAdapter.__new__(AirSimAdapter)
        self.client = SyntheticClient()
        self.adapter.client = self.client

    def test_snapshot_retains_world_pose_and_bracket_timestamp(self):
        packet = self.adapter.camera_snapshot()
        self.assertEqual(packet['bodyPose']['pose'], dict(x=0., y=0., z=0.))
        self.assertEqual(packet['cameraPose']['pose'], dict(x=.46, y=0., z=0.))
        self.assertEqual(packet['sensorTimestampNs'], '2')
        self.assertEqual(len(packet['settingsSha256']), 64)
        self.assertEqual(self.client.writes, [])

    def test_snapshot_rejects_body_motion_between_reads(self):
        self.client.shift_after = True
        with self.assertRaises(ValueError):
            self.adapter.camera_snapshot()
        self.assertEqual(self.client.writes, [])

    def test_snapshot_rejects_flight_control_and_stabilized_gimbal(self):
        self.client.api = True
        with self.assertRaises(ValueError):
            self.adapter.camera_snapshot()
        self.client.api = False
        self.client.settings = {'Vehicles': {'drone': {'Cameras': {
            '0': {'Gimbal': {'Stabilization': 1}}}}}}
        with self.assertRaises(ValueError):
            self.adapter.camera_snapshot()
        self.assertEqual(self.client.writes, [])

    def test_relative_pose_maps_wxyz_to_airsim_xyzw_without_vehicle_mutation(self):
        fake_module = NS(Vector3r=vector, Quaternionr=quaternion,
                         Pose=lambda position, orientation: NS(position=position, orientation=orientation))
        pose = dict(pose=dict(x=.46, y=.02, z=-.01),
                    orientation=dict(w=.5, x=.5, y=-.5, z=.5))
        original = copy.deepcopy(pose)
        with patch.dict(sys.modules, airsim=fake_module):
            self.assertEqual(self.adapter.set_camera_pose(pose), dict(rpcReturned=True))
        camera, actual, vehicle = self.client.writes[0]
        self.assertEqual((camera, vehicle), ('0', ''))
        self.assertEqual(actual.position.x_val, .46)
        self.assertEqual((actual.orientation.w_val, actual.orientation.x_val,
                          actual.orientation.y_val, actual.orientation.z_val), (.5, .5, -.5, .5))
        self.assertEqual(pose, original)


class CameraReservationIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runtime = Runtime(Path(__file__).resolve().parents[1], self.tmp.name,
                               capture=lambda record: {})

    def tearDown(self):
        self.runtime.close()
        self.tmp.cleanup()

    def create(self):
        return self.runtime.create(dict(text='检查施工路口，不要降落', parser='offline',
            mode='shadow', runConfigId='city_local_geometry_shadow_v1'))

    def test_active_camera_reservation_excludes_other_tasks_and_flight_diagnostics(self):
        owner = self.create()
        self.runtime.store.reserve_camera(self.runtime.session, owner['id'], list(PLAN))
        other = self.create()
        with self.assertRaises(Conflict):
            self.runtime.start(other['id'])
        with self.assertRaises(Conflict):
            self.runtime.store.reserve_diagnostic(self.runtime.session)
        self.assertIsNone(self.runtime.store.active())
        self.assertEqual(self.runtime.store.get(other['id'])['state'], 'draft')

    def test_bound_camera_mission_cannot_start_without_private_execution_lease(self):
        mission = self.create()
        job = self.runtime.store.reserve_camera(self.runtime.session, mission['id'], list(PLAN))
        self.runtime.store.change(mission['id'], 'camera_collection_reserved', cameraJobId=job['id'])
        with self.assertRaises(Conflict):
            self.runtime.start(mission['id'])
        self.assertIsNone(self.runtime.store.active())
        self.assertEqual(self.runtime.store.get(mission['id'])['state'], 'draft')

    def test_runtime_restart_retains_capture_slot_until_camera_restoration_is_verified(self):
        mission = self.create()
        job = self.runtime.store.reserve_camera(self.runtime.session, mission['id'], list(PLAN))
        self.runtime.store.change(mission['id'], 'camera_collection_reserved', cameraJobId=job['id'])
        self.runtime.store.start(mission['id'])
        self.runtime.store.change(mission['id'], 'capture_worker_stopped',
            captureLifecycle=dict(protocolVersion='1.0', state='exited', exitConfirmed=True))
        # No worker was launched. Dropping only the runtime lock models a service
        # dying with a persisted camera reservation, without replaying any command.
        self.runtime.closed.set()
        self.runtime.root_lock.close()
        self.runtime = Runtime(Path(__file__).resolve().parents[1], self.tmp.name,
                               capture=lambda record: {})
        mid = mission['id']
        record = self.runtime.store.get(mid)
        self.assertEqual(record['state'], 'interrupted')
        self.assertEqual(record['usageRecovery']['state'], 'blocked')
        self.assertIn('camera_original_pose_unverified', record['usageRecovery']['reasons'])
        self.assertEqual(self.runtime.store.active(), mid)
        events_before = len(self.runtime.store.events(mid))
        self.runtime.reconcile_capture(mid)
        self.assertEqual(len(self.runtime.store.events(mid)), events_before)
        self.assertEqual(self.runtime.store.active(), mid)
        self.runtime.store.camera_job_change(job['id'], active=False, state='completed', restoreVerified=True)
        self.assertEqual(self.runtime.reconcile_capture(mid)['usageRecovery']['state'], 'reconciled')
        self.assertIsNone(self.runtime.store.active())

    def test_restore_failure_is_reported_separately_from_confirmed_capture_exit(self):
        mission = self.create()
        mid = mission['id']
        job = self.runtime.store.reserve_camera(self.runtime.session, mid, list(PLAN))
        self.runtime.store.change(mid, 'camera_collection_reserved', cameraJobId=job['id'])
        self.runtime.store.start(mid)
        with patch.object(self.runtime.camera_collections, 'before_capture', return_value=None), \
                patch.object(self.runtime.camera_collections, 'after_collection', side_effect=Conflict('restore uncertain')), \
                patch.object(self.runtime, 'capture', side_effect=OSError('synthetic capture error')):
            self.runtime._run(mid)
        record = self.runtime.store.get(mid)
        events = self.runtime.store.events(mid)
        kinds = [event['eventType'] for event in events]
        self.assertTrue(record['captureLifecycle']['exitConfirmed'])
        self.assertIn('camera_restoration_unconfirmed', kinds)
        self.assertNotIn('capture_worker_exit_unconfirmed', kinds)
        self.assertEqual(record['usageRecovery']['state'], 'blocked')
        self.assertEqual(self.runtime.store.active(), mid)


if __name__ == '__main__':
    unittest.main()
