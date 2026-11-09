"""Adapter boundary checks with fake client; never connects to AirSim."""
import copy
import hashlib
import json
import math
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from autms_runtime.flight_adapter import AirSimAdapter


def telemetry():
    return dict(landed=True, apiControl=False, speed=0., sensorTimestampNs='100',
        position=dict(x=0., y=0., z=1.6), orientation=dict(w=1., x=0., y=0., z=0.))


class CameraAdapterTests(unittest.TestCase):
    def setUp(self):
        self.before, self.after = telemetry(), telemetry()
        self.after['sensorTimestampNs'] = '101'
        self.settings = {'CameraDefaults': {}}
        self.client = SimpleNamespace(
            simGetCameraInfo=Mock(return_value=SimpleNamespace(fov=90., pose=SimpleNamespace(
                position=SimpleNamespace(x_val=.46, y_val=0., z_val=1.6),
                orientation=SimpleNamespace(w_val=1., x_val=0., y_val=0., z_val=0.)))),
            getSettingsString=Mock(side_effect=lambda: json.dumps(self.settings)),
            simSetCameraPose=Mock())
        self.adapter = AirSimAdapter.__new__(AirSimAdapter)
        self.adapter.client = self.client
        self.adapter.sample = Mock(side_effect=lambda: copy.deepcopy(
            self.before if self.adapter.sample.call_count == 1 else self.after))

    def test_snapshot_records_world_pose_body_pose_settings_hash_and_actual_timestamp(self):
        snapshot = self.adapter.camera_snapshot()
        self.assertEqual(snapshot['cameraPose']['pose'], dict(x=.46, y=0., z=1.6))
        self.assertEqual(snapshot['bodyPose']['pose'], self.after['position'])
        self.assertEqual(snapshot['sensorTimestampNs'], '101')
        self.assertEqual(snapshot['fovDegrees'], 90.)
        self.assertEqual(snapshot['settingsSha256'], hashlib.sha256(json.dumps(self.settings).encode()).hexdigest())
        self.client.simGetCameraInfo.assert_called_once_with('0', vehicle_name='')
        self.client.simSetCameraPose.assert_not_called()

    def test_snapshot_rejects_airborne_controlled_moving_or_body_drift(self):
        for changes in (dict(landed=False), dict(apiControl=True), dict(speed=.1),
                        dict(position=dict(x=.1, y=0., z=1.6))):
            with self.subTest(changes=changes):
                self.adapter.sample.reset_mock()
                self.after = dict(telemetry(), **changes)
                with self.assertRaises(ValueError):
                    self.adapter.camera_snapshot()
        self.client.simSetCameraPose.assert_not_called()

    def test_snapshot_rejects_default_or_vehicle_stabilized_gimbal(self):
        cases = [dict(CameraDefaults=dict(Gimbal=dict(Stabilization=1))),
                 dict(Vehicles=dict(drone=dict(Cameras={'0': dict(Gimbal=dict(Stabilization=.5))}))) ]
        for settings in cases:
            with self.subTest(settings=settings):
                self.adapter.sample.reset_mock()
                self.settings = settings
                with self.assertRaisesRegex(ValueError, 'Gimbal stabilization'):
                    self.adapter.camera_snapshot()

    def test_relative_camera_write_preserves_vector_and_xyzw_api_order(self):
        class Vector:
            def __init__(self, *args): self.values = args
        class Quaternion(Vector):
            pass
        class Pose:
            def __init__(self, position, orientation):
                self.position, self.orientation = position, orientation
        fake_airsim = SimpleNamespace(Vector3r=Vector, Quaternionr=Quaternion, Pose=Pose)
        sine, cosine = math.sin(math.pi/8), math.cos(math.pi/8)
        relative = dict(pose=dict(x=.46, y=.02, z=-.01),
            orientation=dict(w=cosine, x=0., y=0., z=sine))
        with patch.dict(sys.modules, airsim=fake_airsim):
            self.assertEqual(self.adapter.set_camera_pose(relative), {'rpcReturned': True})
        args, kwargs = self.client.simSetCameraPose.call_args
        self.assertEqual(args[0], '0')
        self.assertEqual(kwargs, {'vehicle_name': ''})
        self.assertEqual(args[1].position.values, (.46, .02, -.01))
        self.assertEqual(args[1].orientation.values, (0., 0., sine, cosine))
        self.adapter.sample.assert_not_called()
        self.client.simGetCameraInfo.assert_not_called()
        self.client.getSettingsString.assert_not_called()


if __name__ == '__main__':
    unittest.main()
