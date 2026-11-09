"""Run in airsim_drl (3.8). Read-only capture: no vehicle/camera mutation APIs."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import time
import uuid
import sys
if __package__:
    from .geometry import alignment, intrinsics
    from .configuration import CONTEXT_KEYS
    from .budgets import StorageBudgetExceeded
    from .data_lock import DataLock
else:
    from geometry import alignment, intrinsics
    from configuration import CONTEXT_KEYS
    from budgets import StorageBudgetExceeded
    from data_lock import DataLock


def _vector(value):
    return dict(x=float(value.x_val), y=float(value.y_val), z=float(value.z_val))


def _orientation(value):
    return dict(w=float(value.w_val), **_vector(value))


def read_body_estimate(client, vehicle_name):
    """Bracketing reads are asynchronous estimates, not image-synchronized truth."""
    started = time.monotonic_ns()
    try:
        state = client.getMultirotorState(vehicle_name=vehicle_name)
        finished = time.monotonic_ns()
        kinematics = state.kinematics_estimated
        return dict(available=True, source='getMultirotorState.kinematics_estimated',
            frame='airsim_ned', sensorTimestampNs=str(int(state.timestamp)),
            requestStartedMonotonicNs=started, receivedMonotonicNs=finished,
            pose=_vector(kinematics.position), orientation=_orientation(kinematics.orientation),
            linearVelocity=_vector(kinematics.linear_velocity), landedState=int(state.landed_state),
            synchronizedWithImage=False)
    except Exception as exc:
        return dict(available=False, source='getMultirotorState.kinematics_estimated',
            requestStartedMonotonicNs=started, receivedMonotonicNs=time.monotonic_ns(),
            synchronizedWithImage=False, errorType=type(exc).__name__)


def capture(output, mission_id, run_id, session_id, context, client=None, max_artifact_bytes=None,request_id=None):
    import airsim
    import numpy as np
    if (not isinstance(context, dict) or any(key not in context for key in CONTEXT_KEYS) or
        context['missionId'] != mission_id or context['runId'] != run_id):
        raise ValueError('Missing or mismatched frozen capture context')
    sensor = context['sensor']
    camera_name, vehicle_name = sensor['cameraName'], sensor['vehicleName']
    client = client or airsim.MultirotorClient(ip='127.0.0.1', timeout_value=4)
    if not client.ping():
        raise RuntimeError('AirSim RPC unavailable')
    capture_started = time.monotonic_ns()
    body_before = read_body_estimate(client, vehicle_name)
    started = time.monotonic_ns()
    frames = client.simGetImages([airsim.ImageRequest(camera_name, airsim.ImageType.Scene, False, True),
                                 airsim.ImageRequest(camera_name, airsim.ImageType.DepthPlanar, True, False)],
                                 vehicle_name=vehicle_name)
    received = time.monotonic_ns()
    if len(frames) != 2 or not frames[0].image_data_uint8:
        raise RuntimeError('Missing RGB frame')
    rgb, depth = frames
    if rgb.time_stamp <= 0 or depth.time_stamp <= 0:
        raise RuntimeError('Missing sensor timestamp')
    info = client.simGetCameraInfo(camera_name, vehicle_name=vehicle_name)
    body_after = read_body_estimate(client, vehicle_name)
    fov = float(info.fov)
    if ((rgb.width, rgb.height) != (sensor['width'], sensor['height']) or
        (depth.width, depth.height) != (sensor['width'], sensor['height']) or
        not abs(fov - sensor['horizontalFovDegrees']) <= .01):
        raise RuntimeError('Actual RGBD size/FOV does not match the frozen sensor configuration')
    oid = 'obs-' + uuid.uuid4().hex
    folder = Path(output) / oid
    image = bytes(rgb.image_data_uint8)
    depth_bytes = None
    valid_depth = len(depth.image_data_float) == depth.width * depth.height and depth.width > 0
    if valid_depth:
        values = np.array(depth.image_data_float, dtype=np.float32).reshape(depth.height, depth.width)
        valid_mask = np.isfinite(values) & (values > 0) & (values < 1000)
        valid_depth = bool(valid_mask.any())
        if valid_depth:
            buffer = io.BytesIO()
            np.save(buffer, values, allow_pickle=False)
            depth_bytes = buffer.getvalue()
    pos, rot = rgb.camera_position, rgb.camera_orientation
    depth_pos, depth_rot = depth.camera_position, depth.camera_orientation
    packet = dict(schemaVersion='3.0', observationId=oid, sourceMode='airsim_live',
        clockSessionId=session_id, clockDomain='airsim_sensor_ns+host_monotonic_ns',
        sensorTimestampNs=str(int(rgb.time_stamp)), depthTimestampNs=str(int(depth.time_stamp)),
        sensorSkewNs=abs(int(rgb.time_stamp)-int(depth.time_stamp)),
        receivedMonotonicNs=received, requestStartedMonotonicNs=started, requestDurationNs=received-started,
        pose=dict(x=pos.x_val, y=pos.y_val, z=pos.z_val),
        orientation=dict(w=rot.w_val, x=rot.x_val, y=rot.y_val, z=rot.z_val), frame='airsim_ned',
        depthPose=dict(x=depth_pos.x_val,y=depth_pos.y_val,z=depth_pos.z_val),
        depthOrientation=dict(w=depth_rot.w_val,x=depth_rot.x_val,y=depth_rot.y_val,z=depth_rot.z_val),
        poseSource='rgb_image_response',
        bodyEstimateBefore=body_before, bodyEstimateAfter=body_after,
        cameraExtrinsics=dict(state='unknown', reason='no_empirical_body_camera_time_alignment_or_calibration'),
        captureTiming=dict(startedMonotonicNs=capture_started, imagesReceivedMonotonicNs=received,
                           stateReadsSynchronizedWithImage=False),
        sensorProfileCheck=dict(matched=True, cameraName=camera_name, vehicleName=vehicle_name,
            scope='measured_dimensions_and_post_capture_fov_only; not calibration or scene identity'),
        intrinsics=intrinsics(rgb.width,rgb.height,fov),
        intrinsicsAssumption='horizontal FOV read after capture, square pixels, no distortion correction',
        depth=dict(available=valid_depth, type='DepthPlanar', width=depth.width, height=depth.height,
                   registeredShape=rgb.width == depth.width and rgb.height == depth.height),
        imageRef=str(folder / 'rgb.png'), depthRef=str(folder / 'depth_planar.npy') if valid_depth else None,
        sha256=hashlib.sha256(image).hexdigest(), landedState=body_after.get('landedState'),
        evidenceState='unknown', calibration='not_calibrated')
    packet.update({key: context[key] for key in CONTEXT_KEYS})
    if request_id is not None:
        packet['captureRequestId']=request_id
    for body in (body_before, body_after):
        if body.get('available'):
            body['timestampDeltaToRgbNs'] = int(body['sensorTimestampNs']) - int(rgb.time_stamp)
    if valid_depth:
        packet['depth']['validFraction'] = float(valid_mask.mean())
        packet['depthSha256'] = hashlib.sha256(depth_bytes).hexdigest()
    packet['geometryInputCheck'] = alignment(packet)
    packet['captureTiming']['packetPreparedMonotonicNs'] = time.monotonic_ns()
    packet['artifactBytes'] = 0
    for _ in range(8):
        metadata = json.dumps(packet,ensure_ascii=False,indent=2,allow_nan=False).encode('utf-8')
        total = len(image) + len(depth_bytes or b'') + len(metadata)
        if total == packet['artifactBytes']:
            break
        packet['artifactBytes'] = total
    else:
        raise RuntimeError('Could not establish exact artifact size')
    if max_artifact_bytes is not None:
        if type(max_artifact_bytes) is not int or max_artifact_bytes < total:
            raise StorageBudgetExceeded('artifact_budget_exhausted: required '+str(total)+' bytes')
    folder.mkdir(parents=True, exist_ok=False)
    (folder/'rgb.png').write_bytes(image)
    if depth_bytes is not None:
        (folder/'depth_planar.npy').write_bytes(depth_bytes)
    (folder/'metadata.json').write_bytes(metadata)
    return packet


def serve(output, mission_id, run_id, session_id,worker_id=None,data_root=None):
    if worker_id is not None:
        # EOF before activation must never create a client, lock or observation.
        activation=sys.stdin.readline(65537)
        if not activation:
            return
        if len(activation)>65536 or json.loads(activation)!=dict(kind='activate',workerId=worker_id):
            raise ValueError('Capture activation mismatch')
        expected=(Path(data_root)/'missions'/mission_id/'observations').resolve()
        if expected!=Path(output).resolve():
            raise ValueError('Capture output/data-root mismatch')
        with DataLock(expected.parent/'capture.lock'):
            import os
            print(json.dumps(dict(kind='ready',workerId=worker_id,pid=os.getpid(),missionId=mission_id,runId=run_id)),flush=True)
            _serve_requests(output,mission_id,run_id,session_id)
    else:
        _serve_requests(output,mission_id,run_id,session_id)


def _serve_requests(output,mission_id,run_id,session_id):
    import airsim
    client = airsim.MultirotorClient(ip='127.0.0.1',timeout_value=4)
    for line in sys.stdin:
        request_id = None
        try:
            if len(line) > 65536:
                raise ValueError('Capture request too large')
            request = json.loads(line)
            request_id = request['requestId']
            packet = capture(output,mission_id,run_id,session_id,request['context'],client,
                             max_artifact_bytes=request['maxArtifactBytes'],request_id=request_id)
            response = dict(requestId=request_id,packet=packet)
        except Exception as exc:
            response = dict(requestId=request_id,error=str(exc),
                errorCode='artifact_budget_exhausted' if isinstance(exc,StorageBudgetExceeded) else type(exc).__name__)
        print(json.dumps(response,allow_nan=False),flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ('output', 'mission-id', 'run-id', 'session-id'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--context-json')
    parser.add_argument('--serve', action='store_true')
    parser.add_argument('--worker-id')
    parser.add_argument('--data-root')
    args = parser.parse_args()
    try:
        if args.serve:
            if not args.worker_id or not args.data_root:
                raise ValueError('Serve mode requires a registered worker/data root')
            serve(args.output,args.mission_id,args.run_id,args.session_id,args.worker_id,args.data_root)
        else:
            if not args.context_json:
                raise ValueError('--context-json is required for one-shot capture')
            print(json.dumps(capture(args.output, args.mission_id, args.run_id, args.session_id,
                                     json.loads(args.context_json)), allow_nan=False), flush=True)
    except Exception as exc:
        print(json.dumps({'error': str(exc)}), flush=True)
        raise SystemExit(1)
