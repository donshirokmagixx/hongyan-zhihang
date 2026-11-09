"""Diagnostic pinhole geometry. AirSim camera axes: forward X, right Y, down Z."""
import math


def number(value):
    if not isinstance(value, (int,float)) or isinstance(value, bool) or not math.isfinite(value):
        raise ValueError('Expected finite number')
    return float(value)


def intrinsics(width, height, fov_degrees):
    if not isinstance(width, int) or not isinstance(height, int) or width < 2 or height < 2:
        raise ValueError('Invalid image dimensions')
    fov = number(fov_degrees)
    if not 0 < fov < 179:
        raise ValueError('Invalid horizontal FOV')
    focal = width / (2*math.tan(math.radians(fov)/2))
    return dict(width=width,height=height,fx=focal,fy=focal,cx=(width-1)/2,cy=(height-1)/2,
                fovDegrees=fov,pixelConvention='integer_pixel_centres',source='configured_pinhole')


def rotate(vector, orientation, inverse=False):
    q = [number(orientation[k]) for k in ('w','x','y','z')]
    norm = math.sqrt(sum(x*x for x in q))
    if abs(norm-1) > .01:
        raise ValueError('Invalid camera quaternion norm')
    w,x,y,z = [v/norm for v in q]
    if inverse:
        x,y,z = -x,-y,-z
    a,b,c = [number(v) for v in vector]
    return [(1-2*y*y-2*z*z)*a+(2*x*y-2*z*w)*b+(2*x*z+2*y*w)*c,
            (2*x*y+2*z*w)*a+(1-2*x*x-2*z*z)*b+(2*y*z-2*x*w)*c,
            (2*x*z-2*y*w)*a+(2*y*z+2*x*w)*b+(1-2*x*x-2*y*y)*c]


def unproject(u, v, depth_planar, camera):
    u,v,d = number(u),number(v),number(depth_planar)
    k = camera['intrinsics']
    if not 0 <= u <= k['width']-1 or not 0 <= v <= k['height']-1 or not 0 < d < 1000:
        raise ValueError('Pixel/depth outside diagnostic range')
    if camera.get('depth',{}).get('type') != 'DepthPlanar':
        raise ValueError('Only optical-axis DepthPlanar is supported')
    ray = [d, (u-k['cx'])*d/k['fx'], (v-k['cy'])*d/k['fy']]
    offset = rotate(ray,camera['orientation'])
    return dict(zip(('x','y','z'),[offset[i]+number(camera['pose'][a]) for i,a in enumerate(('x','y','z'))]))


def project(point, camera):
    relative = [number(point[a])-number(camera['pose'][a]) for a in ('x','y','z')]
    x,y,z = rotate(relative,camera['orientation'],inverse=True)
    if x <= 0:
        raise ValueError('Point behind camera')
    k = camera['intrinsics']
    return dict(u=k['cx']+k['fx']*y/x, v=k['cy']+k['fy']*z/x, depthPlanar=x)


def alignment(packet, max_skew_ns=20_000_000):
    reasons = []
    depth = packet.get('depth',{})
    k = packet['intrinsics']
    if not depth.get('available'):
        reasons.append('depth_unavailable')
    if (depth.get('width'),depth.get('height')) != (k['width'],k['height']):
        reasons.append('rgb_depth_shape_mismatch')
    skew = packet.get('sensorSkewNs')
    if type(skew) is not int or not 0 <= skew <= max_skew_ns:
        reasons.append('rgb_depth_time_skew')
    if not packet.get('depthPose') or not packet.get('depthOrientation'):
        reasons.append('depth_pose_missing')
    else:
        distance = math.sqrt(sum((number(packet['pose'][a])-number(packet['depthPose'][a]))**2 for a in ('x','y','z')))
        qa = [number(packet['orientation'][a]) for a in ('w','x','y','z')]
        qb = [number(packet['depthOrientation'][a]) for a in ('w','x','y','z')]
        na,nb = math.sqrt(sum(x*x for x in qa)),math.sqrt(sum(x*x for x in qb))
        if min(na,nb) < .99 or max(na,nb) > 1.01:
            reasons.append('invalid_camera_orientation')
        else:
            angle = math.degrees(2*math.acos(min(1,abs(sum(a*b for a,b in zip(qa,qb))/(na*nb)))))
            if distance > .02 or angle > .2:
                reasons.append('rgb_depth_pose_mismatch')
    return dict(eligible=not reasons, reasons=reasons, maxSkewNs=max_skew_ns,
                scope='pinhole input consistency; not empirical calibration or flight clearance')
