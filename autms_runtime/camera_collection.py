"""Coordinate a fixed grounded camera sweep through the sole executor.

This helper never imports an AirSim client. Capture budgets, worker shutdown,
and mission lease reconciliation remain owned by Runtime._run.
"""
import copy
import math
import threading
import time

from .camera_geometry import compare_poses
from .store import Conflict


PLAN = (
    {'yawDegrees': -130, 'pitchDegrees': 80},
    {'yawDegrees': -12, 'pitchDegrees': 60},
    {'yawDegrees': 100, 'pitchDegrees': 60},
)


class CameraCollections:
    WAIT_SECONDS = 8.0
    POLL_SECONDS = .05
    HEARTBEAT_SECONDS = .5

    def __init__(self, runtime):
        self.runtime = runtime
        self._lock = threading.RLock()
        self._credentials = {}
        self._heartbeats = {}
        self._finish_locks = {}
        self._heartbeat_errors = {}

    def start(self, payload=None):
        if payload is None:
            payload = {}
        if not isinstance(payload, dict) or payload:
            raise ValueError('相机采集使用固定配置，不接受姿态、任务或预算覆盖。')
        rt = self.runtime
        with rt.operations:
            rt.ensure_writable()
            if rt.store.pending_recoveries():
                raise Conflict('采集中断恢复尚未完成，不能开始相机采集。')
            health = rt.executor_status()
            telemetry = health.get('telemetry') or {}
            speed = telemetry.get('speed')
            if (not health.get('available') or not health.get('connected') or
                    health.get('quarantined') or health.get('diagnosticId') or
                    health.get('cameraJob') or health.get('phase') != 'idle' or
                    telemetry.get('landed') is not True or
                    telemetry.get('apiControl') is not False or
                    type(speed) not in (int, float) or not math.isfinite(speed) or
                    not 0 <= speed < .1):
                raise Conflict('执行服务必须空闲、确认着地并已释放飞行控制。')
            mission = rt.create(dict(text='检查施工路口，不要降落', parser='offline',
                mode='shadow', runConfigId='city_local_geometry_shadow_v1',
                budget=dict(maxSensorFrames=3, maxSeconds=90)))
            mid = mission['id']
            job = rt.store.reserve_camera(rt.session, mid, copy.deepcopy(list(PLAN)))
            jid = job['id']
            mission = rt.store.change(mid, 'camera_collection_reserved',
                dict(cameraJobId=jid, viewCount=len(PLAN)), cameraJobId=jid)
            with self._lock:
                self._finish_locks[mid] = threading.Lock()
        try:
            accepted = rt.executor_request('camera/begin',
                dict(cameraJobId=jid, ownerInstance=rt.session))
            if (accepted.get('cameraJobId') != jid or
                    not isinstance(accepted.get('token'), str) or not accepted['token']):
                raise Conflict('相机执行租约应答无效。')
            credential = dict(cameraJobId=jid, ownerInstance=rt.session,
                              token=accepted['token'])
            with self._lock:
                self._credentials[mid] = credential
            self._start_heartbeat(mid)
            self._wait(mid, lambda item: item.get('state') == 'waiting')
            mission = rt.start(mid)
            return dict(mission=mission, cameraJob=rt.store.camera_job(jid))
        except Exception as exc:
            # A failed HTTP response cannot prove that the executor did nothing.
            # The executor alone clears its reservation after verified restoration.
            rt.store.change(mid, 'camera_collection_start_failed',
                dict(cameraJobId=jid, errorType=type(exc).__name__),
                state='failed', error='相机采集启动未确认。')
            if mid in self._credentials:
                try:
                    self.after_collection(mid)
                except Exception:
                    pass
            raise

    def _job(self, mid, jid=None):
        rt = self.runtime
        jid = jid or rt.store.get(mid).get('cameraJobId')
        if not jid:
            raise Conflict('任务未绑定相机采集。')
        job = rt.store.camera_job(jid)
        if (job.get('id') != jid or job.get('missionId') != mid or
                job.get('ownerInstance') != rt.session):
            raise Conflict('相机采集的任务或所有者不匹配。')
        return job

    def _wait(self, mid, ready, restoring=False):
        deadline = time.monotonic() + self.WAIT_SECONDS
        while True:
            job = self._job(mid)
            if ready(job):
                return job
            if job.get('state') in ('quarantined', 'failed', 'completed', 'interrupted'):
                raise Conflict('相机执行未达到所需的已验证状态。')
            if not restoring:
                record = self.runtime.store.get(mid)
                if (self.runtime.closed.is_set() or
                        record['state'] in ('aborted', 'interrupted', 'failed')):
                    raise Conflict('相机采集已停止。')
                with self._lock:
                    heartbeat_error = self._heartbeat_errors.get(mid)
                if heartbeat_error:
                    raise Conflict('相机执行心跳未确认。')
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('相机执行状态等待超时。')
            # Restoration must continue even after Runtime.closed is set.
            time.sleep(min(self.POLL_SECONDS, remaining))

    def _start_heartbeat(self, mid):
        stop = threading.Event()

        def heartbeat():
            while not stop.is_set():
                with self._lock:
                    credential = copy.copy(self._credentials.get(mid))
                if credential is None:
                    return
                if self.runtime.store.active_camera_job() != credential['cameraJobId']:
                    return
                try:
                    self.runtime.executor_request('camera/heartbeat', credential)
                except Exception as exc:
                    with self._lock:
                        self._heartbeat_errors[mid] = type(exc).__name__
                    # Do not rewrite job.active: restoration can finish concurrently.
                    return
                if stop.wait(self.HEARTBEAT_SECONDS):
                    return

        thread = threading.Thread(target=heartbeat, daemon=True)
        with self._lock:
            self._heartbeats[mid] = (stop, thread)
        thread.start()

    def _credential(self, mid):
        with self._lock:
            credential = copy.copy(self._credentials.get(mid))
        if credential is None:
            raise Conflict('当前运行时不持有此相机任务的有效租约。')
        return credential

    def owns(self, mid):
        """Whether this process holds the private lease for the bound active job."""
        with self._lock:
            credential = copy.copy(self._credentials.get(mid))
        if credential is None or credential.get('ownerInstance') != self.runtime.session:
            return False
        record = self.runtime.store.get(mid)
        jid = record.get('cameraJobId')
        if not jid or jid != credential.get('cameraJobId'):
            return False
        job = self.runtime.store.camera_job(jid)
        return (job.get('ownerInstance') == self.runtime.session and
                job.get('missionId') == mid and self.runtime.store.active_camera_job() == jid)

    def _stop_heartbeat(self, mid):
        with self._lock:
            pair = self._heartbeats.pop(mid, None)
        if pair:
            stop, thread = pair
            stop.set()
            if thread is not threading.current_thread():
                thread.join(timeout=2.5)
        with self._lock:
            self._credentials.pop(mid, None)
            self._heartbeat_errors.pop(mid, None)

    def abandon(self, mid):
        """Stop renewing ownership after uncertain worker shutdown; never clear it."""
        self._stop_heartbeat(mid)

    @staticmethod
    def _timestamp(value):
        if type(value) is int and value > 0:
            return value
        if isinstance(value, str) and value.isascii() and value.isdecimal() and int(value) > 0:
            return int(value)
        raise ValueError('缺少有效的相机传感器时间戳。')

    def before_capture(self, record, index):
        if not record.get('cameraJobId'):
            return None
        if type(index) is not int or not 0 <= index < len(PLAN):
            raise Conflict('固定相机采集仅允许三个视角。')
        mid = record['id']
        job = self._job(mid, record['cameraJobId'])
        current = self.runtime.store.get(mid)
        if self.runtime.closed.is_set() or current['state'] != 'running':
            raise Conflict('相机采集任务不在运行。')
        if self.runtime.store.active_camera_job() != job['id']:
            raise Conflict('相机执行预留已结束。')
        # A pause may arrive after pointing but before the sensor reservation.
        # Reuse that verified view without issuing the same command again.
        if not (job.get('state') == 'pointed' and job.get('viewIndex') == index and
                job.get('pointingVerified') is True):
            credential = self._credential(mid)
            self.runtime.executor_request('camera/command',
                dict(credential, command='point', index=index))
            job = self._wait(mid, lambda item: item.get('state') == 'pointed' and
                item.get('viewIndex') == index and item.get('pointingVerified') is True)
        pointed = self._timestamp(job.get('pointedSensorTimestampNs'))
        # Validate the executor's actual readback before any sensor budget is used.
        verified = copy.deepcopy(job.get('verifiedCameraPose'))
        compare_poses(verified, verified, .03, 1)
        return dict(cameraJobId=job['id'], viewIndex=index,
            pointedSensorTimestampNs=str(pointed), verifiedCameraPose=verified,
            pointingVerified=True)

    def validate_capture(self, record, observation, receipt):
        if not record.get('cameraJobId'):
            return None
        if not isinstance(receipt, dict):
            raise ValueError('相机观测缺少已验证的指向凭据。')
        job = self._job(record['id'], record['cameraJobId'])
        if (receipt.get('cameraJobId') != job['id'] or
                receipt.get('viewIndex') != job.get('viewIndex') or
                job.get('state') != 'pointed' or job.get('pointingVerified') is not True):
            raise ValueError('相机观测的指向凭据已失效。')
        pointed = self._timestamp(job.get('pointedSensorTimestampNs'))
        if self._timestamp(receipt.get('pointedSensorTimestampNs')) != pointed:
            raise ValueError('相机观测的指向时间不匹配。')
        expected = job.get('verifiedCameraPose')
        rgb = compare_poses(expected, dict(pose=observation.get('pose'),
            orientation=observation.get('orientation')), .03, 1)
        depth = compare_poses(expected, dict(pose=observation.get('depthPose'),
            orientation=observation.get('depthOrientation')), .03, 1)
        if rgb['matches'] is not True or depth['matches'] is not True:
            raise ValueError('实际 RGBD 相机姿态未匹配已验证指向。')
        for key in ('sensorTimestampNs', 'depthTimestampNs'):
            if self._timestamp(observation.get(key)) < pointed:
                raise ValueError('RGBD 帧早于相机指向确认。')
        if type(observation.get('landedState')) is not int or observation['landedState'] != 0:
            raise ValueError('相机采集未确认机体仍然着地。')
        body_checks = {}
        for key in ('bodyEstimateBefore', 'bodyEstimateAfter'):
            body = observation.get(key) or {}
            if (body.get('available') is not True or type(body.get('landedState')) is not int or
                    body['landedState'] != 0 or self._timestamp(body.get('sensorTimestampNs')) < pointed):
                raise ValueError('相机采集的前后机体状态未确认着地。')
            if (body.get('source') != 'getMultirotorState.kinematics_estimated' or
                    body.get('frame') != 'airsim_ned'):
                raise ValueError('相机采集的机体估计来源或坐标系无效。')
            comparison = compare_poses(job.get('bodyOrigin'),
                dict(pose=body.get('pose'), orientation=body.get('orientation')), .03, 1)
            velocity = body.get('linearVelocity')
            if (not isinstance(velocity, dict) or any(type(velocity.get(axis)) not in (int, float)
                    or not math.isfinite(velocity[axis]) for axis in ('x', 'y', 'z'))):
                raise ValueError('相机采集缺少有效的机体速度估计。')
            speed = math.hypot(*(velocity[axis] for axis in ('x', 'y', 'z')))
            if comparison['matches'] is not True or speed > .05:
                raise ValueError('相机采集时机体超出静止地面包络。')
            body_checks[key] = dict(poseCheck=comparison, speedMetersPerSecond=speed)
        return dict(cameraJobId=job['id'], viewIndex=job['viewIndex'],
            pointingVerified=True, pointedSensorTimestampNs=str(pointed),
            rgbPoseCheck=rgb, depthPoseCheck=depth, groundedBeforeAndAfter=True,
            bodyEnvelopeChecks=body_checks,
            bodyReadsSynchronizedWithImage=False,
            scope='camera_pose_and_sensor_order_only; not synchronized_extrinsics_or_inspection_completion')

    def after_collection(self, mid):
        record = self.runtime.store.get(mid)
        if not record.get('cameraJobId'):
            return None
        with self._lock:
            finish_lock = self._finish_locks.setdefault(mid, threading.Lock())
        with finish_lock:
            job = self._job(mid, record['cameraJobId'])
            restored=lambda item: item.get('restoreVerified') is True and (item.get('state')=='completed' or
                (item.get('state')=='cancelled' and item.get('noCameraMutationVerified') is True))
            if restored(job):
                self._stop_heartbeat(mid)
                return dict(cameraJobId=job['id'], state='completed', restoreVerified=True)
            try:
                credential = self._credential(mid)
                try:
                    self.runtime.executor_request('camera/command', dict(credential, command='restore'))
                except Exception:
                    # Delivery may have succeeded. Only persisted verified readback
                    # resolves the outcome, without resending the control command.
                    pass
                job = self._wait(mid, restored, restoring=True)
                return dict(cameraJobId=job['id'], state='completed', restoreVerified=True)
            finally:
                self._stop_heartbeat(mid)
