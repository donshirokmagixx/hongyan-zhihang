"""Synthetic pinhole/depth proposal checks; no calibration or scene validation."""
import copy
import json
import math
from pathlib import Path
import subprocess
import sys
import unittest

import numpy as np

from autms_runtime.survey_geometry import build_geometry


def packet(width=21, height=21):
    return dict(frame='airsim_ned', pose=dict(x=0, y=0, z=0),
        orientation=dict(w=1, x=0, y=0, z=0),
        depthPose=dict(x=0, y=0, z=0), depthOrientation=dict(w=1, x=0, y=0, z=0),
        intrinsics=dict(width=width, height=height, fx=10., fy=10., cx=(width-1)/2, cy=(height-1)/2),
        depth=dict(available=True, type='DepthPlanar', width=width, height=height))


def box(**changes):
    return dict(dict(id='candidate', min=[2, -.5, -.5], max=[4, .5, .5]), **changes)


def proposal(depth=10., camera=None, candidate=None, **settings):
    camera = camera or packet()
    if np.isscalar(depth):
        depth = np.full((camera['intrinsics']['height'], camera['intrinsics']['width']), depth, dtype=float)
    return build_geometry(camera, depth, dict(candidateVolumes=[candidate or box()], **settings))


class SurveyGeometryTests(unittest.TestCase):
    def test_import_does_not_import_numpy_or_any_service(self):
        root = Path(__file__).resolve().parents[1]
        script = ('import sys; import autms_runtime.survey_geometry; '
                  'assert "numpy" not in sys.modules; '
                  'assert "airsim" not in sys.modules; '
                  'assert "autms_runtime.engine" not in sys.modules')
        subprocess.run([sys.executable, '-S', '-c', script], cwd=root, check=True, capture_output=True)

    def test_camera_pose_is_used_instead_of_vehicle_body(self):
        camera = packet()
        camera['depthPose'] = dict(x=10, y=20, z=-30)
        camera['pose'] = dict(x=-100, y=-200, z=-300)
        camera['bodyEstimateBefore'] = dict(pose=dict(x=999, y=999, z=999))
        camera['bodyEstimateAfter'] = dict(pose=dict(x=-999, y=-999, z=-999))
        result = build_geometry(camera, np.full((21, 21), 10.))
        centre = next(p for p in result['surfacePoints'] if p['pixel'] == [10, 10])
        self.assertEqual(centre['pointNed'], [20, 20, -30])
        self.assertEqual(result['camera']['poseSource'], 'depth_image_response')

    def test_recorded_camera_fallback_never_reads_body(self):
        camera = packet()
        del camera['depthPose'], camera['depthOrientation']
        camera['pose'] = dict(x=1, y=2, z=3)
        camera['bodyEstimateBefore'] = dict(pose=dict(x=900, y=900, z=900))
        result = build_geometry(camera, np.full((21, 21), 10.))
        centre = next(p for p in result['surfacePoints'] if p['pixel'] == [10, 10])
        self.assertEqual(centre['pointNed'], [11, 2, 3])

    def test_optical_forward_depth_not_euclidean_ray_distance(self):
        result = build_geometry(packet(), np.full((21, 21), 10.))
        point = next(p for p in result['surfacePoints'] if p['pixel'] == [20, 10])
        self.assertEqual(point['pointNed'], [10, 10, 0])
        self.assertGreater(math.dist([0, 0, 0], point['pointNed']), point['depthPlanarMeters'])

    def test_known_yaw_and_downward_camera_quaternions(self):
        for quaternion, expected in ((dict(w=math.sqrt(.5), x=0, y=0, z=math.sqrt(.5)), [0, 10, 0]),
                                     (dict(w=math.sqrt(.5), x=0, y=-math.sqrt(.5), z=0), [0, 0, 10])):
            with self.subTest(quaternion=quaternion):
                camera = packet()
                camera['depthOrientation'] = quaternion
                result = build_geometry(camera, np.full((21, 21), 10.))
                centre = next(p for p in result['surfacePoints'] if p['pixel'] == [10, 10])
                np.testing.assert_allclose(centre['pointNed'], expected, atol=1e-12)

    def test_rotated_camera_tests_world_aabb_in_camera_coordinates(self):
        camera = packet()
        camera['depthOrientation'] = dict(w=math.sqrt(.5), x=0, y=0, z=math.sqrt(.5))
        result = proposal(camera=camera, candidate=box(min=[-.5, 2, -.5], max=[.5, 4, .5]))
        self.assertEqual(result['candidateVolumes'][0]['status'], 'supported')

    def test_no_candidate_volumes_are_invented(self):
        result = build_geometry(packet(), np.full((21, 21), 10.))
        self.assertEqual(result['candidateVolumes'], [])

    def test_depth_behind_the_farthest_corner_supports_review_only_proposal(self):
        result = proposal()
        candidate = result['candidateVolumes'][0]
        self.assertEqual(candidate['status'], 'supported')
        self.assertEqual(candidate['evidence']['farthestCandidateForwardMeters'], 4)
        self.assertEqual(candidate['evidence']['requiredDepthBeyondMeters'], 4.25)
        for item in (result, candidate):
            self.assertEqual(item['reviewState'], 'pending')
            self.assertIs(item['executionEligible'], False)
            self.assertIs(item['controlApplied'], False)
        self.assertIn('no empirical calibration', ' '.join(result['assumptions']))

    def test_foreground_occlusion_is_unknown_and_in_box_surface_is_blocked(self):
        self.assertEqual(proposal(depth=1)['candidateVolumes'][0]['status'], 'unknown')
        candidate = proposal(depth=3)['candidateVolumes'][0]
        self.assertEqual(candidate['status'], 'blocked')
        self.assertEqual(candidate['reasons'], ['visible_depth_surface_inside_candidate'])
        self.assertGreater(candidate['evidence']['visibleSurfaceIntersectionCount'], 0)

    def test_uncertainty_requires_strict_depth_clearance(self):
        for value, expected in ((4.2, 'unknown'), (4.25, 'unknown'), (4.250001, 'supported')):
            with self.subTest(depth=value):
                self.assertEqual(proposal(depth=value)['candidateVolumes'][0]['status'], expected)

    def test_centre_visible_does_not_allow_corner_out_of_fov(self):
        candidate = proposal(candidate=box(min=[2, 1, -.5], max=[4, 3, .5]))['candidateVolumes'][0]
        self.assertEqual(candidate['status'], 'unknown')
        self.assertEqual(candidate['reasons'], ['candidate_corner_outside_image'])

    def test_behind_camera_and_straddling_camera_plane_are_unknown(self):
        for low, high in (([-4, -.5, -.5], [-2, .5, .5]), ([-1, -.5, -.5], [3, .5, .5])):
            with self.subTest(low=low):
                candidate = proposal(candidate=box(min=low, max=high))['candidateVolumes'][0]
                self.assertEqual(candidate['status'], 'unknown')
                self.assertEqual(candidate['reasons'], ['candidate_not_fully_in_front_of_camera'])

    def test_pixel_margin_must_remain_inside_image(self):
        candidate = proposal(candidate=box(min=[2, 1.8, -.5], max=[4, 1.95, .5]))['candidateVolumes'][0]
        self.assertEqual(candidate['status'], 'unknown')
        self.assertEqual(candidate['reasons'], ['candidate_pixel_margin_outside_image'])

    def test_hidden_interior_nan_cannot_be_missed_by_sparse_preview(self):
        depths = np.full((21, 21), 10.)
        depths[9, 11] = np.nan
        candidate = proposal(depth=depths, maxPoints=1)['candidateVolumes'][0]
        self.assertEqual(candidate['status'], 'unknown')
        self.assertEqual(candidate['reasons'], ['invalid_depth_in_projection_rectangle'])

    def test_thin_interior_depth_obstacle_is_checked_even_with_one_preview_point(self):
        depths = np.full((21, 21), 10.)
        depths[9, 11] = 3.
        candidate = proposal(depth=depths, maxPoints=1)['candidateVolumes'][0]
        self.assertEqual(candidate['status'], 'blocked')
        self.assertEqual(candidate['evidence']['visibleSurfaceIntersectionCount'], 1)

    def test_margin_pixels_are_checked_not_only_corner_or_centre_rays(self):
        initial = proposal()['candidateVolumes'][0]['evidence']['pixelBoundsInclusive']
        depths = np.full((21, 21), 10.)
        depths[initial[1], initial[0]] = float('nan')
        self.assertEqual(proposal(depth=depths)['candidateVolumes'][0]['status'], 'unknown')

    def test_invalid_depths_are_excluded_from_statistics_and_json_is_finite(self):
        depths = np.full((21, 21), 10.)
        depths.flat[:6] = [np.nan, np.inf, -np.inf, 0, -2, 1000]
        result = proposal(depth=depths)
        self.assertEqual(result['depthStatistics']['validPixelCount'], 435)
        self.assertEqual(result['depthStatistics']['invalidPixelCount'], 6)
        self.assertEqual(result['depthStatistics']['meanMeters'], 10)
        json.dumps(result, allow_nan=False)

    def test_all_invalid_depths_produce_no_points_and_unknown_candidate(self):
        result = proposal(depth=np.full((21, 21), np.nan))
        self.assertEqual(result['surfacePoints'], [])
        self.assertIsNone(result['surfaceSummary']['sampleBoundsNed'])
        self.assertIsNone(result['depthStatistics']['minMeters'])
        self.assertEqual(result['candidateVolumes'][0]['status'], 'unknown')
        json.dumps(result, allow_nan=False)

    def test_surface_preview_bound_and_determinism(self):
        camera, depths = packet(100, 100), np.full((100, 100), 10.)
        first = build_geometry(camera, depths)
        second = build_geometry(camera, depths)
        self.assertEqual(len(first['surfacePoints']), 1500)
        self.assertEqual(first, second)
        self.assertEqual(first['depthStatistics']['validPixelCount'], 10_000)

    def test_unsupported_metadata_cannot_support_geometry(self):
        changes = [('frame', 'body'), ('depth.type', 'DepthPerspective'), ('depth.available', False),
                   ('depth.width', 19), ('depth.registeredShape', False), ('intrinsics.pixelConvention', 'unknown')]
        for name, value in changes:
            with self.subTest(name=name):
                camera = packet()
                if '.' in name:
                    outer, key = name.split('.')
                    camera[outer][key] = value
                else:
                    camera[name] = value
                result = proposal(camera=camera)
                self.assertFalse(result['inputCheck']['supported'])
                self.assertEqual(result['surfacePoints'], [])
                self.assertEqual(result['candidateVolumes'][0]['status'], 'unknown')

    def test_invalid_options_are_rejected(self):
        for settings in ([], {'unexpected': True}, {'maxPoints': True}, {'maxPoints': 1501},
                         {'maxPoints': 0}, {'pixelMargin': .49}, {'pixelMargin': 5},
                         {'depthUncertaintyMeters': 0}, {'depthUncertaintyMeters': float('nan')},
                         {'minDepthMeters': -1}, {'minDepthMeters': 10, 'maxDepthMeters': 5},
                         {'maxDepthMeters': 1001}):
            with self.subTest(options=settings), self.assertRaises(ValueError):
                build_geometry(packet(), np.full((21, 21), 10.), settings)

    def test_candidate_allowlist_limits_and_finite_coordinates(self):
        bad_boxes = [[box(extra=True)], [box(min=[2, 0])], [box(min=[float('nan'), 0, 0])],
                     [box(max=[2, .5, .5])], [box(min=[2, -.5, -.5], max=[1003, .5, .5])],
                     [box(id='')], [box(), box()], [box(id=str(i)) for i in range(33)]]
        for candidates in bad_boxes:
            with self.subTest(candidates=candidates), self.assertRaises(ValueError):
                build_geometry(packet(), np.full((21, 21), 10.), {'candidateVolumes': candidates})
        self.assertEqual(len(proposal(candidate=box())['candidateVolumes']), 1)
        allowed = build_geometry(packet(), np.full((21, 21), 10.),
                                 {'candidateVolumes': [box(id=str(i)) for i in range(32)]})
        self.assertEqual(len(allowed['candidateVolumes']), 32)

    def test_malformed_camera_and_quaternion_are_rejected(self):
        for name, value in (('depthOrientation', dict(w=0, x=0, y=0, z=0)),
                            ('depthOrientation', dict(w=1.02, x=0, y=0, z=0)),
                            ('depthOrientation', dict(w=1, x=0, y=np.nan, z=0)),
                            ('depthPose', None), ('depthOrientation', None)):
            with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                camera = packet()
                camera[name] = value
                build_geometry(camera, np.full((21, 21), 10.))
        for key, value in (('fx', 0), ('fy', float('inf')), ('width', True), ('cx', 21)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                camera = packet()
                camera['intrinsics'][key] = value
                build_geometry(camera, np.full((21, 21), 10.))

    def test_shape_and_real_numeric_depth_are_required(self):
        for values in (np.zeros((20, 21)), np.zeros((441,)), np.zeros((21, 21, 1)),
                       np.zeros((21, 21), dtype=complex), np.ones((21, 21), dtype=bool),
                       np.full((21, 21), '10'), [[1], [2, 3]]):
            with self.subTest(shape=getattr(values, 'shape', None)), self.assertRaises(ValueError):
                build_geometry(packet(), values)

    def test_inputs_are_not_mutated(self):
        camera, depths = packet(), np.full((21, 21), 10.)
        settings = dict(candidateVolumes=[box()])
        expected_camera, expected_settings = copy.deepcopy(camera), copy.deepcopy(settings)
        before_depths = depths.copy()
        build_geometry(camera, depths, settings)
        self.assertEqual(camera, expected_camera)
        self.assertEqual(settings, expected_settings)
        np.testing.assert_array_equal(depths, before_depths)


if __name__ == '__main__':
    unittest.main()
