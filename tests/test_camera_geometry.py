"""Deterministic camera transforms; no AirSim client or simulator is needed."""

import copy
import math
import unittest

from autms_runtime.camera_geometry import (
    body_to_relative, compare_poses, normalize_orientation, normalize_pose,
    orientation_for_world_angles, quaternion_conjugate, quaternion_multiply,
    relative_to_world, rotate_vector, infer_mount_parent, camera_command_for_world,
)


def angles(yaw=0, pitch=0, roll=0):
    """Independent AirSim yaw-pitch-roll fixture in degrees, returned wxyz."""
    yaw, pitch, roll = (math.radians(value) / 2 for value in (yaw, pitch, roll))
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cr, sr = math.cos(roll), math.sin(roll)
    return dict(w=cy*cr*cp + sy*sr*sp, x=cy*sr*cp - sy*cr*sp,
                y=cy*cr*sp + sy*sr*cp, z=sy*cr*cp - cy*sr*sp)


def pose(x=0, y=0, z=0, yaw=0, pitch=0, roll=0):
    return dict(pose=dict(x=x, y=y, z=z), orientation=angles(yaw, pitch, roll))


class CameraGeometryTests(unittest.TestCase):
    def assertPoseEqual(self, expected, actual):
        result = compare_poses(expected, actual, 1e-10, 1e-10)
        self.assertTrue(result['matches'], result)

    def test_fifty_degree_body_yaw_rotates_mount_position_and_orientation(self):
        body = pose(10, -4, -80, yaw=50)
        mount = pose(.46, 0, 0, yaw=-50, pitch=-25)
        world = relative_to_world(body, mount)
        self.assertAlmostEqual(world['pose']['x'], 10 + .46 * math.cos(math.radians(50)))
        self.assertAlmostEqual(world['pose']['y'], -4 + .46 * math.sin(math.radians(50)))
        self.assertPoseEqual(pose(world['pose']['x'], world['pose']['y'], -80, pitch=-25), world)
        recovered = body_to_relative(body, world)
        self.assertPoseEqual(mount, recovered)
        self.assertAlmostEqual(recovered['pose']['x'], .46)

    def test_world_readback_cannot_be_used_as_relative_restore(self):
        body = pose(18, 7, -80, yaw=50)
        original = pose(.46, .03, -.02, yaw=-10, pitch=-5)
        readback = relative_to_world(body, original)
        self.assertFalse(compare_poses(readback, relative_to_world(body, readback))['matches'])
        recovered = body_to_relative(body, readback)
        self.assertPoseEqual(readback, relative_to_world(body, recovered))

    def test_default_child_mount_offset_is_not_added_twice(self):
        body = pose(0, 0, 1.6048, yaw=50)
        parent = pose(.46)
        original = relative_to_world(body, parent)
        wrong_api = body_to_relative(body, original)
        doubled = relative_to_world(relative_to_world(body, parent), wrong_api)
        self.assertAlmostEqual(compare_poses(original, doubled)['positionErrorMeters'], .46)
        inferred = infer_mount_parent(body, doubled, wrong_api)
        self.assertPoseEqual(parent, inferred)
        correct_api = camera_command_for_world(body, inferred, original)
        self.assertPoseEqual(pose(), correct_api)
        self.assertPoseEqual(original, relative_to_world(relative_to_world(body, inferred), correct_api))

    def test_infer_parent_with_nonzero_translation_rotation_and_api_offset(self):
        body = pose(9, -4, 1.6, yaw=50, pitch=7, roll=-12)
        parent = pose(.46, .08, -.03, yaw=13, pitch=-9, roll=5)
        command = pose(.12, -.04, .02, yaw=-80, pitch=60, roll=11)
        world = relative_to_world(relative_to_world(body, parent), command)
        self.assertPoseEqual(parent, infer_mount_parent(body, world, command))
        self.assertPoseEqual(command, camera_command_for_world(body, parent, world))

    def test_calibrated_parent_restores_original_world_pose_after_pointing(self):
        body = pose(2, 5, 1.6, yaw=50, pitch=12, roll=-4)
        parent = pose(.46, .02, -.01, yaw=17, pitch=-6, roll=8)
        original_command = pose(.01, -.02, .03, yaw=-7, pitch=4, roll=3)
        original_world = relative_to_world(relative_to_world(body, parent), original_command)
        desired = pose(**dict(zip(('x', 'y', 'z'), original_world['pose'].values())),
                       yaw=-130, pitch=80)
        look = camera_command_for_world(body, parent, desired)
        actual = relative_to_world(relative_to_world(body, parent), look)
        self.assertPoseEqual(desired, actual)
        inferred = infer_mount_parent(body, actual, look)
        restore = camera_command_for_world(body, inferred, original_world)
        self.assertPoseEqual(original_command, restore)
        self.assertPoseEqual(original_world, relative_to_world(relative_to_world(body, inferred), restore))

    def test_parent_transform_helpers_validate_inputs_and_do_not_alias(self):
        body, parent, command = pose(yaw=50), pose(.46, yaw=17), pose(.02, pitch=20)
        world = relative_to_world(relative_to_world(body, parent), command)
        originals = copy.deepcopy((body, parent, command, world))
        inferred = infer_mount_parent(body, world, command)
        restored = camera_command_for_world(body, inferred, world)
        self.assertEqual((body, parent, command, world), originals)
        inferred['pose']['x'] = 99
        restored['orientation']['w'] = 99
        self.assertEqual((body, parent, command, world), originals)
        for index in range(3):
            args = [body, world, command]
            args[index] = None
            with self.assertRaises(ValueError):
                infer_mount_parent(*args)
            args = [body, parent, world]
            args[index] = None
            with self.assertRaises(ValueError):
                camera_command_for_world(*args)

    def test_nonzero_roll_and_pitch_rotate_offset_with_known_axes(self):
        # Roll 90 maps body-right to world-down; pitch 30 then rotates down
        # toward north. Yaw 50 maps that north component toward east.
        body = pose(4, 8, -60, yaw=50, pitch=30, roll=90)
        mount = pose(0, .46, 0, yaw=-25, pitch=-15, roll=7)
        world = relative_to_world(body, mount)
        self.assertAlmostEqual(world['pose']['x'], 4 + .23 * math.cos(math.radians(50)))
        self.assertAlmostEqual(world['pose']['y'], 8 + .23 * math.sin(math.radians(50)))
        self.assertAlmostEqual(world['pose']['z'], -60 + .46 * math.cos(math.radians(30)))
        self.assertPoseEqual(mount, body_to_relative(body, world))

    def test_world_angles_cancel_full_body_rotation_and_keep_mount(self):
        body = pose(4, -5, -90, yaw=50, pitch=17, roll=-23)
        offset = dict(x=.46, y=.04, z=-.02)
        relative = orientation_for_world_angles(body, -80, -35, offset)
        world = relative_to_world(body, relative)
        expected = dict(pose=world['pose'], orientation=angles(-80, -35, 0))
        self.assertPoseEqual(expected, world)
        self.assertEqual(relative['pose'], offset)
        forward = rotate_vector(dict(x=1, y=0, z=0), world['orientation'])
        self.assertAlmostEqual(forward['x'], math.cos(math.radians(35))*math.cos(math.radians(-80)))
        self.assertAlmostEqual(forward['y'], math.cos(math.radians(35))*math.sin(math.radians(-80)))
        self.assertAlmostEqual(forward['z'], math.sin(math.radians(35)))

    def test_restore_after_look_roundtrip_does_not_move_mount(self):
        body = pose(20, -1, -80, yaw=50, pitch=12, roll=-9)
        original = relative_to_world(body, pose(.46, .02, -.01, yaw=6, pitch=-11, roll=3))
        saved = body_to_relative(body, original)
        look = orientation_for_world_angles(body, 120, -45, saved['pose'])
        looked_world = relative_to_world(body, look)
        self.assertEqual(looked_world['pose'], relative_to_world(body, saved)['pose'])
        self.assertFalse(compare_poses(original, looked_world)['matches'])
        self.assertPoseEqual(original, relative_to_world(body, saved))

    def test_quaternion_multiplication_order_and_inverse(self):
        combined = quaternion_multiply(angles(yaw=90), angles(roll=90))
        rotated = rotate_vector(dict(x=0, y=1, z=0), combined)
        self.assertAlmostEqual(rotated['x'], 0)
        self.assertAlmostEqual(rotated['y'], 0)
        self.assertAlmostEqual(rotated['z'], 1)
        self.assertPoseEqual(pose(), dict(pose=pose()['pose'], orientation=quaternion_multiply(
            quaternion_conjugate(combined), combined)))

    def test_quaternion_sign_equivalence_and_near_unit_normalization(self):
        original = pose(1, 2, -3, yaw=50, pitch=12, roll=7)
        negative = copy.deepcopy(original)
        negative['orientation'] = {name: -value*1.005 for name, value in original['orientation'].items()}
        result = compare_poses(original, negative)
        self.assertTrue(result['matches'])
        self.assertAlmostEqual(result['orientationErrorDegrees'], 0)
        self.assertAlmostEqual(math.hypot(*normalize_orientation(negative['orientation']).values()), 1)

    def test_pose_comparison_reports_position_and_shortest_angle(self):
        result = compare_poses(pose(yaw=179), pose(.01, yaw=-179), .02, 2.01)
        self.assertTrue(result['matches'])
        self.assertAlmostEqual(result['positionErrorMeters'], .01)
        self.assertAlmostEqual(result['orientationErrorDegrees'], 2)
        self.assertFalse(compare_poses(pose(), pose(.021))['matches'])
        self.assertFalse(compare_poses(pose(), pose(yaw=.21))['matches'])
        self.assertTrue(compare_poses(pose(), pose(.02), .02, 0)['matches'])

    def test_inputs_are_not_mutated_or_aliased(self):
        body, mount = pose(yaw=50), pose(.46)
        originals = copy.deepcopy((body, mount))
        normalize_pose(body)
        world = relative_to_world(body, mount)
        body_to_relative(body, world)
        relative = orientation_for_world_angles(body, 0, -30, mount['pose'])
        self.assertEqual((body, mount), originals)
        relative['pose']['x'] = 999
        self.assertEqual(mount['pose']['x'], .46)

    def test_malformed_pose_and_vector_rejected(self):
        for invalid in (None, [], {}, {'pose': {}}, {'pose': pose()['pose'], 'orientation': None}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalize_pose(invalid)
        for value in (True, False, None, '1', float('nan'), float('inf'), -float('inf'), 10**400):
            for field in ('pose', 'orientation'):
                bad = pose()
                bad[field]['x'] = value
                with self.subTest(value=value, field=field), self.assertRaises(ValueError):
                    normalize_pose(bad)
        with self.assertRaises(ValueError):
            rotate_vector([1, 0, 0], angles())

    def test_bad_quaternion_norms_rejected(self):
        for orientation in (dict(w=0, x=0, y=0, z=0), dict(w=2, x=0, y=0, z=0),
                            dict(w=.9, x=0, y=0, z=0), dict(w=1e300, x=0, y=0, z=0),
                            dict(w=1, x=0, y=0)):
            with self.subTest(orientation=orientation), self.assertRaises(ValueError):
                normalize_orientation(orientation)

    def test_angles_and_tolerances_reject_bool_nonfinite_and_outside_bounds(self):
        for yaw, pitch in ((181, 0), (-181, 0), (0, 85.01), (0, -85.01),
                           (True, 0), (0, False), (float('nan'), 0), (0, float('inf'))):
            with self.subTest(yaw=yaw, pitch=pitch), self.assertRaises(ValueError):
                orientation_for_world_angles(pose(), yaw, pitch, pose()['pose'])
        for yaw, pitch in ((-180, -85), (180, 85)):
            normalize_pose(orientation_for_world_angles(pose(), yaw, pitch, pose()['pose']))
        for distance, angle in ((-1, .2), (.02, -1), (.02, 181), (True, .2),
                                (.02, False), (float('nan'), .2), (.02, float('inf'))):
            with self.subTest(distance=distance, angle=angle), self.assertRaises(ValueError):
                compare_poses(pose(), pose(), distance, angle)


if __name__ == '__main__':
    unittest.main()
