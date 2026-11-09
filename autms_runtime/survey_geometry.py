"""Read-only, bounded DepthPlanar proposals from a recorded camera image.

AirSim camera coordinates are X forward, Y right, Z down. The recorded camera
quaternion (w, x, y, z) rotates camera vectors into world airsim_ned. DepthPlanar
stores camera-forward X, not Euclidean ray length. No body estimate is used.

These are pinhole image-depth suggestions, not calibrated geometry, an occlusion
certificate, a region update, or flight clearance. Numpy is imported only when
``build_geometry`` runs, so importing this module adds no runtime dependency.
"""
import itertools
import math


_MAX_POINTS = 1500
_MAX_CANDIDATES = 32
_MAX_PIXELS = 4_194_304
_DEFAULTS = dict(maxPoints=1500, minDepthMeters=0.05, maxDepthMeters=150.0,
                 depthUncertaintyMeters=0.25, pixelMargin=0.5)
_FLAGS = dict(reviewState='pending', executionEligible=False, controlApplied=False)


def _number(value, name, lower=None, upper=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(name + ' must be a finite number')
    try:
        result = float(value)
    except (OverflowError, ValueError):
        raise ValueError(name + ' must be a finite number') from None
    if (not math.isfinite(result) or (lower is not None and result < lower) or
            (upper is not None and result > upper)):
        raise ValueError(name + ' is outside the supported range')
    return result


def _vector(value, name):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(name + ' must contain three world NED coordinates')
    return [_number(v, name, -1_000_000, 1_000_000) for v in value]


def _options(options):
    if options is None:
        options = {}
    if not isinstance(options, dict) or set(options) - (set(_DEFAULTS) | {'candidateVolumes'}):
        raise ValueError('Unknown survey geometry options')
    result = dict(_DEFAULTS, **{k: v for k, v in options.items() if k in _DEFAULTS})
    if type(result['maxPoints']) is not int or not 1 <= result['maxPoints'] <= _MAX_POINTS:
        raise ValueError('maxPoints must be an integer from 1 to 1500')
    for name, lower, upper in (('minDepthMeters', 0, 999), ('maxDepthMeters', 0.01, 1000),
                               ('depthUncertaintyMeters', 0.01, 10), ('pixelMargin', 0.5, 4)):
        result[name] = _number(result[name], name, lower, upper)
    if result['minDepthMeters'] >= result['maxDepthMeters']:
        raise ValueError('minDepthMeters must be below maxDepthMeters')
    candidates = options.get('candidateVolumes', [])
    if not isinstance(candidates, list) or len(candidates) > _MAX_CANDIDATES:
        raise ValueError('candidateVolumes must contain at most 32 AABBs')
    boxes, identifiers = [], set()
    for candidate in candidates:
        if not isinstance(candidate, dict) or set(candidate) != {'id', 'min', 'max'}:
            raise ValueError('Each candidate volume requires only id, min and max')
        identifier = candidate['id']
        if (not isinstance(identifier, str) or not 1 <= len(identifier) <= 100 or
                any(ord(c) < 32 for c in identifier) or identifier in identifiers):
            raise ValueError('Candidate ids must be unique short strings')
        identifiers.add(identifier)
        low, high = _vector(candidate['min'], 'min'), _vector(candidate['max'], 'max')
        if any(not 0 < b-a <= 1000 for a, b in zip(low, high)):
            raise ValueError('Candidate extents must be positive and at most 1000 meters')
        boxes.append(dict(id=identifier, min=low, max=high))
    return result, boxes


def _camera(packet):
    if not isinstance(packet, dict):
        raise ValueError('packet must be an object')
    k = packet.get('intrinsics')
    if not isinstance(k, dict):
        raise ValueError('Missing camera intrinsics')
    width, height = k.get('width'), k.get('height')
    if (type(width) is not int or type(height) is not int or
            not 2 <= width <= 4096 or not 2 <= height <= 4096 or width*height > _MAX_PIXELS):
        raise ValueError('Unsupported image dimensions')
    intrinsics = dict(width=width, height=height)
    for key in ('fx', 'fy'):
        intrinsics[key] = _number(k.get(key), key, 0.000001, 10_000_000)
    intrinsics['cx'] = _number(k.get('cx'), 'cx', 0, width-1)
    intrinsics['cy'] = _number(k.get('cy'), 'cy', 0, height-1)
    has_depth_pose = 'depthPose' in packet or 'depthOrientation' in packet
    position = packet.get('depthPose' if has_depth_pose else 'pose')
    orientation = packet.get('depthOrientation' if has_depth_pose else 'orientation')
    if not isinstance(position, dict) or not isinstance(orientation, dict):
        raise ValueError('Missing paired recorded camera pose and orientation')
    position = {a: _number(position.get(a), 'camera pose', -1_000_000, 1_000_000)
                for a in ('x', 'y', 'z')}
    quaternion = [_number(orientation.get(a), 'camera quaternion', -1.01, 1.01)
                  for a in ('w', 'x', 'y', 'z')]
    norm = math.sqrt(sum(v*v for v in quaternion))
    if abs(norm-1) > 0.01:
        raise ValueError('Camera quaternion must have unit norm within 0.01')
    w, x, y, z = [v/norm for v in quaternion]
    rotation = [[1-2*y*y-2*z*z, 2*x*y-2*z*w, 2*x*z+2*y*w],
                [2*x*y+2*z*w, 1-2*x*x-2*z*z, 2*y*z-2*x*w],
                [2*x*z-2*y*w, 2*y*z+2*x*w, 1-2*x*x-2*y*y]]
    depth = packet.get('depth')
    reasons = []
    if packet.get('frame') != 'airsim_ned':
        reasons.append('unsupported_coordinate_frame')
    if not isinstance(depth, dict) or depth.get('type') != 'DepthPlanar':
        reasons.append('unsupported_depth_type')
    if not isinstance(depth, dict) or depth.get('available') is not True:
        reasons.append('depth_unavailable')
    if not isinstance(depth, dict) or (depth.get('width'), depth.get('height')) != (width, height):
        reasons.append('depth_metadata_shape_mismatch')
    if isinstance(depth, dict) and depth.get('registeredShape') is False:
        reasons.append('depth_intrinsics_registration_unknown')
    if k.get('pixelConvention', 'integer_pixel_centres') != 'integer_pixel_centres':
        reasons.append('unsupported_pixel_convention')
    return dict(pose=position, orientation=dict(zip(('w', 'x', 'y', 'z'), (w, x, y, z))),
                poseSource='depth_image_response' if has_depth_pose else 'recorded_camera_pose',
                intrinsics=intrinsics), rotation, reasons


def _world_points(np, depths, us, vs, k, rotation, origin):
    rays = np.column_stack((depths, (us-k['cx'])*depths/k['fx'],
                            (vs-k['cy'])*depths/k['fy']))
    return rays @ rotation.T + origin


def _candidate(np, box, depths, valid, k, rotation, origin, options, input_reasons):
    result = dict(box, status='unknown', reasons=list(input_reasons), **_FLAGS)
    if input_reasons:
        return result
    corners = np.asarray(list(itertools.product(*zip(box['min'], box['max']))), dtype=float)
    camera_corners = (corners-origin) @ rotation
    if np.any(camera_corners[:, 0] <= 1e-9):
        result['reasons'] = ['candidate_not_fully_in_front_of_camera']
        return result
    xs = camera_corners[:, 0]
    us = k['cx'] + k['fx']*camera_corners[:, 1]/xs
    vs = k['cy'] + k['fy']*camera_corners[:, 2]/xs
    if (us.min() < 0 or us.max() > k['width']-1 or
            vs.min() < 0 or vs.max() > k['height']-1):
        result['reasons'] = ['candidate_corner_outside_image']
        return result
    margin = options['pixelMargin']
    u0, u1 = math.floor(float(us.min())-margin), math.ceil(float(us.max())+margin)
    v0, v1 = math.floor(float(vs.min())-margin), math.ceil(float(vs.max())+margin)
    if u0 < 0 or v0 < 0 or u1 >= k['width'] or v1 >= k['height']:
        result['reasons'] = ['candidate_pixel_margin_outside_image']
        return result
    patch = depths[v0:v1+1, u0:u1+1]
    valid_patch = valid[v0:v1+1, u0:u1+1]
    near, far = float(xs.min()), float(xs.max())
    result['evidence'] = dict(pixelBoundsInclusive=[u0, v0, u1, v1],
        pixelCount=int(patch.size), validPixelCount=int(valid_patch.sum()),
        nearestCandidateForwardMeters=near, farthestCandidateForwardMeters=far,
        requiredDepthBeyondMeters=far+options['depthUncertaintyMeters'],
        method='all_pixels_in_corner_projection_rectangle_with_margin')
    if not bool(valid_patch.all()):
        result['reasons'] = ['invalid_depth_in_projection_rectangle']
        return result
    minimum = float(patch.min())
    result['evidence']['minimumObservedDepthMeters'] = minimum
    if minimum > far+options['depthUncertaintyMeters']:
        result.update(status='supported', reasons=['all_projected_pixels_have_depth_beyond_candidate'])
        return result
    # A foreground surface merely hides the box. Only an observed surface point
    # actually inside the world AABB supplies "blocked" depth evidence.
    potential = (patch >= near) & (patch <= far)
    rows, cols = np.nonzero(potential)
    if rows.size:
        points = _world_points(np, patch[rows, cols], cols+u0, rows+v0, k, rotation, origin)
        inside = np.all((points >= np.asarray(box['min'])) & (points <= np.asarray(box['max'])), axis=1)
        if bool(inside.any()):
            first = int(np.flatnonzero(inside)[0])
            result['evidence'].update(visibleSurfaceIntersectionCount=int(inside.sum()),
                                     exampleSurfacePointNed=points[first].tolist())
            result.update(status='blocked', reasons=['visible_depth_surface_inside_candidate'])
            return result
    result['reasons'] = ['foreground_occlusion_or_insufficient_depth_clearance']
    return result


def build_geometry(packet, depth_array, options=None):
    """Return JSON-ready surface samples and review-only world-NED AABB proposals.

    ``packet`` follows capture_worker camera metadata: frame, intrinsics, depth,
    pose/orientation and preferably depthPose/depthOrientation. The paired depth
    camera pose takes precedence over the RGB camera fields. ``depth_array`` is
    a real numeric [height, width] array in meters. Invalid depth *pixels* remain
    unknown; malformed metadata, arrays and options raise ValueError.

    Options (no others accepted): maxPoints=1500 (1..1500), minDepthMeters=0.05
    (0..999), maxDepthMeters=150 (above min, <=1000), depthUncertaintyMeters=0.25
    (0.01..10), pixelMargin=0.5 (0.5..4), candidateVolumes=[] (<=32 objects with
    only unique id, min:[x,y,z], max:[x,y,z]; coordinates +/-1e6, extents <=1000).
    Valid depths are strictly between the configured depth limits. No candidate
    is generated implicitly, no inputs are mutated, and every result remains
    pending review and ineligible for execution or control.
    """
    import numpy as np

    settings, boxes = _options(options)
    camera, matrix, reasons = _camera(packet)
    k = camera['intrinsics']
    try:
        raw_depths = np.asarray(depth_array)
    except (TypeError, ValueError, OverflowError):
        raise ValueError('depth_array must be a real numeric image') from None
    if (raw_depths.ndim != 2 or raw_depths.shape != (k['height'], k['width']) or
            raw_depths.dtype.kind not in 'fiu'):
        raise ValueError('depth_array must match camera height/width and contain real numbers')
    depths = raw_depths.astype(np.float64, copy=False)
    valid = (np.isfinite(depths) & (depths > settings['minDepthMeters']) &
             (depths < settings['maxDepthMeters']))
    valid_indices = np.flatnonzero(valid)
    values = depths.flat[valid_indices]
    count = int(valid_indices.size)
    stats = dict(width=k['width'], height=k['height'], pixelCount=int(depths.size),
                 validPixelCount=count, invalidPixelCount=int(depths.size)-count,
                 validFraction=count/int(depths.size),
                 minMeters=float(values.min()) if count else None,
                 maxMeters=float(values.max()) if count else None,
                 meanMeters=float(values.mean()) if count else None)
    origin = np.asarray([camera['pose'][a] for a in ('x', 'y', 'z')], dtype=float)
    rotation = np.asarray(matrix, dtype=float)
    surface_points, bounds = [], None
    if count and not reasons:
        selected = valid_indices[np.linspace(0, count-1, min(count, settings['maxPoints']), dtype=int)]
        rows, cols = np.divmod(selected, k['width'])
        samples = depths[rows, cols]
        points = _world_points(np, samples, cols, rows, k, rotation, origin)
        if not bool(np.isfinite(points).all()):
            raise ValueError('Unprojected camera coordinates are not finite')
        surface_points = [dict(pointNed=p.tolist(), pixel=[int(u), int(v)], depthPlanarMeters=float(d))
                          for p, u, v, d in zip(points, cols, rows, samples)]
        bounds = dict(min=points.min(axis=0).tolist(), max=points.max(axis=0).tolist())
    return dict(schemaVersion='1.0', frame='airsim_ned', depthType='DepthPlanar', camera=camera,
        options=settings, inputCheck=dict(supported=not reasons, reasons=reasons), depthStatistics=stats,
        surfacePoints=surface_points,
        surfaceSummary=dict(sampleCount=len(surface_points), sampleBoundsNed=bounds,
            sampling='evenly_spaced_valid_pixel_indices; preview_only'),
        candidateVolumes=[_candidate(np, box, depths, valid, k, rotation, origin, settings, reasons)
                          for box in boxes],
        assumptions=['Configured pinhole intrinsics; no empirical calibration or distortion correction.',
            'Depth uncertainty is declared, not measured or calibrated.',
            'Pixel samples cannot certify subpixel rays, hidden geometry, dynamic scenes or collision clearance.',
            'Blocked means an observed depth surface intersects the candidate; not a certified 3D collision.'],
        **_FLAGS)
