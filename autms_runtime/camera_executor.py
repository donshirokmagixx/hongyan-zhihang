"""Leased ground-camera commands, executed only by the existing RPC worker.

HTTP methods only update state. ``tick`` alone reads/writes the adapter; no
flight-control API is present here. Uncertain writes retain the persisted
reservation until an explicit, bounded restoration has been verified.
"""

import copy
import json
import math
import secrets
import threading
import time

from .camera_geometry import (body_to_relative, compare_poses, normalize_pose,
                              orientation_for_world_angles, relative_to_world,
                              camera_command_for_world, infer_mount_parent)
from .store import Conflict, now


class CameraExecutor:
    TTL = 3.0
    PHASE_TIMEOUT = 10.0
    POSITION_TOLERANCE = 0.03
    ORIENTATION_TOLERANCE = 1.0
    MAX_GROUND_SPEED = 0.05
    REQUIRED_MATCHES = 3

    def __init__(self, store, session, clock=time.monotonic):
        self.store, self.session, self.clock = store, session, clock
        self.lock = threading.RLock()
        self.current = None
        self.lease = None
        self.quarantined = False
        self.marker = store.root / 'camera_unresolved.json'
        self.phase_at = clock()
        self.last_telemetry_timestamp = None
        self.last_camera_timestamp = None
        jid = store.active_camera_job()
        if jid:
            self.current = copy.deepcopy(store.camera_job(jid))
            self._quarantine('executor_restarted_explicit_camera_recovery_required')

    @staticmethod
    def _finite(value, label):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(label + ' must be finite')
        try:
            value = float(value)
        except (ValueError, OverflowError):
            raise ValueError(label + ' must be finite')
        if not math.isfinite(value):
            raise ValueError(label + ' must be finite')
        return value

    @staticmethod
    def _timestamp(value):
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            raise ValueError('Invalid camera sensor timestamp')
        if isinstance(value, str) and (not value or not value.isascii() or not value.isdigit()):
            raise ValueError('Invalid camera sensor timestamp')
        value = int(value)
        if value <= 0:
            raise ValueError('Invalid camera sensor timestamp')
        return value

    def _persist(self, state=None, event=None, active=True, **fields):
        updated = copy.deepcopy(self.current)
        updated.update(fields)
        if state is not None:
            updated['state'] = state
        updated['executorInstance'] = self.session
        # Lease tokens live only in self.lease, never in SQLite or events.
        fields = {key: value for key, value in updated.items() if key != 'id'}
        self.current = self.store.camera_job_change(updated['id'], active=active, event=event, **fields)

    def _mark(self):
        temporary = self.marker.with_suffix('.tmp')
        temporary.write_text(json.dumps(dict(cameraJobId=self.current['id'],
                                             executorInstance=self.session, createdAt=now())),
                             encoding='utf-8')
        temporary.replace(self.marker)

    def _phase(self, state, event=None, **fields):
        self.phase_at = self.clock()
        self._persist(state, event=event, **fields)

    def _quarantine(self, reason):
        self.quarantined = True
        if self.current:
            self._mark()
            self._phase('quarantined', event='camera_quarantined', reason=reason,
                        pointingVerified=False)

    def status(self):
        with self.lock:
            return dict(activeCameraJobId=self.store.active_camera_job(),
                        cameraJob=copy.deepcopy(self.current),
                        cameraQuarantined=self.quarantined,
                        cameraHeartbeatTtlSeconds=self.TTL)

    def begin(self, jobid, owner):
        with self.lock:
            if any((self.store.root/name).exists() for name in ('motion_capture_unresolved.json','observation_task_dispatch_unresolved.json')):
                raise Conflict('Airborne capture or bounded task remains unresolved')
            record = self.store.camera_job(jobid)
            if record['ownerInstance'] != owner or self.store.active_camera_job() != jobid:
                raise Conflict('Camera reservation/owner mismatch')
            if self.current or self.quarantined or record['state'] != 'reserved':
                raise Conflict('Camera executor is busy or requires explicit recovery')
            plan = record['plan']
            if not isinstance(plan, list) or len(plan) != 3:
                raise ValueError('A camera job requires exactly three fixed views')
            identity = dict(pose=dict(x=0, y=0, z=0), orientation=dict(w=1, x=0, y=0, z=0))
            for view in plan:
                if not isinstance(view, dict) or 'yawDegrees' not in view or 'pitchDegrees' not in view:
                    raise ValueError('Invalid fixed camera view')
                orientation_for_world_angles(identity, view['yawDegrees'], view['pitchDegrees'], identity['pose'])
            token = secrets.token_hex(24)
            self.lease = dict(token=token, owner=owner, deadline=self.clock() + self.TTL)
            self.current = copy.deepcopy(record)
            self.last_telemetry_timestamp = self.last_camera_timestamp = None
            self._phase('queued', event='camera_job_queued', viewIndex=-1,
                        pointingVerified=False, normalCameraWrites=0, stableSnapshots=0)
            return dict(cameraJobId=jobid, token=token, executorInstance=self.session, ttlSeconds=self.TTL)

    def _check_lease(self, jobid, token, owner, allow_expired=False):
        if (not self.current or self.current['id'] != jobid or not self.lease or
                not isinstance(token, str) or owner != self.lease['owner'] or
                not secrets.compare_digest(token, self.lease['token']) or
                (not allow_expired and self.clock() >= self.lease['deadline'])):
            raise Conflict('Expired or wrong camera execution lease')

    def heartbeat(self, jobid, token, owner):
        with self.lock:
            self._check_lease(jobid, token, owner)
            if self.current['state'] not in ('queued', 'waiting', 'pointing', 'pointed'):
                raise Conflict('Camera lease cannot revive restoration or quarantine')
            self.lease['deadline'] = self.clock() + self.TTL
            return dict(accepted=True, executorInstance=self.session)

    def command(self, jobid, token, owner, command, index=None):
        with self.lock:
            if command not in ('point', 'restore'):
                raise ValueError('Only fixed-view point and original-pose restore are supported')
            self._check_lease(jobid, token, owner, allow_expired=command == 'restore')
            state = self.current['state']
            if command == 'restore':
                if index is not None:
                    raise ValueError('Restore does not accept a view or pose')
                if state == 'quarantined':
                    self._queue_recovery()
                elif state not in ('restore_pending', 'restoring', 'recovery_pending'):
                    self._phase('restore_pending', event='camera_restore_requested', pointingVerified=False,
                                recoveryMode=False, restoreSubmitted=False, stableSnapshots=0)
                return dict(accepted=True, cameraJobId=jobid, state=self.current['state'])
            if type(index) is not int or not 0 <= index <= 2:
                raise ValueError('Camera view index must be an integer from zero to two')
            if state not in ('waiting', 'pointing', 'pointed'):
                raise Conflict('Camera job is not ready for a fixed view')
            current_index = self.current['viewIndex']
            if index == current_index and state in ('pointing', 'pointed'):
                return dict(accepted=True, cameraJobId=jobid, viewIndex=index, idempotent=True)
            if index != current_index + 1 or state not in ('waiting', 'pointed'):
                raise Conflict('Camera views must be requested sequentially')
            self._phase('pointing', event='camera_point_requested', viewIndex=index,
                        pointSubmitted=False, pointingVerified=False, stableSnapshots=0,
                        verifiedCameraPose=None, pointedSensorTimestampNs=None)
            return dict(accepted=True, cameraJobId=jobid, viewIndex=index, idempotent=False)

    def _queue_recovery(self):
        if self.current.get('recoveryAttempts', 0) >= 2:
            raise Conflict('Bounded camera recovery attempts exhausted')
        self._phase('recovery_pending', event='camera_recovery_requested', recoveryMode=True,
                    recoveryAttempts=self.current.get('recoveryAttempts', 0) + 1,
                    restoreSubmitted=False, stableSnapshots=0, pointingVerified=False)

    def recover(self):
        """Queue an explicit restore of persisted original data; never a pose."""
        with self.lock:
            if self.current is None:
                jid=self.store.active_camera_job()
                if jid:
                    record=self.store.camera_job(jid)
                    if record['state']!='reserved' or record.get('cameraWrites',0):
                        raise Conflict('相机占用与执行器状态不一致，请先核对服务身份。')
                    # A lost begin request may leave an unaccepted reservation.
                    # Serialize with begin; this accepts no old pointing command.
                    self.current=copy.deepcopy(record)
                    self._quarantine('explicit_recovery_of_unaccepted_reservation')
            if not self.current or self.current['state'] != 'quarantined':
                raise Conflict('No quarantined camera job is available for recovery')
            self._queue_recovery()
            return dict(requested=True, cameraJobId=self.current['id'],
                        scope='fresh idle-ground check and saved camera mount restoration')

    def _ground(self, telemetry):
        if telemetry.get('landed') is not True or telemetry.get('apiControl') is not False:
            raise ValueError('Camera operation requires landed vehicle and API control disabled')
        speed = self._finite(telemetry.get('speed'), 'Ground speed')
        if not 0 <= speed <= self.MAX_GROUND_SPEED:
            raise ValueError('Camera operation requires a stationary vehicle')
        body = normalize_pose(dict(pose=telemetry.get('position'), orientation=telemetry.get('orientation')))
        stamp = self._timestamp(telemetry.get('sensorTimestampNs'))
        if self.last_telemetry_timestamp is not None and stamp <= self.last_telemetry_timestamp:
            raise ValueError('Stale or reversed camera execution telemetry')
        self.last_telemetry_timestamp = stamp
        return body

    def _compare(self, expected, actual):
        return compare_poses(expected, actual, self.POSITION_TOLERANCE, self.ORIENTATION_TOLERANCE)

    def _snapshot(self, adapter, body):
        snapshot = adapter.camera_snapshot()
        snapshot = copy.deepcopy(snapshot)
        snapshot['bodyPose'] = normalize_pose(snapshot['bodyPose'])
        snapshot['cameraPose'] = normalize_pose(snapshot['cameraPose'])
        snapshot['mountParent']=normalize_pose(snapshot['mountParent'])
        stamp = self._timestamp(snapshot['sensorTimestampNs'])
        if self.last_camera_timestamp is not None and stamp <= self.last_camera_timestamp:
            raise ValueError('Stale or reversed camera snapshot')
        self.last_camera_timestamp = stamp
        if not self._compare(body, snapshot['bodyPose'])['matches']:
            raise ValueError('Vehicle moved while camera state was sampled')
        digest = snapshot.get('settingsSha256')
        if (not isinstance(digest, str) or len(digest) != 64 or
                any(character not in '0123456789abcdef' for character in digest)):
            raise ValueError('Invalid camera settings hash')
        fov = self._finite(snapshot.get('fovDegrees'), 'Camera FOV')
        if not 0 < fov < 179:
            raise ValueError('Invalid camera FOV')
        if self.current.get('bodyOrigin'):
            if not self._compare(self.current['bodyOrigin'], snapshot['bodyPose'])['matches']:
                raise ValueError('Vehicle body drift exceeded camera-only envelope')
            if snapshot['settingsSha256'] != self.current['settingsSha256']:
                raise ValueError('Camera settings changed since the original mount was saved')
            if abs(fov - self.current['originalFovDegrees']) > 1e-6:
                raise ValueError('Camera FOV changed since the original mount was saved')
            if self.current.get('mountParent') and not self._compare(self.current['mountParent'],snapshot['mountParent'])['matches']:
                raise ValueError('Camera command mount profile changed')
        snapshot['sensorTimestampNs'] = str(stamp)
        return snapshot

    def _write(self, adapter, relative, expected, kind):
        relative, expected = normalize_pose(relative), normalize_pose(expected)
        recovering = bool(self.current.get('recoveryMode'))
        normal = self.current.get('normalCameraWrites', 0)
        if not recovering and normal >= 4:
            raise ValueError('Bounded camera write budget exhausted')
        if self.current.get('cameraWrites', 0) >= 6:
            raise ValueError('Bounded camera recovery write budget exhausted')
        self._mark()
        fields = dict(cameraWrites=self.current.get('cameraWrites', 0) + 1,
                      normalCameraWrites=normal + (0 if recovering else 1),
                      expectedCameraPose=expected, lastSubmittedRelativePose=relative,
                      stableSnapshots=0)
        fields['pointSubmitted' if kind == 'point' else 'restoreSubmitted'] = True
        self._persist(event='camera_{}_submitted'.format(kind), **fields)
        receipt = adapter.set_camera_pose(relative)
        if not isinstance(receipt, dict) or receipt.get('rpcReturned') is not True:
            raise ValueError('Camera pose RPC returned no confirmed receipt')
        self._persist(event='camera_{}_sent'.format(kind), lastCameraReceipt=dict(rpcReturned=True))

    def _finish(self, state, **fields):
        self._persist(state, event='camera_job_finished', active=False,
                      finishedAt=now(), pointingVerified=False, **fields)
        self.marker.unlink(missing_ok=True)
        self.current = self.lease = None
        self.quarantined = False

    def tick(self, telemetry, adapter):
        """Called by the sole existing executor worker with fresh telemetry."""
        with self.lock:
            if not self.current or self.current['state'] == 'quarantined':
                return
            try:
                body = self._ground(telemetry)
                state = self.current['state']
                if (state in ('queued', 'waiting', 'pointing', 'pointed') and
                        self.lease and self.clock() >= self.lease['deadline']):
                    self._phase('restore_pending', event='camera_lease_expired',
                                reason='camera_heartbeat_lost', pointingVerified=False,
                                recoveryMode=False, restoreSubmitted=False, stableSnapshots=0)
                    state = 'restore_pending'
                if state in ('pointing', 'restore_pending', 'restoring', 'recovery_pending'):
                    if self.clock() - self.phase_at > self.PHASE_TIMEOUT:
                        raise TimeoutError('Camera verification phase timed out')
                # A queued/restarted job with no attempted write needs no restore.
                if state in ('restore_pending', 'recovery_pending') and not self.current.get('cameraWrites', 0):
                    self._finish('cancelled', restoreVerified=True, noCameraMutationVerified=True)
                    return
                snapshot = self._snapshot(adapter, body)
                if state == 'queued':
                    original = body_to_relative(snapshot['bodyPose'], snapshot['cameraPose'])
                    original_command=camera_command_for_world(snapshot['bodyPose'],snapshot['mountParent'],snapshot['cameraPose'])
                    # Only the registered, locally checked built-in default mount
                    # or explicit synthetic adapters are supported in this stage.
                    identity=dict(pose=dict(x=0.,y=0.,z=0.),orientation=dict(w=1.,x=0.,y=0.,z=0.))
                    if snapshot.get('mountProfile')=='city_builtin_front_center_child_v1' and not compare_poses(identity,original_command,.005,.2)['matches']:
                        raise ValueError('Built-in camera original actor pose does not match the registered mount')
                    self._phase('waiting', event='camera_original_saved', originalRelative=original,
                                originalCommand=original_command,mountParent=snapshot['mountParent'],
                                mountProfile=snapshot.get('mountProfile','synthetic_explicit_mount'),
                                originalCameraPose=snapshot['cameraPose'], bodyOrigin=snapshot['bodyPose'],
                                settingsSha256=snapshot['settingsSha256'], originalFovDegrees=snapshot['fovDegrees'],
                                originalSensorTimestampNs=snapshot['sensorTimestampNs'])
                    return
                if state in ('waiting', 'pointed'):
                    if state == 'pointed' and not self._compare(self.current['expectedCameraPose'],
                                                               snapshot['cameraPose'])['matches']:
                        raise ValueError('Verified camera pose changed before the next command')
                    return
                if state == 'pointing':
                    if not self.current.get('pointSubmitted'):
                        view = self.current['plan'][self.current['viewIndex']]
                        relative = orientation_for_world_angles(snapshot['bodyPose'], view['yawDegrees'],
                                                               view['pitchDegrees'], self.current['originalRelative']['pose'])
                        expected = relative_to_world(snapshot['bodyPose'], relative)
                        command=camera_command_for_world(snapshot['bodyPose'],self.current['mountParent'],expected)
                        self._write(adapter, command, expected, 'point')
                        return
                elif state in ('restore_pending', 'recovery_pending'):
                    if not self.current.get('originalRelative') or not self.current.get('originalCameraPose'):
                        raise ValueError('An uncertain camera write has no saved original mount')
                    if not self.current.get('originalCommand'):
                        if (not self.current.get('recoveryMode') or self.current.get('lastCameraReceipt',{}).get('rpcReturned') is not True or
                            not self.current.get('lastSubmittedRelativePose')):
                            raise ValueError('Original API command frame is unknown; no automatic restore guess')
                        inferred=infer_mount_parent(snapshot['bodyPose'],snapshot['cameraPose'],self.current['lastSubmittedRelativePose'])
                        if not compare_poses(inferred,snapshot['mountParent'],.005,.2)['matches']:
                            raise ValueError('Command/readback mount inference does not match registered profile')
                        recovered=camera_command_for_world(snapshot['bodyPose'],inferred,self.current['originalCameraPose'])
                        self._persist(event='camera_mount_frame_recovered',mountParent=inferred,originalCommand=recovered,
                            mountProfile=snapshot.get('mountProfile'),mountInference=dict(
                                method='fresh_readback_and_last_confirmed_api_command',
                                cameraPose=snapshot['cameraPose'],bodyPose=snapshot['bodyPose'],
                                lastApiCommand=self.current['lastSubmittedRelativePose'],sensorTimestampNs=snapshot['sensorTimestampNs']))
                    self._phase('restoring', event='camera_restore_started', stableSnapshots=0)
                    self._write(adapter, self.current['originalCommand'], self.current['originalCameraPose'], 'restore')
                    return
                elif state != 'restoring':
                    raise ValueError('Invalid camera execution phase')
                comparison = self._compare(self.current['expectedCameraPose'], snapshot['cameraPose'])
                count = self.current.get('stableSnapshots', 0) + 1 if comparison['matches'] else 0
                self._persist(stableSnapshots=count, lastPoseComparison=comparison)
                if count >= self.REQUIRED_MATCHES:
                    if state == 'pointing':
                        self._phase('pointed', event='camera_point_verified', pointingVerified=True,
                                    pointedSensorTimestampNs=snapshot['sensorTimestampNs'],
                                    verifiedCameraPose=snapshot['cameraPose'])
                    else:
                        self._finish('completed', restoreVerified=True, restoredCameraPose=snapshot['cameraPose'],
                                     restoredSensorTimestampNs=snapshot['sensorTimestampNs'])
            except Exception as error:
                self._quarantine(type(error).__name__ + ': ' + str(error))
