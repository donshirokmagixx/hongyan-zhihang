"""Only this adapter writes AirSim in research mode. No pose clamp/reset/teleport."""
import math
import hashlib
import json
import time
from .camera_geometry import compare_poses,normalize_pose


class AirSimAdapter:
    def __init__(self):
        import airsim
        self.client=airsim.MultirotorClient(ip='127.0.0.1',port=41451,timeout_value=3)

    def sample(self):
        c=self.client
        state=c.getMultirotorState()
        collision=c.simGetCollisionInfo()
        k=state.kinematics_estimated
        p,v,q=k.position,k.linear_velocity,k.orientation
        values=[float(x) for x in (p.x_val,p.y_val,p.z_val,v.x_val,v.y_val,v.z_val,q.w_val,q.x_val,q.y_val,q.z_val)]
        if not all(math.isfinite(x) for x in values):
            raise ValueError('Non-finite AirSim telemetry')
        return dict(sensorTimestampNs=str(state.timestamp),landed=int(state.landed_state)==0,
            position=dict(zip(('x','y','z'),values[:3])),speed=math.sqrt(sum(x*x for x in values[3:6])),
            orientation=dict(zip(('w','x','y','z'),values[6:])),
            tiltDeg=math.degrees(math.acos(max(-1,min(1,1-2*(q.x_val*q.x_val+q.y_val*q.y_val))))),
            collisionTimestampNs=str(collision.time_stamp),hasCollided=bool(collision.has_collided),
            apiControl=bool(c.isApiControlEnabled()))

    def trial_sample(self):
        """Simulation-only position cross-check, with measured host read skew."""
        started=time.monotonic()
        value=self.sample()
        reference=self.client.simGetVehiclePose(vehicle_name='').position
        paused=self.client.simIsPause()
        if type(paused) is not bool:raise ValueError('Simulator pause state is unavailable')
        point=dict(x=float(reference.x_val),y=float(reference.y_val),z=float(reference.z_val))
        if not all(math.isfinite(v) and abs(v)<=1000000 for v in point.values()):
            raise ValueError('Invalid simulator reference position')
        return dict(value,referencePosition=point,positionSampleSkewSeconds=time.monotonic()-started,
            simulatorPaused=paused,
            referenceSource='simGetVehiclePose; simulation_only_not_hardware_localisation_truth')

    def camera_snapshot(self):
        before=self.sample()
        info=self.client.simGetCameraInfo('0',vehicle_name='')
        after=self.sample()
        body=lambda t:dict(pose=t['position'],orientation=t['orientation'])
        if (not before['landed'] or not after['landed'] or before['apiControl'] or after['apiControl'] or
            max(before['speed'],after['speed'])>.05 or
            not compare_poses(body(before),body(after),.01,.2)['matches']):
            raise ValueError('Camera snapshot requires stationary grounded released vehicle')
        settings_raw=self.client.getSettingsString()
        settings=json.loads(settings_raw)
        specs=[settings.get('CameraDefaults',{})]
        for vehicle in settings.get('Vehicles',{}).values():
            specs.extend(vehicle.get('Cameras',{}).values())
        if any(spec.get('Gimbal',{}).get('Stabilization',0)!=0 for spec in specs):
            raise ValueError('Gimbal stabilization is outside verified rigid camera transform')
        # CityEnviron's built-in camera 0 is a child Actor of FrontCenterCamera,
        # whose parent component already carries the .46 m forward mount offset.
        # Settings-created cameras can instead attach directly to the pawn root;
        # do not infer their command frame from the camera's world pose.
        defaults=settings.get('CameraDefaults',{})
        if settings.get('Vehicles') or any(key in defaults for key in ('X','Y','Z','Pitch','Yaw','Roll')):
            raise ValueError('Camera command mount profile is not registered for these settings')
        mount=dict(pose=dict(x=.46,y=0.,z=0.),orientation=dict(w=1.,x=0.,y=0.,z=0.))
        p,q=info.pose.position,info.pose.orientation
        camera=normalize_pose(dict(pose=dict(x=float(p.x_val),y=float(p.y_val),z=float(p.z_val)),
            orientation=dict(w=float(q.w_val),x=float(q.x_val),y=float(q.y_val),z=float(q.z_val))))
        return dict(bodyPose=body(after),cameraPose=camera,settingsSha256=hashlib.sha256(settings_raw.encode('utf-8')).hexdigest(),
            fovDegrees=float(info.fov),sensorTimestampNs=after['sensorTimestampNs'],mountParent=mount,
            mountProfile='city_builtin_front_center_child_v1',
            mountProfileBasis='FlyingPawn child-actor hierarchy plus local command/readback; verify every world-pose result')

    def ground_recovery_snapshot(self):
        """Sole-worker refresh; API ownership may remain held after failed landing."""
        raw=self.client.getSettingsString()
        if not isinstance(raw,str) or len(raw.encode('utf-8'))>1024*1024 or not isinstance(json.loads(raw),dict):
            raise ValueError('Invalid effective settings for ground recovery')
        return dict(telemetry=self.trial_sample(),settingsSha256=hashlib.sha256(raw.encode('utf-8')).hexdigest())

    def vertical_snapshot(self):
        """Only called by the idle executor worker; reads only, no motion grant."""
        before=self.sample()
        raw=self.client.getSettingsString()
        if not isinstance(raw,str) or len(raw.encode('utf-8'))>1024*1024 or not isinstance(json.loads(raw),dict):
            raise ValueError('Invalid effective settings for vertical preflight')
        after=self.trial_sample()
        # AirSim may return the same physics tick for adjacent reads. Wait only
        # while the idle worker owns this bounded request; frozen time still
        # fails, and no motion can be queued by this read-only refresh.
        for _ in range(5):
            if int(after['sensorTimestampNs'])!=int(before['sensorTimestampNs']):break
            time.sleep(.02)
            after=self.trial_sample()
        pose=lambda t:dict(pose=t['position'],orientation=t['orientation'])
        if (not before['landed'] or not after['landed'] or before['apiControl'] or after['apiControl'] or
            max(before['speed'],after['speed'])>.05 or
            int(after['sensorTimestampNs'])<=int(before['sensorTimestampNs']) or
            not compare_poses(pose(before),pose(after),.01,.2)['matches']):
            raise ValueError('Vertical preflight requires fresh stationary grounded released telemetry')
        return dict(telemetry=after,settingsSha256=hashlib.sha256(raw.encode('utf-8')).hexdigest())

    def set_camera_pose(self,relative):
        import airsim
        data=normalize_pose(relative);p,q=data['pose'],data['orientation']
        self.client.simSetCameraPose('0',airsim.Pose(airsim.Vector3r(p['x'],p['y'],p['z']),
            airsim.Quaternionr(q['x'],q['y'],q['z'],q['w'])),vehicle_name='')
        return dict(rpcReturned=True)

    def enable(self):
        self.client.enableApiControl(True)
        if not self.client.isApiControlEnabled() or not self.client.armDisarm(True):
            raise RuntimeError('API control/arming refused')

    def takeoff(self):
        self.client.takeoffAsync(timeout_sec=12)

    def hover(self):
        self.client.hoverAsync()

    def climb(self, z):
        self.client.moveToZAsync(z,1,timeout_sec=12)

    def end_position_control(self):
        self.client.cancelLastTask()
        return dict(rpcReturned=True,stopConfirmationRequired=True)

    def nudge_vertical(self):
        self.client.moveByVelocityAsync(0.,0.,-.2,.2)
        return dict(rpcReturned=True,velocityNed=[0.,0.,-.2],durationSeconds=.2)

    def nudge_horizontal(self,direction,hold_z):
        """Fixed vehicle-local NED pulse; the sole controller verifies its route."""
        if (type(direction) is not int or direction not in (-1,1) or
            type(hold_z) not in (int,float) or not math.isfinite(hold_z) or abs(hold_z)>1000000):
            raise ValueError('A fixed direction and finite reviewed altitude are required')
        self.client.cancelLastTask()
        self.client.moveByVelocityZAsync(direction*.08,0.,float(hold_z),.2)
        return dict(rpcReturned=True,velocityXYNed=[direction*.08,0.],holdZ=float(hold_z),durationSeconds=.2)

    def brake_hold_z(self,hold_z):
        """Finite XY velocity brake; do not replace it with a path-following hover."""
        if type(hold_z) not in (int,float) or not math.isfinite(hold_z) or abs(hold_z)>1000000:
            raise ValueError('Finite reviewed hold altitude required')
        self.client.cancelLastTask()
        self.client.moveByVelocityZAsync(0.,0.,float(hold_z),4.)
        return dict(rpcReturned=True,velocityXYNed=[0.,0.],holdZ=float(hold_z),durationSeconds=4.,
            stopStillUnconfirmed=True)

    def stop(self):
        self.client.cancelLastTask()
        self.client.moveByVelocityAsync(0,0,0,.5)

    def land(self):
        self.client.landAsync(timeout_sec=18)

    def release(self):
        # Ground-supported disarming and native state confirmation precede this.
        self.client.enableApiControl(False)
        if self.client.isApiControlEnabled():
            raise RuntimeError('API ownership was not released')

    def disarm(self):
        self.client.cancelLastTask()
        acknowledged=bool(self.client.armDisarm(False))
        if not acknowledged:
            state=self.client.getMultirotorState()
            v=state.kinematics_estimated.linear_velocity
            if int(state.landed_state)!=0 or math.sqrt(v.x_val*v.x_val+v.y_val*v.y_val+v.z_val*v.z_val)>=.1:
                raise RuntimeError('Disarming refused and native ground state unconfirmed')
        return dict(disarmAcknowledged=acknowledged,nativeGroundRecheckRequired=True)
