"""Offline conservative hull / continuously swept rotor reference envelopes.

The input is the bounded cooked-asset inspector's JSON, not a live Pawn.  A
component transform is T + R * (spin(axis, theta) * (S * vertex)).  Bindings are
in body-reference Unreal axes and metres.  Even supplied bindings are model
parameters, not proof that a deployed component/collision shape uses them.
"""
import hashlib
import itertools
import json
import math


def _vector(value, size=3):
    if (not isinstance(value, (list, tuple)) or len(value) != size or
            any(isinstance(v, bool) or not isinstance(v, (int, float)) or
                not math.isfinite(v) or abs(v) > 1000000 for v in value)):
        raise ValueError('Expected bounded finite geometry vector')
    return [float(v) for v in value]


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]


def _norm(a):
    return math.sqrt(_dot(a, a))


def _quaternion(value):
    q = _vector(value, 4)
    length = _norm(q)
    if abs(length - 1) > 1e-6:
        raise ValueError('Quaternion must be unit length')
    return [v / length for v in q]


def _rotate(q, vector):
    # q is XYZW; q*v*q^-1 without allocating an intermediate quaternion.
    t = [2*v for v in _cross(q[:3], vector)]
    second = _cross(q[:3], t)
    return [vector[i] + q[3]*t[i] + second[i] for i in range(3)]


def _transform(value):
    if not isinstance(value, dict):
        raise ValueError('Missing explicit component transform')
    t = _vector(value.get('translationMeters'))
    q = _quaternion(value.get('rotationXYZW'))
    s = _vector(value.get('scale'))
    if any(v <= 0 or v > 1000 for v in s):
        raise ValueError('Scale must be positive and bounded')
    provenance = value.get('provenance')
    if not isinstance(provenance, str) or not provenance.strip() or len(provenance) > 4096:
        raise ValueError('Explicit transform provenance is required')
    return t, q, s


def sweep_points(points_meters, transform, rotor_axis=None):
    """Enclose convex points through every rotor angle, with no angle sampling.

    For each vertex, Rodrigues' formula is c + u*cos(theta) + v*sin(theta).
    Coordinate extrema are c_i +/- hypot(u_i,v_i).  The 3D origin-centred
    sphere is exact for each circular orbit.  The XY cylinder uses conservative
    projected-ellipse bounds; its radius is marked as an upper bound.
    """
    if not isinstance(points_meters, (list, tuple)) or not 1 <= len(points_meters) <= 20000:
        raise ValueError('Missing or oversized point set')
    points = [_vector(p) for p in points_meters]
    translation, rotation, scale = _transform(transform)
    axis = None
    if rotor_axis is not None:
        axis = _vector(rotor_axis)
        length = _norm(axis)
        if abs(length - 1) > 1e-6:
            raise ValueError('Rotor axis must be unit length')
        axis = [v / length for v in axis]
    lows = [float('inf')]*3
    highs = [float('-inf')]*3
    xy_radius = sphere_radius = 0.0
    for point in points:
        p = [point[i]*scale[i] for i in range(3)]
        if axis is None:
            c = [translation[i]+v for i, v in enumerate(_rotate(rotation, p))]
            u = v = [0.0]*3
        else:
            parallel = [v*_dot(p, axis) for v in axis]
            perpendicular = [p[i]-parallel[i] for i in range(3)]
            c = [translation[i]+value for i, value in enumerate(_rotate(rotation, parallel))]
            u = _rotate(rotation, perpendicular)
            v = _rotate(rotation, _cross(axis, p))
        amplitudes = [math.hypot(u[i], v[i]) for i in range(3)]
        lo = [c[i]-amplitudes[i] for i in range(3)]
        hi = [c[i]+amplitudes[i] for i in range(3)]
        lows = [min(a, b) for a, b in zip(lows, lo)]
        highs = [max(a, b) for a, b in zip(highs, hi)]
        # Largest singular value of the projected 2x2 circle-to-XY matrix.
        aa = u[0]**2+v[0]**2
        bb = u[1]**2+v[1]**2
        ab = u[0]*u[1]+v[0]*v[1]
        projected_radius = math.sqrt(max(0.0, (aa+bb+math.hypot(aa-bb, 2*ab))/2))
        box_radius = math.hypot(max(abs(lo[0]), abs(hi[0])), max(abs(lo[1]), abs(hi[1])))
        orbit_sphere = math.sqrt(max(0.0, _dot(c, c)+_dot(u, u)+
                                          2*math.hypot(_dot(c, u), _dot(c, v))))
        xy_radius = max(xy_radius, min(box_radius, math.hypot(c[0], c[1])+projected_radius, orbit_sphere))
        sphere_radius = max(sphere_radius, orbit_sphere)
    return dict(aabbMeters=dict(min=lows, max=highs),
                fullYawRadiusMetersUpperBound=xy_radius,
                fullAttitudeSphereRadiusMeters=sphere_radius,
                rotationCoverage='continuous_360_degrees' if axis is not None else 'fixed_component',
                xyRadiusIsUpperBound=True,
                method='analytic_Rodrigues_coordinate_extrema; no_angle_sampling',
                pointCount=len(points))


def _merge(parts):
    return dict(aabbMeters=dict(min=[min(p['aabbMeters']['min'][i] for p in parts) for i in range(3)],
                               max=[max(p['aabbMeters']['max'][i] for p in parts) for i in range(3)]),
                aabbCoverage='fixed_body_attitude_with_continuous_rotor_sweep',
                fullYawRadiusMetersUpperBound=max(p['fullYawRadiusMetersUpperBound'] for p in parts),
                fullAttitudeSphereRadiusMeters=max(p['fullAttitudeSphereRadiusMeters'] for p in parts),
                xyRadiusIsUpperBound=True)


def _collision_points(mesh):
    collision = mesh['collision']
    elements = collision['convexElements']
    if not isinstance(elements, list) or not 1 <= len(elements) <= 128:
        raise ValueError('Missing/bounded convex elements')
    points = []
    for element in elements:
        vertices = element['vertexData']['value']
        if not isinstance(vertices, list) or not 4 <= len(vertices) <= 10000:
            raise ValueError('Invalid convex vertex count')
        e = element['transform']
        q = _quaternion(e['rotationXYZW'])
        t = _vector(e['translationCm'])
        s = _vector(e['scale'])
        if any(v <= 0 or v > 1000 for v in s):
            raise ValueError('Invalid convex transform scale')
        for vertex in vertices:
            p = _vector(vertex)
            p = _rotate(q, [p[i]*s[i] for i in range(3)])
            points.append([(p[i]+t[i])/100 for i in range(3)])
    if len(points) > 20000:
        raise ValueError('Convex point budget exceeded')
    return points


def _render_box_points(mesh):
    bounds = mesh['renderBounds']
    origin = _vector(bounds['originCm']['value'])
    extent = _vector(bounds['boxExtentCm']['value'])
    if any(v <= 0 for v in extent):
        raise ValueError('Render box extent must be positive')
    return [[(origin[i]+signs[i]*extent[i])/100 for i in range(3)]
            for signs in itertools.product((-1, 1), repeat=3)]


def _serialized(component, field):
    value = component['serializedTransform'][field]
    if value['state'] == 'recorded':
        return _vector(value['value'])
    if value['state'] != 'not_serialized' or value.get('value') is not None:
        raise ValueError('Malformed serialized transform state')
    return None


def _reference_bindings(blueprint):
    """Named hypotheses, never inferred defaults or runtime measurements."""
    body = blueprint['bodyComponent']
    if blueprint['constructionGraph'].get('bodyMeshIsSerializedConstructionRoot') is not True:
        raise ValueError('Reference model requires the audited BodyMesh construction root')
    # Hierarchical transforms could introduce shear. Do not flatten unknown or
    # nonidentity parent transforms into an invented single component FTransform.
    for field, expected in (('RelativeLocation', [0, 0, 0]), ('RelativeRotation', [0, 0, 0]),
                            ('RelativeScale3D', [1, 1, 1])):
        value = _serialized(body, field)
        if value is not None and any(abs(a-b) > 1e-7 for a, b in zip(value, expected)):
            raise ValueError('Nonidentity body template requires explicit effective bindings')
    assumptions = ['BodyMesh root effective transform is assumed identity; missing template fields are not measurements.',
                   'Every rotor is assumed to rotate about its mesh-origin local +Z axis through all angles.',
                   'Actor scale and additional construction/runtime overrides are assumed absent in this reference only.']
    identity = dict(translationMeters=[0, 0, 0], rotationXYZW=[0, 0, 0, 1], scale=[1, 1, 1],
                    provenance='explicit_reference_assumption_body_identity')
    bindings = {body['name']: identity}
    for prop in blueprint['propellerComponents']:
        location = _serialized(prop, 'RelativeLocation')
        if location is None:
            raise ValueError('Rotor location is missing; no zero-offset substitute is allowed')
        rotation = _serialized(prop, 'RelativeRotation')
        if rotation is not None and any(abs(v) > 1e-7 for v in rotation):
            raise ValueError('Nonidentity rotor rotation requires explicit effective bindings')
        scale = _serialized(prop, 'RelativeScale3D')
        if scale is None:
            scale = [1, 1, 1]
            assumptions.append(prop['name']+': effective scale is explicitly assumed unit, not read from the runtime.')
        if rotation is None:
            assumptions.append(prop['name']+': reference rotation is explicitly assumed identity; template value is absent.')
        bindings[prop['name']] = dict(translationMeters=[v/100 for v in location],
            rotationXYZW=[0, 0, 0, 1], scale=scale, rotorAxisComponent=[0, 0, 1],
            provenance='serialized_RelativeLocation_plus_explicit_axis_rotation_scale_hypotheses')
    return bindings, assumptions


def build_vehicle_envelope(asset_evidence, component_bindings=None, legacy_radius_m=0.5):
    """Build JSON-ready reference bounds; never authorise execution.

    Optional bindings map the exact body/propeller component names to explicit
    transforms as accepted by ``sweep_points``; each propeller also requires
    ``rotorAxisComponent``.  They represent effective body-relative transforms,
    including actor scale where applicable.  Provenance text is retained but is
    not promoted into proof of live transforms, collision settings or freshness.
    """
    if not isinstance(legacy_radius_m, (int, float)) or isinstance(legacy_radius_m, bool) or not math.isfinite(legacy_radius_m) or not 0 < legacy_radius_m <= 1000:
        raise ValueError('Invalid legacy radius')
    if (not isinstance(asset_evidence, dict) or asset_evidence.get('state') != 'asset_local_evidence' or
            asset_evidence.get('units') != 'Unreal_centimeters'):
        raise ValueError('Expected bounded asset-local inspector evidence')
    # Reject NaN anywhere in the supplied evidence and bind this exact JSON input.
    encoded = json.dumps(asset_evidence, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')
    if len(encoded) > 8*1024*1024:
        raise ValueError('Asset evidence exceeds budget')
    try:
        blueprint = asset_evidence['blueprint']
        body = blueprint['bodyComponent']
        props = blueprint['propellerComponents']
        if not isinstance(props, list) or not 1 <= len(props) <= 32:
            raise ValueError('Missing/bounded propeller components')
        names = [body['name']]+[p['name'] for p in props]
        if any(not isinstance(n, str) or not n or len(n) > 256 for n in names) or len(set(names)) != len(names):
            raise ValueError('Invalid/duplicate component names')
        if component_bindings is None:
            bindings, assumptions = _reference_bindings(blueprint)
            basis = 'explicit_template_reference_hypotheses'
        else:
            if not isinstance(component_bindings, dict) or set(component_bindings) != set(names):
                raise ValueError('Explicit bindings must cover exactly the inspected components')
            bindings = component_bindings
            assumptions = ['Caller-supplied effective transforms/axes are model parameters; runtime verification is external.']
            basis = 'explicit_effective_parameter_reference'
        meshes = asset_evidence['assetLocal']
        body_collision = _collision_points(meshes['body'])
        prop_collision = _collision_points(meshes['propeller'])
        body_render = _render_box_points(meshes['body'])
        prop_render = _render_box_points(meshes['propeller'])
        components = []
        for index, name in enumerate(names):
            transform = bindings[name]
            axis = transform.get('rotorAxisComponent') if index else None
            if index and axis is None:
                raise ValueError('Every rotor requires an explicit spin axis')
            collision = sweep_points(prop_collision if index else body_collision, transform, axis)
            render = sweep_points(prop_render if index else body_render, transform, axis)
            components.append(dict(name=name, kind='rotor' if index else 'body',
                transform=dict(translationMeters=_vector(transform['translationMeters']),
                    rotationXYZW=_quaternion(transform['rotationXYZW']), scale=_vector(transform['scale']),
                    rotorAxisComponent=_vector(axis) if axis is not None else None,
                    provenance=transform['provenance']),
                collisionHullSweep=collision, renderBoxSweep=render))
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError('Incomplete asset geometry or component binding: '+str(error)) from error
    hull = _merge([c['collisionHullSweep'] for c in components])
    physical = _merge([p for c in components for p in (c['collisionHullSweep'], c['renderBoxSweep'])])
    return dict(schemaVersion='1.0', state='conditional_reference_only', frame='body_reference_Unreal_axes_meters',
        sourceAssetEvidenceSha256=hashlib.sha256(encoded).hexdigest(),
        sourceFiles=json.loads(json.dumps(asset_evidence.get('sourceFiles', []))), bindingBasis=basis,
        assumptions=assumptions,
        collisionHullReference=hull, physicalBoundsReference=physical, components=components,
        legacyRadiusComparison=dict(radiusMeters=float(legacy_radius_m),
            collisionHullConflict=hull['fullYawRadiusMetersUpperBound'] > legacy_radius_m,
            physicalReferenceConflict=physical['fullYawRadiusMetersUpperBound'] > legacy_radius_m,
            comparisonScope='conditional_model_bounds_only; does_not_identify_effective_runtime_collision'),
        rotationCoverage=dict(rotors='continuous_360_degrees', bodyYaw='cylinder_radius_upper_bound',
                              bodyAttitude='origin_centred_sphere; separate_from_yaw_cylinder'),
        limitations=['Render box corners conservatively enclose asset render bounds; they are not measured physical vertices.',
            'Serialized collision hulls do not prove which shapes or collision channels are active in the deployed Pawn.',
            'Effective runtime transforms, rotor-axis/pivot bindings, additional components and binary/source correspondence remain unverified.',
            'No localisation/safety margin, contact permission, free-space evidence or swept flight path is supplied.'],
        runtimeComponentTransformsVerified=False, runtimeCollisionUsageVerified=False,
        executionEligible=False, acceptedAsCompletionEvidence=False, controlApplied=False)
