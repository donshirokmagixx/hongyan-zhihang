"""Bounded, read-only UE GETALL query and log contract for the audited Pawn.

The collector owns maintenance, process identity and log offsets.  This module
does not issue RPCs and never treats the console RPC's boolean as evidence.
Bindings cover the five audited meshes, not hidden PhysX shapes or child actors.
"""
import math
import re


_ACTOR_NAME = 'SimpleFlight'
_ACTOR_CLASS = 'BP_FlyingPawn_C'
_BODY = 'BodyMesh'
_PROPS = tuple('Prop'+str(i) for i in range(4))
_CAMERAS = ('FrontRightCamera', 'FrontLeftCamera', 'FrontCenterCamera',
            'BackCenterCamera', 'BottomCenterCamera')
_ROTATIONS = tuple('Rotation'+str(i) for i in range(4))
_SCENE_FIELDS = ('AttachParent', 'AttachSocketName', 'RelativeLocation',
                 'RelativeRotation', 'RelativeScale3D', 'bAbsoluteLocation',
                 'bAbsoluteRotation', 'bAbsoluteScale')
_ROTATION_FIELDS = ('UpdatedComponent', 'RotationRate', 'PivotTranslation',
                    'bRotationInLocalSpace')
_MESH_FIELDS = ('StaticMesh', 'BodyInstance', 'bUseDefaultCollision')
_ACTOR_FIELDS = ('RootComponent', 'bActorEnableCollision')
_ALL_FIELDS = set(_SCENE_FIELDS+_ROTATION_FIELDS+_MESH_FIELDS+_ACTOR_FIELDS+('ChildActor',))
_PATH = re.compile(r'^/Game/[A-Za-z0-9_/]+\.[A-Za-z0-9_]+:PersistentLevel\.SimpleFlight$')
_CAMERA_PATH = re.compile(r'^/Game/[A-Za-z0-9_/]+\.[A-Za-z0-9_]+:PersistentLevel\.BP_PIPCamera_C_[0-9]+$')
_PREFIX = re.compile(r'^(?:\[[^\]\r\n]{1,80}\]){1,3}')
_LOG_CATEGORY = re.compile(r'^Log[A-Za-z0-9_]+: (?:(?:Log|Display|Warning|Error): )?')
_ASSIGNMENT = re.compile(r'^\d+\) ([A-Za-z0-9_]+) (\S+)\.([A-Za-z0-9_]+) = (.*)$')
_NUMBER = re.compile(r'^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$')
_BODY_MESH = "StaticMesh'/AirSim/Models/QuadRotor1/Quadrotor1.Quadrotor1'"
_PROP_MESH = "StaticMesh'/AirSim/Models/QuadRotor1/Propeller.Propeller'"
_MAX_LOG = 1024*1024


def _actor_path(value):
    if not isinstance(value, str) or len(value) > 240 or not _PATH.fullmatch(value):
        raise ValueError('Unsupported or unsafe exact Pawn path')
    return value


def discovery_query():
    return 'getall Actor RootComponent NAME='+_ACTOR_NAME


def component_queries(actor_path):
    """Eighteen fixed GETALL reads; callers cannot supply console fragments."""
    path = _actor_path(actor_path)
    commands = ['getall Actor '+field+' NAME='+_ACTOR_NAME for field in _ACTOR_FIELDS]
    commands += ['getall SceneComponent '+field+' OUTER='+path for field in _SCENE_FIELDS]
    commands += ['getall PrimitiveComponent BodyInstance OUTER='+path]
    commands += ['getall ChildActorComponent ChildActor OUTER='+path]
    commands += ['getall StaticMeshComponent '+field+' OUTER='+path
                 for field in ('StaticMesh', 'bUseDefaultCollision')]
    commands += ['getall RotatingMovementComponent '+field+' OUTER='+path
                 for field in _ROTATION_FIELDS]
    return commands


def _lines(raw):
    if not isinstance(raw, str) or len(raw.encode('utf-8')) > _MAX_LOG or '\0' in raw:
        raise ValueError('Invalid or oversized component log')
    if raw and not raw.endswith('\n'):
        raise ValueError('Incomplete final component log line')
    for line in raw.splitlines():
        line = _PREFIX.sub('', line, count=1)
        line = _LOG_CATEGORY.sub('', line, count=1)
        match = _ASSIGNMENT.fullmatch(line)
        if match:
            yield match.groups()
        elif re.match(r'^\d+\)', line) or 'Failed to find outer' in line or 'Unrecognized class' in line:
            raise ValueError('Component output has no exact property assignment')


def discover_actor(raw_log_text):
    found = []
    for cls, path, field, value in _lines(raw_log_text):
        if field != 'RootComponent':
            raise ValueError('Unexpected property in actor discovery')
        _actor_path(path)
        if cls != _ACTOR_CLASS or value != _BODY:
            raise ValueError('Unexpected Pawn class or root component')
        found.append(path)
    if len(found) != 1:
        raise ValueError('Actor discovery must return exactly one actual Pawn')
    return found[0]


def _struct(raw):
    """Split reflected struct fields without flattening nested UE structures."""
    if not isinstance(raw, str) or len(raw) > 32768 or not raw.startswith('(') or not raw.endswith(')'):
        raise ValueError('Invalid reflected structure')
    chunks = []
    start = 1
    depth = 0
    quote = None
    escaped = False
    for at in range(1, len(raw)-1):
        char = raw[at]
        if quote:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in ('"', "'"):
            quote = char
        elif char == '(':
            depth += 1
        elif char == ')':
            depth -= 1
            if depth < 0:
                raise ValueError('Unbalanced reflected structure')
        elif char == ',' and depth == 0:
            chunks.append(raw[start:at])
            start = at+1
    if quote or depth != 0:
        raise ValueError('Unbalanced reflected structure')
    chunks.append(raw[start:-1])
    if len(chunks) > 128:
        raise ValueError('Too many reflected structure fields')
    result = {}
    for chunk in chunks:
        if '=' not in chunk:
            raise ValueError('Missing reflected field assignment')
        name, value = chunk.split('=', 1)
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', name) or name in result:
            raise ValueError('Invalid or duplicate reflected field')
        result[name] = value
    return result


def _bool(raw):
    if raw not in ('True', 'False'):
        raise ValueError('Expected exact reflected boolean')
    return raw == 'True'


def _number(raw):
    if not _NUMBER.fullmatch(raw):
        raise ValueError('Expected finite reflected number')
    value = float(raw)
    if not math.isfinite(value) or abs(value) > 1000000:
        raise ValueError('Reflected number outside supported bounds')
    return value


def _vector(raw, fields=('X', 'Y', 'Z')):
    value = _struct(raw)
    if set(value) != set(fields):
        raise ValueError('Unexpected reflected vector fields')
    return [_number(value[name]) for name in fields]


def _finite_vector(value):
    if (not isinstance(value, list) or len(value) != 3 or
            any(isinstance(v, bool) or not isinstance(v, (int, float)) or
                not math.isfinite(v) or abs(v) > 1000000 for v in value)):
        raise ValueError('Invalid normalized component vector')
    return value


def _body_instance(raw):
    value = _struct(raw)
    required = ('ObjectType', 'CollisionEnabled', 'CollisionProfileName', 'bSimulatePhysics',
                'bAutoWeld', 'bNotifyRigidBodyCollision', 'CollisionResponses')
    if any(name not in value for name in required):
        raise ValueError('Incomplete runtime BodyInstance')
    if value['CollisionEnabled'] not in ('NoCollision', 'QueryOnly', 'PhysicsOnly', 'QueryAndPhysics'):
        raise ValueError('Unknown collision enabled value')
    if not re.fullmatch(r'ECC_[A-Za-z0-9_]+', value['ObjectType']):
        raise ValueError('Unknown collision object type')
    profile = value['CollisionProfileName']
    if not re.fullmatch(r'"[A-Za-z0-9_]{1,128}"', profile):
        raise ValueError('Unsupported collision profile')
    response = _struct(value['CollisionResponses'])
    if 'ResponseToChannels' not in response:
        raise ValueError('Missing collision channels')
    channels = _struct(response['ResponseToChannels'])
    if 'Pawn' not in channels or any(v not in ('ECR_Ignore', 'ECR_Overlap', 'ECR_Block') for v in channels.values()):
        raise ValueError('Invalid or incomplete collision channel responses')
    return dict(objectType=value['ObjectType'], collisionEnabled=value['CollisionEnabled'],
                collisionProfileName=profile[1:-1], simulatePhysics=_bool(value['bSimulatePhysics']),
                autoWeld=_bool(value['bAutoWeld']),
                notifyRigidBodyCollision=_bool(value['bNotifyRigidBodyCollision']),
                responseToChannels=channels, raw=raw, underlyingPhysicsShapesVerified=False)


def _value(field, raw):
    if field.startswith('b'):
        return _bool(raw)
    if field in ('RelativeLocation', 'RelativeScale3D', 'PivotTranslation'):
        return _vector(raw)
    if field in ('RelativeRotation', 'RotationRate'):
        return _vector(raw, ('Pitch', 'Yaw', 'Roll'))
    if field == 'BodyInstance':
        return _body_instance(raw)
    if field == 'StaticMesh':
        return raw
    if field == 'ChildActor':
        found = re.fullmatch(r"BP_PIPCamera_C'(/Game/[A-Za-z0-9_/]+\.[A-Za-z0-9_]+:PersistentLevel\.BP_PIPCamera_C_[0-9]+)'", raw)
        if found:
            return dict(raw=raw, objectPath=found.group(1), className='BP_PIPCamera_C')
        if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,127}', raw):
            return dict(raw=raw, objectPath=None, className=None)
        raise ValueError('Unsupported child actor reference')
    if field in ('RootComponent', 'AttachParent', 'UpdatedComponent', 'AttachSocketName'):
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,127}', raw):
            raise ValueError('Unsupported component/socket reference')
        return None if raw == 'None' else raw
    raise ValueError('Unexpected component property')


def _unsupported(snapshot):
    reasons = []
    components = snapshot['components']
    actor = snapshot['actor']
    if actor.get('RootComponent') != _BODY:
        reasons.append('body_is_not_actor_root')
    if actor.get('bActorEnableCollision') is not True:
        reasons.append('actor_collision_not_enabled')
    camera_paths = [components.get(name, {}).get('fields', {}).get('ChildActor', {}).get('objectPath')
                    for name in _CAMERAS]
    resolved_paths = [path for path in camera_paths if path is not None]
    if len(set(resolved_paths)) != len(resolved_paths):
        reasons.append('duplicate_child_actor_reference')
    for name, component in components.items():
        cls = component['className']
        expected_class = ('StaticMeshComponent' if name in (_BODY,)+_PROPS else
                          'ChildActorComponent' if name in _CAMERAS else
                          'RotatingMovementComponent' if name in _ROTATIONS else None)
        if expected_class is None or cls != expected_class:
            reasons.append('unsupported_component:'+name)
            continue
        fields = component['fields']
        if name in _ROTATIONS:
            if fields.get('UpdatedComponent') != 'Prop'+name[-1]:
                reasons.append('rotor_updated_component_mismatch:'+name)
            if fields.get('bRotationInLocalSpace') is not True:
                reasons.append('nonlocal_rotor_rotation:'+name)
            pivot = fields.get('PivotTranslation')
            rate = fields.get('RotationRate')
            if pivot is not None:
                _finite_vector(pivot)
            if rate is not None:
                _finite_vector(rate)
            if pivot is not None and any(abs(v) > 1e-6 for v in pivot):
                reasons.append('unsupported_rotor_pivot:'+name)
            if rate is not None and (abs(rate[0]) > 1e-6 or abs(rate[2]) > 1e-6):
                reasons.append('unsupported_rotor_rate_axis:'+name)
            continue
        if fields.get('AttachParent') != (None if name == _BODY else _BODY):
            reasons.append('unsupported_attachment:'+name)
        if fields.get('AttachSocketName') is not None:
            reasons.append('unsupported_attachment_socket:'+name)
        if any(fields.get(f) is True for f in ('bAbsoluteLocation', 'bAbsoluteRotation', 'bAbsoluteScale')):
            reasons.append('absolute_component_transform:'+name)
        scale = fields.get('RelativeScale3D')
        if scale is not None:
            _finite_vector(scale)
        if scale is not None and any(v <= 0 or v > 100 for v in scale):
            reasons.append('unsupported_scale:'+name)
        if name == _BODY and scale is not None and max(scale)-min(scale) > 1e-6:
            reasons.append('nonuniform_root_scale')
        if name in _PROPS:
            if scale is not None and any(abs(v-1) > 1e-6 for v in scale):
                reasons.append('nonunit_propeller_scale:'+name)
            rotation = fields.get('RelativeRotation')
            if rotation is not None:
                _finite_vector(rotation)
            if rotation is not None and (abs(rotation[0]) > 1e-5 or abs(rotation[2]) > 1e-5):
                reasons.append('non_yaw_propeller_rotation:'+name)
        if name in (_BODY,)+_PROPS:
            if fields.get('StaticMesh') != (_BODY_MESH if name == _BODY else _PROP_MESH):
                reasons.append('unrecognized_mesh:'+name)
            body = fields.get('BodyInstance')
            if body and body['collisionEnabled'] != 'QueryAndPhysics':
                reasons.append('unsupported_collision_enabled:'+name)
        if name in _CAMERAS and fields.get('ChildActor') is not None:
            if fields['ChildActor'].get('objectPath') is None:
                reasons.append('unresolved_child_actor_reference:'+name)
    return sorted(set(reasons))


def _missing_fields(actor, components):
    missing = ['Actor.'+field for field in _ACTOR_FIELDS if field not in actor]
    for name in (_BODY,)+_PROPS+_CAMERAS+_ROTATIONS:
        required = _ROTATION_FIELDS if name in _ROTATIONS else _SCENE_FIELDS
        if name in (_BODY,)+_PROPS:
            required += _MESH_FIELDS
        if name in _CAMERAS:
            required += ('ChildActor',)
        fields = components.get(name, {}).get('fields', {})
        missing.extend(name+'.'+field for field in required if field not in fields)
    return missing


def parse_component_snapshot(actor_path, raw_log_text):
    """Parse complete accumulated increments, rejecting malformed/mixed output.

    Missing fields and unsupported hierarchies are returned with ineligible
    states. Duplicate fields (even equal ones) reject an ambiguous capture.
    """
    path = _actor_path(actor_path)
    actor = {}
    components = {}
    count = 0
    for cls, obj, field, raw in _lines(raw_log_text):
        count += 1
        if count > 512 or field not in _ALL_FIELDS:
            raise ValueError('Unexpected or excessive component assignments')
        if obj == path:
            if cls != _ACTOR_CLASS or field not in _ACTOR_FIELDS:
                raise ValueError('Unexpected Pawn identity assignment')
            fields = actor
        else:
            if not obj.startswith(path+'.'):
                raise ValueError('Foreign actor in component log')
            name = obj[len(path)+1:]
            if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,127}', name):
                raise ValueError('Unsupported nested object in component log')
            component = components.setdefault(name, dict(className=cls, objectPath=obj, fields={}))
            if component['className'] != cls or field in _ACTOR_FIELDS:
                raise ValueError('Inconsistent component class/property')
            allowed = (_SCENE_FIELDS+_MESH_FIELDS if cls == 'StaticMeshComponent' else
                       _SCENE_FIELDS+('ChildActor',) if cls == 'ChildActorComponent' else
                       _ROTATION_FIELDS if cls == 'RotatingMovementComponent' else None)
            if allowed is not None and field not in allowed:
                raise ValueError('Property incompatible with reflected component class')
            fields = component['fields']
        if field in fields:
            raise ValueError('Duplicate runtime property assignment')
        fields[field] = _value(field, raw)
    missing = _missing_fields(actor, components)
    result = dict(schemaVersion=1, actorPath=path, actor=actor, components=components,
                  assignmentCount=count, missingFields=missing,
                  coverage=dict(expectedSceneComponents=10, expectedRotatingComponents=4,
                                observedComponentCount=len(components),
                                auditedMeshNames=list((_BODY,)+_PROPS),
                                childActorContentsInspected=False,
                                allUnderlyingPhysicsShapesVerified=False),
                  units=dict(relativeLocation='Unreal centimetres', rotation='Pitch,Yaw,Roll degrees'),
                  executionEligible=False, acceptedAsCompletionEvidence=False,
                  limitations=['Sequential reflected properties are not an atomic physics snapshot.',
                               'Root RelativeLocation/Rotation describe world pose; not a body mesh offset.',
                               'Child actor internals and native per-shape/weld collision state are unobserved.',
                               'Visual rotation rate is not motor armed state or proof of actuator thrust.'])
    reasons = _unsupported(result)
    result['childActorReferences'] = {name: components.get(name, {}).get('fields', {}).get('ChildActor')
                                      for name in _CAMERAS}
    result['unsupportedReasons'] = reasons
    result['bindingEligible'] = not missing and not reasons
    result['state'] = 'incomplete' if missing else 'unsupported' if reasons else 'bound_diagnostic'
    return result


def envelope_bindings(snapshot):
    """Audited mesh template keys in body-reference UE axes, metres, XYZW."""
    if (not isinstance(snapshot, dict) or snapshot.get('bindingEligible') is not True or
            snapshot.get('state') != 'bound_diagnostic' or snapshot.get('missingFields') or
            _missing_fields(snapshot.get('actor', {}), snapshot.get('components', {})) or
            _unsupported(snapshot)):
        raise ValueError('Runtime component snapshot cannot supply envelope bindings')
    components = snapshot['components']
    _actor_path(snapshot.get('actorPath'))
    root_scale = components[_BODY]['fields']['RelativeScale3D']
    result = {_BODY+'_GEN_VARIABLE': dict(translationMeters=[0.0, 0.0, 0.0],
                  rotationXYZW=[0.0, 0.0, 0.0, 1.0], scale=list(root_scale),
                  provenance='runtime_GETALL_root_identity_in_body_reference; world_pose_excluded')}
    for name in _PROPS:
        fields = components[name]['fields']
        _finite_vector(fields['RelativeLocation'])
        result[name+'_GEN_VARIABLE'] = dict(
            translationMeters=[v*s/100 for v, s in zip(fields['RelativeLocation'], root_scale)],
            rotationXYZW=[0.0, 0.0, 0.0, 1.0],
            scale=[a*b for a, b in zip(root_scale, fields['RelativeScale3D'])],
            rotorAxisComponent=[0.0, 0.0, 1.0],
            provenance='runtime_GETALL_direct_body_attachment; uniform_root_scale; '
                       'local_Z_full_360_sweep_makes_current_yaw_phase_irrelevant')
    return result


def parse_camera_glyph(actor_path, raw_log_text):
    """Classify the sole inventoried camera debug primitive from exact reads.

    Inventory discovery is a separate collector prerequisite. This function
    does not infer that other components are absent and does not verify native
    physics shapes. Hidden status alone never removes a collision object.
    """
    if (not isinstance(actor_path, str) or len(actor_path) > 240 or
            not _CAMERA_PATH.fullmatch(actor_path)):
        raise ValueError('Unsupported or unsafe exact child camera path')
    required = ('StaticMesh', 'BodyInstance', 'bHiddenInGame', 'bVisible')
    properties = {}
    for cls, obj, field, raw in _lines(raw_log_text):
        if cls != 'StaticMeshComponent' or obj != actor_path+'.LookAtGlyph':
            raise ValueError('Foreign actor or primitive in camera glyph log')
        if field not in required or field in properties:
            raise ValueError('Unexpected or duplicate camera glyph property')
        properties[field] = _value(field, raw)
    if set(properties) != set(required):
        raise ValueError('Incomplete camera glyph properties')
    disabled = (properties['StaticMesh'] == "StaticMesh'/Engine/BasicShapes/Cone.Cone'" and
                properties['BodyInstance']['collisionEnabled'] == 'NoCollision' and
                properties['BodyInstance']['collisionProfileName'] == 'NoCollision' and
                properties['bHiddenInGame'] is True and properties['bVisible'] is False)
    return dict(schemaVersion=1, actorPath=actor_path,
                componentPath=actor_path+'.LookAtGlyph', properties=properties,
                excludedFromActiveSimulationEnvelope=disabled,
                reason='runtime_disabled_debug_glyph' if disabled else 'glyph_exclusion_conditions_not_met',
                scope='runtime_reflected_disabled_debug_glyph_only; inventory_coverage_verified_separately',
                underlyingPhysicsShapesVerified=False,
                executionEligible=False, acceptedAsCompletionEvidence=False)
