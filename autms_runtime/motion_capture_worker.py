"""Read-only RGBD worker for one bounded airborne checkpoint. Python 3.8+.

This process never acquires flight control or changes camera/vehicle state.
Its packet proves a recorded observation, not target identity or task success.
"""
import argparse
import copy
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import struct
import sys
import time
import uuid
import zlib

if __package__:
    from .budgets import StorageBudgetExceeded
    from .configuration import CONTEXT_KEYS
    from .data_lock import DataLock
    from .environment_probe import scene_process
    from .geometry import alignment, intrinsics
    from .vertical_guard import _binding, _point
else:
    # Module execution (-m) is the supported production entry point.
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from autms_runtime.budgets import StorageBudgetExceeded
    from autms_runtime.configuration import CONTEXT_KEYS
    from autms_runtime.data_lock import DataLock
    from autms_runtime.environment_probe import scene_process
    from autms_runtime.geometry import alignment, intrinsics
    from autms_runtime.vertical_guard import _binding, _point

_RUN=re.compile(r'vertical-[a-f0-9]{32}')
_ID=re.compile(r'[A-Za-z0-9_.:-]{1,160}')
_SHA=re.compile(r'[a-f0-9]{64}')
_CONTEXT=tuple(key for key in CONTEXT_KEYS if key!='missionId')
MAX_ARTIFACT_BYTES=16*1024*1024


def _id(value,name):
    if not isinstance(value,str) or not _ID.fullmatch(value):raise ValueError('Invalid '+name)
    return value


def _run(value):
    if not isinstance(value,str) or not _RUN.fullmatch(value):raise ValueError('Invalid motion run identity')
    return value


def _stamp(value,name):
    if (not isinstance(value,str) or not re.fullmatch(r'[1-9][0-9]{0,19}',value) or int(value)>=2**64):
        raise ValueError('Invalid '+name)
    return int(value)


def output_folder(data_root,run_id):
    root=Path(data_root).resolve();folder=(root/'motion_captures'/_run(run_id)).resolve();folder.relative_to(root)
    return folder


def _atomic(path,raw):
    temp=path.with_suffix(path.suffix+'.tmp')
    with temp.open('xb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    temp.replace(path)


def _vector(value):return dict(x=float(value.x_val),y=float(value.y_val),z=float(value.z_val))


def _orientation(value):return dict(w=float(value.w_val),**_vector(value))


def _body(client,vehicle):
    began=time.monotonic_ns();state=client.getMultirotorState(vehicle_name=vehicle)
    api=client.isApiControlEnabled(vehicle_name=vehicle);ended=time.monotonic_ns()
    k=state.kinematics_estimated;velocity=_vector(k.linear_velocity)
    return dict(available=True,source='getMultirotorState.kinematics_estimated',frame='vehicle_local_ned',
        sensorTimestampNs=str(int(state.timestamp)),pose=_vector(k.position),orientation=_orientation(k.orientation),
        linearVelocity=velocity,speedMetersPerSecond=math.sqrt(sum(v*v for v in velocity.values())),
        landedState=int(state.landed_state),apiControl=api,requestStartedMonotonicNs=began,
        receivedMonotonicNs=ended,synchronizedWithImage=False)


def _check_body(body,window):
    _stamp(body['sensorTimestampNs'],'body timestamp');p=_point(body['pose']);origin=window['origin']
    q=body['orientation'];norm=sum(float(q[k])**2 for k in ('w','x','y','z'))
    speed=body['speedMetersPerSecond'];tilt=math.degrees(math.acos(max(-1.,min(1.,1-2*(q['x']**2+q['y']**2)))))
    if (body['landedState']!=1 or body['apiControl'] is not True or not math.isfinite(speed) or speed>.05 or
        not math.isfinite(norm) or abs(norm-1.)>.01 or tilt>15. or
        math.hypot(p['x']-origin['x']-.4,p['y']-origin['y'])>.05+1e-9 or
        not 2.6-1e-9<=origin['z']-p['z']<=3.+1e-9 or abs(p['z']-window['anchorZ'])>.15+1e-9):
        raise ValueError('Capture requires stationary airborne checkpoint support and API ownership')


def _window(window,run_id):
    if not isinstance(window,dict):raise ValueError('Frozen checkpoint window required')
    result=copy.deepcopy(window);_id(result.get('windowId'),'window ID')
    result['binding']=_binding(result.get('binding'))
    if result['binding']['runId']!=run_id:raise ValueError('Window belongs to another motion run')
    result['origin']=_point(result.get('origin'))
    anchor=result.get('anchorZ')
    if (type(anchor) not in (int,float) or not math.isfinite(anchor) or
        not result['origin']['z']-3.<=anchor<=result['origin']['z']-2.6):raise ValueError('Invalid window hold altitude')
    if not isinstance(result.get('settingsSha256'),str) or not _SHA.fullmatch(result['settingsSha256']):
        raise ValueError('Frozen settings hash required')
    _stamp(result.get('openedSensorTimestampNs'),'window opening timestamp')
    return result


def _context(context,run_id):
    if not isinstance(context,dict) or any(key not in context for key in _CONTEXT) or context['runId']!=run_id:
        raise ValueError('Frozen motion capture context required')
    if context.get('missionId',run_id)!=run_id:raise ValueError('Motion capture cannot claim another mission')
    sensor=context.get('sensor')
    if (not isinstance(sensor,dict) or sensor.get('cameraName')!='0' or sensor.get('vehicleName')!='' or
        type(sensor.get('width')) is not int or sensor['width']!=640 or
        type(sensor.get('height')) is not int or sensor['height']!=360 or
        type(sensor.get('horizontalFovDegrees')) not in (int,float) or
        not math.isfinite(sensor['horizontalFovDegrees']) or not 0<sensor['horizontalFovDegrees']<179):
        raise ValueError('Only the frozen default-camera RGBD 640x360 profile is supported')
    json.dumps(context,allow_nan=False)
    return sensor


def _png(image,width,height):
    if len(image)>4*1024*1024 or image[:8]!=b'\x89PNG\r\n\x1a\n':raise ValueError('Invalid compressed RGB PNG')
    cursor=8;first=True;has_data=False;ended=False
    while cursor<len(image):
        if cursor+12>len(image):raise ValueError('Truncated RGB PNG')
        size=struct.unpack('>I',image[cursor:cursor+4])[0];kind=image[cursor+4:cursor+8]
        if cursor+12+size>len(image):raise ValueError('Truncated RGB PNG chunk')
        payload=image[cursor+8:cursor+8+size];crc=struct.unpack('>I',image[cursor+8+size:cursor+12+size])[0]
        if (zlib.crc32(kind+payload)&0xffffffff)!=crc:raise ValueError('RGB PNG checksum mismatch')
        if first:
            if kind!=b'IHDR' or size!=13 or struct.unpack('>II',payload[:8])!=(width,height):
                raise ValueError('RGB PNG header differs from response size')
            first=False
        has_data=has_data or kind==b'IDAT'
        cursor+=size+12
        if kind==b'IEND':ended=cursor==len(image);break
    if not has_data or not ended:raise ValueError('Incomplete RGB PNG')


def _scene_matches(workspace,bound,reader):
    current=reader(Path(workspace).resolve())
    if _binding(dict(bound,sceneGeneration=current))!=bound:raise ValueError('Capture scene generation changed')
    return current


def capture_checkpoint(workspace,data_root,run_id,owner_instance,worker_id,context,window,
                       max_artifact_bytes,request_id,client=None,scene_reader=scene_process):
    """One bounded read-only acquisition; never accepts a client-supplied pose."""
    import airsim
    import numpy as np
    run_id=_run(run_id);_id(owner_instance,'runtime owner');_id(worker_id,'worker ID');_id(request_id,'request ID')
    window=_window(window,run_id);sensor=_context(context,run_id)
    if type(max_artifact_bytes) is not int or not 1<=max_artifact_bytes<=MAX_ARTIFACT_BYTES:
        raise StorageBudgetExceeded('artifact_budget_exhausted: invalid or empty remaining budget')
    client=client or airsim.MultirotorClient(ip='127.0.0.1',port=41451,timeout_value=4)
    began=time.monotonic_ns();scene_before=_scene_matches(workspace,window['binding'],scene_reader)
    before_settings=client.getSettingsString()
    if not isinstance(before_settings,str) or hashlib.sha256(before_settings.encode('utf-8')).hexdigest()!=window['settingsSha256']:
        raise ValueError('Effective settings differ before capture')
    body_before=_body(client,sensor['vehicleName']);_check_body(body_before,window)
    requested=time.monotonic_ns()
    frames=client.simGetImages([airsim.ImageRequest('0',airsim.ImageType.Scene,False,True),
        airsim.ImageRequest('0',airsim.ImageType.DepthPlanar,True,False)],vehicle_name='')
    received=time.monotonic_ns()
    if len(frames)!=2:raise ValueError('Missing paired RGBD responses')
    rgb,depth=frames;info=client.simGetCameraInfo('0',vehicle_name='')
    body_after=_body(client,'');_check_body(body_after,window)
    after_settings=client.getSettingsString();scene_after=_scene_matches(workspace,window['binding'],scene_reader)
    if after_settings!=before_settings:raise ValueError('Effective settings changed during capture')
    if ((rgb.width,rgb.height)!=(640,360) or (depth.width,depth.height)!=(640,360) or
        not math.isfinite(float(info.fov)) or abs(float(info.fov)-sensor['horizontalFovDegrees'])>.01):
        raise ValueError('Actual RGBD dimensions or FOV differ from frozen profile')
    rgb_stamp=str(int(rgb.time_stamp));depth_stamp=str(int(depth.time_stamp))
    rgb_ns=_stamp(rgb_stamp,'RGB timestamp');depth_ns=_stamp(depth_stamp,'depth timestamp')
    if min(rgb_ns,depth_ns)<int(window['openedSensorTimestampNs']):raise ValueError('Image predates this checkpoint window')
    if int(body_after['sensorTimestampNs'])<int(body_before['sensorTimestampNs']):raise ValueError('Body timestamps reversed')
    if any(abs(int(body['sensorTimestampNs'])-stamp)>200000000 for body in (body_before,body_after) for stamp in (rgb_ns,depth_ns)):
        raise ValueError('Image/body sensor timestamps exceed the bounded 0.2s pairing interval')
    image=bytes(rgb.image_data_uint8);_png(image,640,360)
    if len(depth.image_data_float)!=640*360:raise ValueError('Incomplete depth image')
    values=np.asarray(depth.image_data_float,dtype=np.float32).reshape(360,640)
    valid=np.isfinite(values)&(values>0)&(values<1000)
    if not bool(valid.any()):raise ValueError('Depth image has no valid samples')
    buffer=io.BytesIO();np.save(buffer,values,allow_pickle=False);depth_bytes=buffer.getvalue()
    oid='obs-'+uuid.uuid4().hex;folder=output_folder(data_root,run_id)/'observations'/oid
    packet={key:copy.deepcopy(context[key]) for key in _CONTEXT}
    packet.update(schemaVersion='3.0',ownerKind='motion_trial',ownerInstance=owner_instance,workerId=worker_id,
        runId=run_id,observationId=oid,captureRequestId=request_id,windowId=window['windowId'],
        binding=window['binding'],sourceMode='airsim_live',clockSessionId=owner_instance,
        clockDomain='airsim_sensor_ns+capture_worker_monotonic_ns',sensorTimestampNs=rgb_stamp,depthTimestampNs=depth_stamp,
        sensorSkewNs=abs(rgb_ns-depth_ns),requestStartedMonotonicNs=requested,receivedMonotonicNs=received,
        requestDurationNs=received-requested,pose=_vector(rgb.camera_position),orientation=_orientation(rgb.camera_orientation),
        depthPose=_vector(depth.camera_position),depthOrientation=_orientation(depth.camera_orientation),
        poseSource='rgb_image_response',frame='vehicle_local_ned',bodyEstimateBefore=body_before,bodyEstimateAfter=body_after,
        captureTiming=dict(startedMonotonicNs=began,imagesReceivedMonotonicNs=received,stateReadsSynchronizedWithImage=False),
        cameraExtrinsics=dict(state='unknown',reason='bracketing_body_estimates_are_not_image_synchronized_calibration'),
        sensorProfileCheck=dict(matched=True,cameraName='0',vehicleName='',scope='measured_dimensions_FOV_settings_and_scene_generation'),
        sceneCheck=dict(before=scene_before,after=scene_after,settingsSha256=window['settingsSha256']),
        intrinsics=intrinsics(640,360,float(info.fov)),intrinsicsAssumption='post_capture_horizontal_FOV; square pixels; no distortion correction',
        depth=dict(available=True,type='DepthPlanar',width=640,height=360,registeredShape=True,validFraction=float(valid.mean())),
        imageRef=str(folder/'rgb.png'),depthRef=str(folder/'depth_planar.npy'),sha256=hashlib.sha256(image).hexdigest(),
        depthSha256=hashlib.sha256(depth_bytes).hexdigest(),landedState=body_after['landedState'],
        evidenceState='unknown',calibration='not_calibrated',acceptedAsCompletionEvidence=False,missionSuccess='unknown',
        flightControlApplied=False,controlApplied=False)
    for body in (body_before,body_after):body['timestampDeltaToRgbNs']=int(body['sensorTimestampNs'])-rgb_ns
    packet['geometryInputCheck']=alignment(packet)
    if not packet['geometryInputCheck']['eligible']:raise ValueError('RGBD geometry inputs are inconsistent')
    packet['captureTiming']['packetPreparedMonotonicNs']=time.monotonic_ns();packet['artifactBytes']=0
    for _ in range(8):
        metadata=json.dumps(packet,ensure_ascii=False,allow_nan=False,indent=2).encode('utf-8')
        count=len(image)+len(depth_bytes)+len(metadata)
        if count==packet['artifactBytes']:break
        packet['artifactBytes']=count
    else:raise ValueError('Exact artifact accounting failed')
    if count>max_artifact_bytes:raise StorageBudgetExceeded('artifact_budget_exhausted: required '+str(count)+' bytes')
    folder.mkdir(parents=True,exist_ok=False)
    for name,raw in [('rgb.png',image),('depth_planar.npy',depth_bytes),('metadata.json',metadata)]:_atomic(folder/name,raw)
    return packet


def serve(workspace,data_root,run_id,owner_instance,worker_id,stream_in=None,stream_out=None,client_factory=None):
    stream_in=stream_in or sys.stdin;stream_out=stream_out or sys.stdout
    _run(run_id);_id(owner_instance,'runtime owner');_id(worker_id,'worker ID')
    activation=stream_in.readline(65537)
    if not activation:return
    if len(activation)>65536 or json.loads(activation)!=dict(kind='activate',workerId=worker_id):
        raise ValueError('Motion capture activation mismatch')
    folder=output_folder(data_root,run_id)
    with DataLock(folder/'capture.lock'):
        import airsim
        import numpy  # Prewarm imports before publishing readiness, never capture on activation.
        client=client_factory() if client_factory else airsim.MultirotorClient(ip='127.0.0.1',port=41451,timeout_value=4)
        ready=dict(kind='ready',workerId=worker_id,pid=os.getpid(),runId=run_id,ownerInstance=owner_instance)
        stream_out.write(json.dumps(ready)+'\n');stream_out.flush()
        attempted=False
        for line in stream_in:
            request_id=None
            try:
                if len(line)>65536:raise ValueError('Motion capture request exceeds protocol bound')
                request=json.loads(line)
                if set(request)!={'requestId','context','window','maxArtifactBytes'}:raise ValueError('Unexpected motion capture request fields')
                request_id=_id(request['requestId'],'request ID')
                if attempted:raise ValueError('This motion capture worker permits one request only')
                attempted=True
                packet=capture_checkpoint(workspace,data_root,run_id,owner_instance,worker_id,
                    request['context'],request['window'],request['maxArtifactBytes'],request_id,client=client)
                response=dict(requestId=request_id,packet=packet)
            except Exception as error:
                response=dict(requestId=request_id,error=type(error).__name__+': '+str(error)[:240],
                    errorCode='artifact_budget_exhausted' if isinstance(error,StorageBudgetExceeded) else type(error).__name__)
            stream_out.write(json.dumps(response,allow_nan=False)+'\n');stream_out.flush()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('workspace','data-root','run-id','owner-instance','worker-id'):parser.add_argument('--'+name,required=True)
    args=parser.parse_args();serve(args.workspace,args.data_root,args.run_id,args.owner_instance,args.worker_id)


if __name__=='__main__':main()
