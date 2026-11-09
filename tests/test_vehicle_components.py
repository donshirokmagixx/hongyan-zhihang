"""Reflected runtime attributes, not UE or flight mocks masquerading as truth."""
import unittest

from autms_runtime.vehicle_components import (component_queries, discover_actor,
    discovery_query, envelope_bindings, parse_component_snapshot, parse_camera_glyph)


ACTOR = '/Game/Main_CityEnvironment.Main_CityEnvironment:PersistentLevel.SimpleFlight'
CAMERAS = ('FrontRightCamera', 'FrontLeftCamera', 'FrontCenterCamera', 'BackCenterCamera', 'BottomCenterCamera')
BODY = ('(ObjectType=ECC_WorldStatic,CollisionEnabled=QueryAndPhysics,'
        'CollisionProfileName="Custom",bSimulatePhysics=False,bAutoWeld=False,'
        'bNotifyRigidBodyCollision=True,CollisionResponses=(ResponseToChannels='
        '(WorldStatic=ECR_Block,Pawn=ECR_Block),ResponseArray=))')


def line(name, field, value, cls=None):
    if name is None:
        obj, cls = ACTOR, 'BP_FlyingPawn_C'
    else:
        obj = ACTOR+'.'+name
        cls = cls or ('RotatingMovementComponent' if name.startswith('Rotation') else
                      'ChildActorComponent' if name in CAMERAS else 'StaticMeshComponent')
    return '[2026.10.28-01.42.29:926][351]0) '+cls+' '+obj+'.'+field+' = '+value+'\r\n'


def fixture():
    chunks = [line(None, 'RootComponent', 'BodyMesh'), line(None, 'bActorEnableCollision', 'True')]
    for name in ('BodyMesh', 'Prop0', 'Prop1', 'Prop2', 'Prop3')+CAMERAS:
        values = dict(AttachParent='None' if name == 'BodyMesh' else 'BodyMesh',
                      AttachSocketName='None',
                      RelativeLocation='(X=56,Y=-24,Z=-174)' if name == 'BodyMesh' else '(X=25,Y=25,Z=.1)',
                      RelativeRotation='(Pitch=0,Yaw=50,Roll=0)' if name == 'BodyMesh' else '(Pitch=0,Yaw=-162,Roll=0)',
                      RelativeScale3D='(X=1,Y=1,Z=1)',
                      bAbsoluteLocation='False', bAbsoluteRotation='False', bAbsoluteScale='False')
        if name not in CAMERAS:
            values.update(StaticMesh=("StaticMesh'/AirSim/Models/QuadRotor1/Quadrotor1.Quadrotor1'" if name == 'BodyMesh'
                                     else "StaticMesh'/AirSim/Models/QuadRotor1/Propeller.Propeller'"),
                          BodyInstance=BODY, bUseDefaultCollision='True' if name == 'BodyMesh' else 'False')
        else:
            values['ChildActor'] = "BP_PIPCamera_C'/Game/Main_CityEnvironment.Main_CityEnvironment:PersistentLevel.BP_PIPCamera_C_"+str(CAMERAS.index(name)+1)+"'"
        chunks.extend(line(name, field, value) for field, value in values.items())
    for i in range(4):
        values = dict(UpdatedComponent='Prop'+str(i), RotationRate='(Pitch=0,Yaw=-9909.674805,Roll=0)',
                      PivotTranslation='(X=0,Y=0,Z=0)', bRotationInLocalSpace='True')
        chunks.extend(line('Rotation'+str(i), field, value) for field, value in values.items())
    return ''.join(chunks)


class VehicleComponentsTests(unittest.TestCase):
    def test_fixed_query_allowlist_and_actor_discovery(self):
        commands = component_queries(ACTOR)
        self.assertEqual(len(commands), 18)
        self.assertIn('getall PrimitiveComponent BodyInstance OUTER='+ACTOR, commands)
        self.assertIn('getall ChildActorComponent ChildActor OUTER='+ACTOR, commands)
        self.assertIn('getall SceneComponent AttachSocketName OUTER='+ACTOR, commands)
        self.assertEqual(discovery_query(), 'getall Actor RootComponent NAME=SimpleFlight')
        self.assertEqual(discover_actor(line(None, 'RootComponent', 'BodyMesh')), ACTOR)
        for invalid in (ACTOR+';quit', ACTOR+'\nquit', ACTOR.replace('SimpleFlight', 'Other'), 1):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                component_queries(invalid)

    def test_accumulated_async_output_root_pose_not_body_offset(self):
        raw = fixture()
        # Collection may split in the middle of any asynchronous line; parse only
        # the final byte-preserving concatenation rather than each RPC's fragment.
        merged = ''.join(raw[i:i+73] for i in range(0, len(raw), 73))
        snapshot = parse_component_snapshot(ACTOR, merged)
        self.assertEqual(snapshot['state'], 'bound_diagnostic')
        bindings = envelope_bindings(snapshot)
        body = bindings['BodyMesh_GEN_VARIABLE']
        self.assertEqual(body['translationMeters'], [0, 0, 0])
        self.assertEqual(body['rotationXYZW'], [0, 0, 0, 1])
        self.assertEqual(bindings['Prop0_GEN_VARIABLE']['translationMeters'], [.25, .25, .001])
        self.assertEqual(bindings['Prop0_GEN_VARIABLE']['rotorAxisComponent'], [0, 0, 1])
        self.assertFalse(snapshot['executionEligible'])
        self.assertFalse(snapshot['coverage']['childActorContentsInspected'])
        self.assertEqual(snapshot['components']['Rotation0']['fields']['RotationRate'][1], -9909.674805)
        self.assertTrue(snapshot['childActorReferences']['FrontCenterCamera']['objectPath'].endswith('BP_PIPCamera_C_3'))

    def test_missing_property_cannot_become_default_or_bind(self):
        raw = fixture().replace(line('Prop2', 'RelativeScale3D', '(X=1,Y=1,Z=1)'), '')
        snapshot = parse_component_snapshot(ACTOR, raw)
        self.assertEqual(snapshot['state'], 'incomplete')
        self.assertIn('Prop2.RelativeScale3D', snapshot['missingFields'])
        with self.assertRaises(ValueError):
            envelope_bindings(snapshot)

    def test_no_assignment_and_torn_log_reject(self):
        for raw in (fixture().rstrip(), '0) StaticMeshComponent '+ACTOR+'.BodyMesh\n',
                    'Failed to find outer something\n', fixture()+'\0\n'):
            with self.subTest(raw=raw[:30]), self.assertRaises(ValueError):
                parse_component_snapshot(ACTOR, raw)

    def test_duplicate_and_foreign_actor_reject(self):
        for extra in (line(None, 'RootComponent', 'BodyMesh'),
                      line('Prop0', 'RelativeLocation', '(X=25,Y=25,Z=.1)'),
                      line('Prop0', 'RelativeLocation', '(X=25,Y=25,Z=.1)').replace(ACTOR, ACTOR+'Other')):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                parse_component_snapshot(ACTOR, fixture()+extra)

    def test_unknown_primitive_or_component_is_retained_and_blocks(self):
        snapshot = parse_component_snapshot(ACTOR, fixture()+line('ExtraSphere', 'BodyInstance', BODY, 'SphereComponent'))
        self.assertIn('ExtraSphere', snapshot['components'])
        self.assertEqual(snapshot['state'], 'unsupported')
        self.assertIn('unsupported_component:ExtraSphere', snapshot['unsupportedReasons'])
        with self.assertRaises(ValueError):
            envelope_bindings(snapshot)

    def test_nonnumeric_or_duplicate_vector_values_reject(self):
        for value in ('(X=nan,Y=1,Z=1)', '(X=1e309,Y=1,Z=1)', '(X=1,Y=1,Z=1,X=2)', '(X=1,Y=True,Z=1)'):
            raw = fixture().replace(line('Prop0', 'RelativeScale3D', '(X=1,Y=1,Z=1)'), line('Prop0', 'RelativeScale3D', value))
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_component_snapshot(ACTOR, raw)

    def test_unsupported_sweep_transform_does_not_supply_binding(self):
        changes = [('BodyMesh', 'RelativeScale3D', '(X=1,Y=1,Z=1)', '(X=2,Y=1,Z=1)'),
                   ('Prop0', 'RelativeScale3D', '(X=1,Y=1,Z=1)', '(X=2,Y=2,Z=2)'),
                   ('Prop0', 'RelativeRotation', '(Pitch=0,Yaw=-162,Roll=0)', '(Pitch=2,Yaw=-162,Roll=0)'),
                   ('Prop0', 'AttachSocketName', 'None', 'RotorSocket'),
                   ('Prop0', 'AttachParent', 'BodyMesh', 'Prop1'),
                   ('Rotation0', 'PivotTranslation', '(X=0,Y=0,Z=0)', '(X=1,Y=0,Z=0)'),
                   ('Rotation0', 'bRotationInLocalSpace', 'True', 'False'),
                   ('Rotation0', 'UpdatedComponent', 'Prop0', 'Prop1'),
                   ('Rotation0', 'RotationRate', '(Pitch=0,Yaw=-9909.674805,Roll=0)', '(Pitch=1,Yaw=0,Roll=0)')]
        for name, field, before, after in changes:
            with self.subTest(name=name, field=field):
                snapshot = parse_component_snapshot(ACTOR, fixture().replace(line(name, field, before), line(name, field, after)))
                self.assertEqual(snapshot['state'], 'unsupported')
                with self.assertRaises(ValueError):
                    envelope_bindings(snapshot)

    def test_collision_metadata_keeps_shape_uncertainty_and_no_motor_claim(self):
        snapshot = parse_component_snapshot(ACTOR, fixture())
        collision = snapshot['components']['BodyMesh']['fields']['BodyInstance']
        self.assertEqual(collision['responseToChannels']['Pawn'], 'ECR_Block')
        self.assertFalse(collision['underlyingPhysicsShapesVerified'])
        self.assertFalse(collision['simulatePhysics'])
        self.assertIn('Visual rotation rate', snapshot['limitations'][-1])
        raw = fixture().replace('CollisionEnabled=QueryAndPhysics', 'CollisionEnabled=NoCollision')
        self.assertFalse(parse_component_snapshot(ACTOR, raw)['bindingEligible'])
        for old, new in (('Pawn=ECR_Block', 'Pawn=ECR_Bogus'), ('bAutoWeld=False', 'bAutoWeld=Maybe')):
            with self.subTest(new=new), self.assertRaises(ValueError):
                parse_component_snapshot(ACTOR, fixture().replace(old, new))

    def test_uniform_root_scale_applied_once_in_body_reference(self):
        raw = fixture().replace(line('BodyMesh', 'RelativeScale3D', '(X=1,Y=1,Z=1)'),
                                line('BodyMesh', 'RelativeScale3D', '(X=2,Y=2,Z=2)'))
        bindings = envelope_bindings(parse_component_snapshot(ACTOR, raw))
        self.assertEqual(bindings['BodyMesh_GEN_VARIABLE']['scale'], [2, 2, 2])
        self.assertEqual(bindings['Prop0_GEN_VARIABLE']['translationMeters'], [.5, .5, .002])
        self.assertEqual(bindings['Prop0_GEN_VARIABLE']['scale'], [2, 2, 2])

    def test_unknown_fields_classes_and_unresolved_child_reference(self):
        with self.assertRaises(ValueError):
            parse_component_snapshot(ACTOR, fixture()+line('Prop0', 'UnknownProperty', 'True'))
        raw = fixture().replace("BP_PIPCamera_C'/Game/Main_CityEnvironment.Main_CityEnvironment:PersistentLevel.BP_PIPCamera_C_3'", 'PIPCamera_2')
        snapshot = parse_component_snapshot(ACTOR, raw)
        self.assertEqual(snapshot['state'], 'unsupported')
        self.assertIn('unresolved_child_actor_reference:FrontCenterCamera', snapshot['unsupportedReasons'])
        self.assertIsNone(snapshot['childActorReferences']['FrontCenterCamera']['objectPath'])
        with self.assertRaises(ValueError):
            parse_component_snapshot(ACTOR, fixture().replace("BP_PIPCamera_C'/Game/", "OtherCamera'/Game/"))
        duplicate = fixture().replace('PersistentLevel.BP_PIPCamera_C_3', 'PersistentLevel.BP_PIPCamera_C_2')
        self.assertIn('duplicate_child_actor_reference',
                      parse_component_snapshot(ACTOR, duplicate)['unsupportedReasons'])

    def test_mutated_snapshot_flags_do_not_bypass_missing_or_nonfinite_fields(self):
        snapshot = parse_component_snapshot(ACTOR, fixture())
        del snapshot['components']['Prop0']['fields']['RelativeLocation']
        with self.assertRaises(ValueError):
            envelope_bindings(snapshot)
        snapshot = parse_component_snapshot(ACTOR, fixture())
        snapshot['components']['Prop0']['fields']['RelativeLocation'][0] = float('nan')
        with self.assertRaises(ValueError):
            envelope_bindings(snapshot)
        snapshot = parse_component_snapshot(ACTOR, fixture())
        snapshot['components']['BodyMesh']['fields']['RelativeScale3D'][0] = True
        with self.assertRaises(ValueError):
            envelope_bindings(snapshot)
        with self.assertRaises(ValueError):
            parse_component_snapshot(ACTOR, fixture()+line('Prop0', 'UpdatedComponent', 'Prop1'))


CHILD = '/Game/Main_CityEnvironment.Main_CityEnvironment:PersistentLevel.BP_PIPCamera_C_2147481915'


def glyph_fixture():
    body = BODY.replace('CollisionEnabled=QueryAndPhysics', 'CollisionEnabled=NoCollision').replace(
        'CollisionProfileName="Custom"', 'CollisionProfileName="NoCollision"')
    values = dict(StaticMesh="StaticMesh'/Engine/BasicShapes/Cone.Cone'", BodyInstance=body,
                  bHiddenInGame='True', bVisible='False')
    return ''.join('0) StaticMeshComponent '+CHILD+'.LookAtGlyph.'+key+' = '+value+'\n'
                   for key, value in values.items())


class CameraGlyphTests(unittest.TestCase):
    def test_known_disabled_debug_glyph_can_be_excluded_with_bounded_scope(self):
        result = parse_camera_glyph(CHILD, glyph_fixture())
        self.assertTrue(result['excludedFromActiveSimulationEnvelope'])
        self.assertEqual(result['reason'], 'runtime_disabled_debug_glyph')
        self.assertFalse(result['underlyingPhysicsShapesVerified'])
        self.assertFalse(result['executionEligible'])
        self.assertIn('inventory_coverage_verified_separately', result['scope'])

    def test_visible_or_collidable_or_other_mesh_cannot_be_excluded(self):
        for before, after in (('bVisible = False', 'bVisible = True'),
                              ('bHiddenInGame = True', 'bHiddenInGame = False'),
                              ('CollisionEnabled=NoCollision', 'CollisionEnabled=QueryAndPhysics'),
                              ('CollisionProfileName="NoCollision"', 'CollisionProfileName="Custom"'),
                              ('/Engine/BasicShapes/Cone.Cone', '/Engine/BasicShapes/Cube.Cube')):
            with self.subTest(after=after):
                self.assertFalse(parse_camera_glyph(CHILD, glyph_fixture().replace(before, after))[
                    'excludedFromActiveSimulationEnvelope'])

    def test_missing_duplicate_foreign_and_malformed_glyph_output_reject(self):
        raw = glyph_fixture()
        for invalid in ('\n'.join(raw.splitlines()[:-1])+'\n', raw+raw.splitlines()[0]+'\n',
                        raw.replace(CHILD, CHILD+'Other'), raw.replace('.LookAtGlyph.', '.OtherPrimitive.'),
                        raw.replace('bVisible = False', 'bVisible = Maybe'), raw.rstrip()):
            with self.subTest(invalid=invalid[-100:]), self.assertRaises(ValueError):
                parse_camera_glyph(CHILD, invalid)
        with self.assertRaises(ValueError):
            parse_camera_glyph(CHILD+';quit', raw)


if __name__ == '__main__':
    unittest.main()
