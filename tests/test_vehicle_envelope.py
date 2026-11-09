"""Meaningful continuous-geometry checks; no AirSim or live scene required."""
import copy
import math
from pathlib import Path
import unittest

from autms_runtime.vehicle_asset_geometry import inspect_vehicle_assets
from autms_runtime.vehicle_envelope import build_vehicle_envelope, sweep_points


def transform(translation=(0, 0, 0), rotation=(0, 0, 0, 1), scale=(1, 1, 1)):
    return dict(translationMeters=list(translation), rotationXYZW=list(rotation), scale=list(scale),
                provenance='synthetic_explicit_transform')


def mesh(points, origin=(0, 0, 0), extent=(1, 1, 1)):
    return dict(collision=dict(convexElements=[dict(vertexData=dict(value=points),
        transform=dict(rotationXYZW=[0, 0, 0, 1], translationCm=[0, 0, 0], scale=[1, 1, 1]))]),
        renderBounds=dict(originCm=dict(value=list(origin)), boxExtentCm=dict(value=list(extent))))


def assets():
    missing = dict(state='not_serialized', value=None)
    def component(name, location=None):
        return dict(name=name, serializedTransform=dict(RelativeLocation=copy.deepcopy(missing) if location is None else dict(state='recorded', value=location),
            RelativeRotation=copy.deepcopy(missing), RelativeScale3D=copy.deepcopy(missing)))
    points = [[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]]
    return dict(state='asset_local_evidence', units='Unreal_centimeters', sourceFiles=[],
        blueprint=dict(bodyComponent=component('Body'), propellerComponents=[component('Prop', [25, 25, 0])],
                       constructionGraph=dict(bodyMeshIsSerializedConstructionRoot=True)),
        assetLocal=dict(body=mesh(points), propeller=mesh(points)))


class EnvelopeTests(unittest.TestCase):
    def test_continuous_extremum_between_sampled_angles_is_retained(self):
        angle = math.radians(17)
        result = sweep_points([[math.cos(angle), math.sin(angle), 0]], transform(), [0, 0, 1])
        self.assertAlmostEqual(result['aabbMeters']['max'][0], 1)
        self.assertAlmostEqual(result['aabbMeters']['min'][1], -1)
        self.assertAlmostEqual(result['fullYawRadiusMetersUpperBound'], 1)
        self.assertEqual(result['rotationCoverage'], 'continuous_360_degrees')

    def test_translated_offset_orbit_has_correct_extrema_and_sphere(self):
        result = sweep_points([[2, 0, 3]], transform((4, 0, 5)), [0, 0, 1])
        self.assertEqual(result['aabbMeters'], dict(min=[2, -2, 8], max=[6, 2, 8]))
        self.assertAlmostEqual(result['fullYawRadiusMetersUpperBound'], 6)
        self.assertAlmostEqual(result['fullAttitudeSphereRadiusMeters'], 10)

    def test_nonidentity_rotation_scaling_and_axis_are_not_ignored(self):
        # Local-X spin of S*p=(2,6,0), then 90deg about Z: circle centre (0,2,0), radius6 in XZ.
        q = [0, 0, math.sqrt(.5), math.sqrt(.5)]
        result = sweep_points([[1, 2, 0]], transform((1, 2, 3), q, (2, 3, 4)), [1, 0, 0])
        for actual, expected in zip(result['aabbMeters']['min'], [-5, 4, -3]):
            self.assertAlmostEqual(actual, expected)
        for actual, expected in zip(result['aabbMeters']['max'], [7, 4, 9]):
            self.assertAlmostEqual(actual, expected)

    def test_analytic_bounds_enclose_dense_arbitrary_axis_orbit(self):
        axis = [1/math.sqrt(3)]*3
        p = [1.2, -.7, .4]
        t = [2, -3, .5]
        result = sweep_points([p], transform(t), axis)
        dot = sum(a*b for a, b in zip(axis, p))
        cross = [axis[1]*p[2]-axis[2]*p[1], axis[2]*p[0]-axis[0]*p[2], axis[0]*p[1]-axis[1]*p[0]]
        for index in range(3601):
            theta = math.radians(index/10)
            point = [t[i]+p[i]*math.cos(theta)+cross[i]*math.sin(theta)+axis[i]*dot*(1-math.cos(theta)) for i in range(3)]
            for i in range(3):
                self.assertGreaterEqual(point[i]+1e-12, result['aabbMeters']['min'][i])
                self.assertLessEqual(point[i]-1e-12, result['aabbMeters']['max'][i])
            self.assertLessEqual(math.hypot(*point[:2]), result['fullYawRadiusMetersUpperBound']+1e-12)
            self.assertLessEqual(math.sqrt(sum(v*v for v in point)), result['fullAttitudeSphereRadiusMeters']+1e-12)

    def test_fixed_body_yaw_and_full_attitude_are_distinct(self):
        result = sweep_points([[3, 4, 12]], transform())
        self.assertEqual(result['fullYawRadiusMetersUpperBound'], 5)
        self.assertEqual(result['fullAttitudeSphereRadiusMeters'], 13)

    def test_missing_fields_and_invalid_geometry_are_rejected(self):
        for bad in (dict(), transform(scale=(0, 1, 1)), transform(rotation=(0, 0, 0, 2)),
                    transform(translation=(float('nan'), 0, 0)), transform(scale=(True, 1, 1))):
            with self.subTest(bad=bad), self.assertRaises(ValueError): sweep_points([[1, 0, 0]], bad)
        for axis in ([0, 0, 0], [0, 0, 2], [0, float('inf'), 1]):
            with self.subTest(axis=axis), self.assertRaises(ValueError): sweep_points([[1, 0, 0]], transform(), axis)

    def test_absent_template_transforms_are_explicit_hypotheses_not_measurements(self):
        result = build_vehicle_envelope(assets())
        self.assertEqual(result['bindingBasis'], 'explicit_template_reference_hypotheses')
        self.assertTrue(any('not measurements' in value for value in result['assumptions']))
        self.assertFalse(result['runtimeComponentTransformsVerified'])
        self.assertFalse(result['executionEligible'])
        self.assertFalse(result['acceptedAsCompletionEvidence'])

    def test_missing_rotor_location_is_not_replaced_with_origin(self):
        value = assets()
        value['blueprint']['propellerComponents'][0]['serializedTransform']['RelativeLocation'] = dict(state='not_serialized', value=None)
        with self.assertRaisesRegex(ValueError, 'location is missing'): build_vehicle_envelope(value)

    def test_render_bounds_and_collision_hulls_are_separate(self):
        value = assets()
        value['assetLocal']['body']['renderBounds']['boxExtentCm']['value'] = [100, 100, 100]
        result = build_vehicle_envelope(value)
        self.assertLess(result['collisionHullReference']['fullYawRadiusMetersUpperBound'], .5)
        self.assertGreater(result['physicalBoundsReference']['fullYawRadiusMetersUpperBound'], 1)
        self.assertFalse(result['legacyRadiusComparison']['collisionHullConflict'])
        self.assertTrue(result['legacyRadiusComparison']['physicalReferenceConflict'])

    def test_explicit_bindings_cannot_skip_axis_or_components_or_claim_execution(self):
        bindings = dict(Body=transform(), Prop=transform((.3, .4, .1), scale=(2, 2, 2)))
        with self.assertRaisesRegex(ValueError, 'spin axis'): build_vehicle_envelope(assets(), bindings)
        bindings['Prop']['rotorAxisComponent'] = [1, 0, 0]
        result = build_vehicle_envelope(assets(), bindings)
        self.assertEqual(result['bindingBasis'], 'explicit_effective_parameter_reference')
        self.assertFalse(result['executionEligible'])
        del bindings['Body']
        with self.assertRaisesRegex(ValueError, 'exactly'): build_vehicle_envelope(assets(), bindings)

    def test_convex_element_transform_is_applied_once_not_build_scale(self):
        value = assets()
        collision = value['assetLocal']['body']['collision']
        collision['buildScale3D'] = [12, 12, 12]
        collision['convexElements'][0]['transform']['translationCm'] = [100, 0, 0]
        result = build_vehicle_envelope(value)
        self.assertAlmostEqual(result['components'][0]['collisionHullSweep']['aabbMeters']['max'][0], 1.1)

    def test_source_digest_changes_and_nonfinite_unused_evidence_is_rejected(self):
        value = assets()
        first = build_vehicle_envelope(value)['sourceAssetEvidenceSha256']
        value['note'] = 'different provenance'
        self.assertNotEqual(first, build_vehicle_envelope(value)['sourceAssetEvidenceSha256'])
        value['note'] = float('nan')
        with self.assertRaises(ValueError): build_vehicle_envelope(value)

    @unittest.skipUnless((Path(__file__).resolve().parents[1]/'A_No_CNN 150K').is_dir(), 'Deployed assets unavailable')
    def test_actual_assets_produce_conflicting_reference_without_runtime_claims(self):
        result = build_vehicle_envelope(inspect_vehicle_assets(Path(__file__).resolve().parents[1]))
        self.assertEqual(len(result['components']), 5)
        self.assertTrue(result['legacyRadiusComparison']['collisionHullConflict'])
        self.assertTrue(result['legacyRadiusComparison']['physicalReferenceConflict'])
        self.assertGreater(result['collisionHullReference']['fullYawRadiusMetersUpperBound'], .613)
        self.assertFalse(result['runtimeCollisionUsageVerified'])
        self.assertFalse(result['controlApplied'])


if __name__ == '__main__':
    unittest.main()
