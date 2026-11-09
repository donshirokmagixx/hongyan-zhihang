"""Pure rigid transforms for an attached AirSim camera, in metres and NED.

Poses are dictionaries: ``{pose: {x, y, z}, orientation: {w, x, y, z}}``.
``simGetCameraInfo`` reports world orientation and vehicle-start NED position;
``simSetCameraPose`` accepts a transform relative to the camera actor's parent.
For the default FlyingPawn cameras this parent is a child-actor mount component,
which can already carry an offset. A settings-created camera can instead be
attached directly to the vehicle root. Both world positions must use the same
vehicle-start NED origin. With gimbal stabilization disabled::

    T_world_camera = T_world_body * T_body_mount_parent * T_api_command

Primary source audit (microsoft/AirSim, main):
* Unreal/Plugins/AirSim/Source/PIPCamera.cpp, setCameraPose/getCameraInfo:
  https://github.com/microsoft/AirSim/blob/main/Unreal/Plugins/AirSim/Source/PIPCamera.cpp
* Unreal/Plugins/AirSim/Source/NedTransform.cpp, fromRelativeNed/toLocalNed:
  https://github.com/microsoft/AirSim/blob/main/Unreal/Plugins/AirSim/Source/NedTransform.cpp
* Unreal/Plugins/AirSim/Source/PawnSimApi.cpp, createCamerasFromSettings:
  https://github.com/microsoft/AirSim/blob/main/Unreal/Plugins/AirSim/Source/PawnSimApi.cpp
* Unreal/Plugins/AirSim/Source/Vehicles/Multirotor/FlyingPawn.cpp,
  initializeForBeginPlay/getCameras (default child-actor mounts):
  https://github.com/microsoft/AirSim/blob/main/Unreal/Plugins/AirSim/Source/Vehicles/Multirotor/FlyingPawn.cpp

The camera actor receives relative location and rotation; the parent rotation
therefore rotates the mount offset as well as the optical axes. A world pose
cannot be passed directly to simSetCameraPose for restoration. Stabilized,
external, or independently reparented cameras are outside this rigid model.
This module imports no AirSim client and performs no I/O or vehicle motion.
"""

import math
from collections.abc import Mapping


_XYZ = ('x', 'y', 'z')
_WXYZ = ('w', 'x', 'y', 'z')
_QUATERNION_NORM_TOLERANCE = 0.01


def _number(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError('{} must be a finite number'.format(label))
    try:
        result = float(value)
    except (OverflowError, ValueError):
        raise ValueError('{} must be a finite number'.format(label))
    if not math.isfinite(result):
        raise ValueError('{} must be a finite number'.format(label))
    return result


def _components(value, names, label):
    if not isinstance(value, Mapping):
        raise ValueError('{} must be an object'.format(label))
    try:
        return [_number(value[name], '{}.{}'.format(label, name)) for name in names]
    except KeyError as error:
        raise ValueError('{} is missing {}'.format(label, error.args[0]))


def _position(value):
    return dict(zip(_XYZ, _components(value, _XYZ, 'position')))


def normalize_orientation(orientation):
    """Validate a wxyz quaternion and remove ordinary sensor rounding error.

    Zero and quaternions whose norm differs from one by more than 0.01 are
    rejected; silently normalizing arbitrary malformed observations could
    hide an invalid camera state. q and -q retain their signs but represent
    the same rotation in comparisons.
    """
    values = _components(orientation, _WXYZ, 'orientation')
    norm = math.hypot(*values)
    if not math.isfinite(norm) or abs(norm - 1.0) > _QUATERNION_NORM_TOLERANCE:
        raise ValueError('Invalid camera quaternion norm')
    return dict(zip(_WXYZ, (value / norm for value in values)))


def normalize_pose(value):
    """Return an independent, validated pose without changing the input."""
    if not isinstance(value, Mapping):
        raise ValueError('Pose must be an object')
    try:
        return dict(pose=_position(value['pose']),
                    orientation=normalize_orientation(value['orientation']))
    except KeyError as error:
        raise ValueError('Pose is missing {}'.format(error.args[0]))


def quaternion_multiply(left, right):
    """Compose rotations in wxyz order; right is applied before left."""
    a = normalize_orientation(left)
    b = normalize_orientation(right)
    w, x, y, z = (a[name] for name in _WXYZ)
    v, i, j, k = (b[name] for name in _WXYZ)
    return normalize_orientation(dict(
        w=w*v - x*i - y*j - z*k,
        x=w*i + x*v + y*k - z*j,
        y=w*j - x*k + y*v + z*i,
        z=w*k + x*j - y*i + z*v))


def quaternion_conjugate(orientation):
    """Return the inverse rotation of a validated unit quaternion."""
    result = normalize_orientation(orientation)
    for name in _XYZ:
        result[name] = -result[name]
    return result


def rotate_vector(position, orientation):
    """Rotate an xyz vector without translating it; return an xyz object."""
    a, b, c = _components(position, _XYZ, 'position')
    q = normalize_orientation(orientation)
    w, x, y, z = (q[name] for name in _WXYZ)
    result = dict(
        x=(1 - 2*y*y - 2*z*z)*a + (2*x*y - 2*z*w)*b + (2*x*z + 2*y*w)*c,
        y=(2*x*y + 2*z*w)*a + (1 - 2*x*x - 2*z*z)*b + (2*y*z - 2*x*w)*c,
        z=(2*x*z - 2*y*w)*a + (2*y*z + 2*x*w)*b + (1 - 2*x*x - 2*y*y)*c)
    return _position(result)


def body_to_relative(body, camera):
    """Recover physical body-to-camera extrinsics from two world poses.

    The supplied observations must describe the same instant and NED origin.
    This is not necessarily an API-writeable camera transform: the camera actor
    may have an intermediate parent mount. Use camera_command_for_world with a
    separately established mount-parent transform before writing an API pose.
    """
    body, camera = normalize_pose(body), normalize_pose(camera)
    inverse = quaternion_conjugate(body['orientation'])
    delta = dict((name, camera['pose'][name] - body['pose'][name]) for name in _XYZ)
    return dict(pose=rotate_vector(delta, inverse),
                orientation=quaternion_multiply(inverse, camera['orientation']))


def relative_to_world(body, relative):
    """Compose two physical rigid transforms; this does not imply an API parent."""
    body, relative = normalize_pose(body), normalize_pose(relative)
    offset = rotate_vector(relative['pose'], body['orientation'])
    return dict(pose=_position(dict((name, body['pose'][name] + offset[name]) for name in _XYZ)),
                orientation=quaternion_multiply(body['orientation'], relative['orientation']))


def infer_mount_parent(body_world, camera_world, last_api_command):
    """Infer P in W_camera = B_world * P * C_api from a known applied command.

    The command must already have been applied, and the two world poses must
    describe the same stationary body and unchanged rigid attachment. This pure
    algebra alone cannot prove application, timing, or mount stability; callers
    must retain the observations and independently verify the restoration.
    """
    body_camera = body_to_relative(body_world, camera_world)
    identity = dict(pose=dict(x=0., y=0., z=0.),
                    orientation=dict(w=1., x=0., y=0., z=0.))
    inverse_command = body_to_relative(last_api_command, identity)
    return relative_to_world(body_camera, inverse_command)


def camera_command_for_world(body_world, mount_parent, desired_world):
    """Return C = inverse(B_world * P_mount) * W_desired for a rigid mount.

    mount_parent maps the API parent into the body frame. It must come from a
    verified attachment configuration or a recorded applied-command/readback
    calibration; body-to-camera extrinsics are not an interchangeable value.
    """
    parent_world = relative_to_world(body_world, mount_parent)
    return body_to_relative(parent_world, desired_world)


def orientation_for_world_angles(body, yaw_degrees, pitch_degrees, position_relative):
    """Return a relative camera pose for absolute NED yaw/pitch and zero roll.

    Yaw is bounded to [-180, 180] and pitch to [-85, 85]. Pitch follows
    AirSim's to_quaternion convention: negative angles look down. The mount
    position is copied unchanged in body coordinates. No vehicle pose is set.
    """
    body = normalize_pose(body)
    yaw = _number(yaw_degrees, 'yawDegrees')
    pitch = _number(pitch_degrees, 'pitchDegrees')
    if not -180 <= yaw <= 180:
        raise ValueError('yawDegrees must be between -180 and 180')
    if not -85 <= pitch <= 85:
        raise ValueError('pitchDegrees must be between -85 and 85')
    yaw, pitch = math.radians(yaw) / 2, math.radians(pitch) / 2
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
    world = dict(w=cy*cp, x=-sy*sp, y=cy*sp, z=sy*cp)
    return dict(pose=_position(position_relative),
                orientation=quaternion_multiply(quaternion_conjugate(body['orientation']), world))


def compare_poses(expected, actual, position_tolerance_m=0.02, orientation_tolerance_degrees=0.2):
    """Compare poses using Euclidean distance and shortest rotation angle.

    Tolerances are finite, nonnegative, and inclusive. Quaternion sign is
    irrelevant. The returned errors can be recorded alongside the decision.
    """
    expected, actual = normalize_pose(expected), normalize_pose(actual)
    position_tolerance_m = _number(position_tolerance_m, 'positionToleranceMeters')
    orientation_tolerance_degrees = _number(orientation_tolerance_degrees,
                                         'orientationToleranceDegrees')
    if position_tolerance_m < 0 or not 0 <= orientation_tolerance_degrees <= 180:
        raise ValueError('Pose tolerances must be nonnegative; angle tolerance must not exceed 180')
    distance = math.hypot(*(actual['pose'][name] - expected['pose'][name] for name in _XYZ))
    _number(distance, 'positionErrorMeters')
    difference = quaternion_multiply(quaternion_conjugate(expected['orientation']), actual['orientation'])
    angle = math.degrees(2 * math.atan2(math.hypot(*(difference[name] for name in _XYZ)),
                                      abs(difference['w'])))
    return dict(matches=distance <= position_tolerance_m and angle <= orientation_tolerance_degrees,
                positionErrorMeters=distance, orientationErrorDegrees=angle,
                positionToleranceMeters=position_tolerance_m,
                orientationToleranceDegrees=orientation_tolerance_degrees)
