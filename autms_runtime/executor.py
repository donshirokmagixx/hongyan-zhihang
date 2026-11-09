"""Bounded in-place diagnostic state machine. RPC is used by one worker thread only."""
import copy
import json
import math
from pathlib import Path
import secrets
import threading
import time
import uuid

from .store import Conflict, now
from .camera_executor import CameraExecutor
from .preflight_context import IdlePreflightContext
from .collision_probe_job import CollisionProbeJob
from .vertical_trial import VerticalTrial

TERMINAL=('passed','failed_landed','preflight_rejected','interrupted_landed')


class Executor:
    TTL=3.0
    HOVER_SECONDS=5.0

    def __init__(self, store, adapter_factory, clock=time.monotonic):
        self.store=store
        self.factory=adapter_factory
        self.clock=clock
        self.lock=threading.RLock()
        self.session=uuid.uuid4().hex
        self.adapter=None
        self.lease=None
        self.current=None
        self.telemetry=None
        self.connected=False
        self.quarantined=False
        self.last_poll=0
        self.phase_at=0
        self.stable_at=None
        self.stop_event=threading.Event()
        self.wake_event=threading.Event()
        self.thread=None
        self.reconcile_requested=False
        self.ground_recovery_requested=False
        self.last_active_timestamp=None
        self.marker=store.root/'execution_unresolved.json'
        self.camera=CameraExecutor(store,self.session,self.clock)
        self.vertical_context=IdlePreflightContext(self.clock)
        self.vertical_preflight_inflight=False
        self.telemetry_received_at=None
        self.telemetry_advanced_at=None
        self.maximum_sensor_stamp=None
        self.collision_probe=CollisionProbeJob(store.root,self.clock)
        self.collision_prepare_pending=False
        self.vertical_trial=VerticalTrial(store.root,self.clock)
        self.trial_preparing=False
        self.trial_credential=None
        self.trial_admission_deadline=None
        self.trial_reconcile_requested=False
        self.trial_reconcile_deadline=None
        self.trial_reconcile_error=None
        self.trial_ground_recovery_proof=None
        if store.active_diagnostic():
            self._mark_unresolved(store.active_diagnostic())

    def _mark_unresolved(self, did):
        temp=self.marker.with_suffix('.tmp')
        temp.write_text(json.dumps(dict(diagnosticId=did,executorInstance=self.session,createdAt=now())),encoding='utf-8')
        temp.replace(self.marker)

    def recover_ground(self):
        with self.lock:
            if self.vertical_trial.status()['active']:raise Conflict('Vertical trial has a separate ground reconciliation')
            if self.collision_probe.status()['active']:raise Conflict('Collision attribution must restore its own state first')
            if self.current and self.current['state']!='quarantined':
                raise Conflict('Existing recovery is still running')
            did=self.store.active_diagnostic()
            record=self.store.diagnostic(did) if did else None
            if not record or not record.get('origin') or not record.get('landingAllowed'):
                raise Conflict('No recoverable ground diagnostic')
            self.ground_recovery_requested=True
        return dict(requested=True,scope='fresh ground support check then disarm; no takeoff or landing replay')

    def reconcile(self):
        with self.lock:
            if self.vertical_trial.status()['active']:raise Conflict('Vertical trial ownership cannot be cleared by diagnostic reconciliation')
            if self.collision_probe.status()['active']:raise Conflict('Collision attribution has a separate restoration record')
            if self.store.active_camera_job(): raise Conflict('相机原姿态尚未核对，不能用飞行核对清除')
            if self.current and self.current['state']!='quarantined':
                raise Conflict('正常起降或恢复仍在进行。')
            self.reconcile_requested=True
        return dict(requested=True,scope='read actual grounded state; no movement replay')

    def status(self):
        with self.lock:
            probe=self.collision_probe.status()
            trial=self.vertical_trial.status()
            return dict(instanceId=self.session,connected=self.connected,quarantined=self.quarantined or probe['quarantined'] or trial['quarantined'],
                diagnosticId=self.current['id'] if self.current else None,
                phase=self.current['state'] if self.current else ('vertical_trial:'+trial['state'] if trial['active'] else 'collision_probe:'+probe['state'] if probe['active'] else 'idle'),telemetry=copy.deepcopy(self.telemetry),
                **self.camera.status(),
                verticalPreflightPending=self.vertical_preflight_inflight or self.vertical_context.pending,
                collisionProbePending=self.collision_prepare_pending or probe['active'],
                verticalTrialPending=self.trial_preparing or trial['active'],verticalTrialId=trial['runId'],
                motionCapturePending=(self.store.root/'motion_capture_unresolved.json').exists(),
                observationTaskPending=(self.store.root/'observation_task_dispatch_unresolved.json').exists(),
                verticalTrialReconcilePending=self.trial_reconcile_requested,verticalTrialReconcileError=self.trial_reconcile_error,
                heartbeatTtlSeconds=self.TTL,controlScope=trial.get('scope','in_place_diagnostic_only') if trial['active'] else 'bounded_simulation_diagnostics_only',
                boundedHorizontalTrial=True,generalFlightEnabled=False)

    def begin(self, did, owner):
        with self.lock:
            reservation=self.store.diagnostic(did)
            if self.stop_event.is_set():
                raise Conflict('Executor is closing')
            if reservation['ownerInstance']!=owner or self.store.active_diagnostic()!=did:
                raise Conflict('Diagnostic reservation/owner mismatch')
            if self.current and self.current['id']==did and self.lease and self.lease['owner']==owner:
                raise Conflict('Already accepted; lease tokens are never reissued')
            if ((self.store.root/'motion_capture_unresolved.json').exists() or
                (self.store.root/'observation_task_dispatch_unresolved.json').exists() or
                self.current or self.store.active_camera_job() or self.quarantined or not self.connected or
                self.vertical_preflight_inflight or self.collision_prepare_pending or self.collision_probe.status()['active'] or
                self.trial_preparing or self.vertical_trial.status()['active']):
                raise Conflict('执行进程忙、隔离或 AirSim 未连接。')
            token=secrets.token_hex(24)
            self.lease=dict(token=token,owner=owner,deadline=self.clock()+self.TTL)
            self.current=dict(reservation,state='queued',executorInstance=self.session,reason=None)
            self.last_active_timestamp=None
            self._mark_unresolved(did)
            self._persist('queued')
            return dict(diagnosticId=did,token=token,executorInstance=self.session,ttlSeconds=self.TTL)

    def heartbeat(self, did, token, owner):
        with self.lock:
            if (not self.current or self.current['id']!=did or not self.lease or
                not secrets.compare_digest(str(token),self.lease['token']) or owner!=self.lease['owner'] or
                self.clock()>=self.lease['deadline'] or self.current.get('reason')):
                raise Conflict('Expired or wrong execution lease; cannot revive old commands')
            self.lease['deadline']=self.clock()+self.TTL
            return dict(accepted=True,executorInstance=self.session)

    def abort(self, did, token, owner):
        self.heartbeat(did,token,owner)
        with self.lock:
            self.current['reason']='operator_abort'
        return dict(accepted=True)

    def _event(self, kind, **payload):
        folder=self.store.root/'diagnostics'/self.current['id']
        folder.mkdir(parents=True,exist_ok=True)
        event=dict(recordedAt=now(),monotonicSeconds=self.clock(),executorInstance=self.session,
                   diagnosticId=self.current['id'],kind=kind,**payload)
        with (folder/'events.jsonl').open('a',encoding='utf-8') as stream:
            stream.write(json.dumps(event,ensure_ascii=False,allow_nan=False)+'\n')

    def _persist(self, state, **fields):
        self.current.update(state=state,**fields)
        self.store.diagnostic_change(self.current['id'],**self.current)
        folder=self.store.root/'diagnostics'/self.current['id']
        folder.mkdir(parents=True,exist_ok=True)
        target=folder/'status.json'
        temp=folder/'status.tmp'
        temp.write_text(json.dumps(self.current,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
        temp.replace(target)

    def _command(self, name, **parameters):
        self._event('control_intent',action=name,parameters=parameters,poseClamp=False)
        receipt=getattr(self.adapter,name)(**parameters)
        self._event('control_sent',action=name,receipt=receipt)

    def _phase(self, state):
        self.phase_at=self.clock()
        self.stable_at=None
        self._persist(state)
        self._event('phase_changed',phase=state)

    def _finish(self, state):
        self._persist(state,finishedAt=now(),finalTelemetry=self.telemetry)
        self.store.diagnostic_change(self.current['id'],active=False,**self.current)
        self._event('diagnostic_finished',state=state)
        if self.telemetry['landed'] and not self.telemetry['apiControl']:
            self.marker.unlink(missing_ok=True)
        self.current=self.lease=None

    def tick(self):
        """One thread owns motion RPC; separate read-only workers may acquire images."""
        with self.lock:
            try:
                if self.adapter is None:
                    self.adapter=self.factory()
                t=self.adapter.trial_sample() if self.vertical_trial.status()['active'] else self.adapter.sample()
                self.telemetry=t
                self.telemetry_received_at=self.clock()
                sensor_stamp=int(t['sensorTimestampNs'])
                if self.maximum_sensor_stamp is None or sensor_stamp>self.maximum_sensor_stamp:
                    self.maximum_sensor_stamp=sensor_stamp
                    self.telemetry_advanced_at=self.telemetry_received_at
                self.connected=True
                if self.vertical_trial.status()['active']:
                    from .environment_probe import scene_process
                    workspace=self.store.root.parents[2]
                    trial=self.vertical_trial
                    binding=copy.deepcopy(trial.current.get('groundRecoveryBinding') or trial.current['grant']['binding']) if trial.current.get('grant') else None
                    if not binding:return
                    if t.get('simulatorPaused') is not False:
                        trial.fault('simulator_paused_or_pause_state_unknown');return
                    from .vertical_guard import _binding
                    try:scene=_binding(dict(binding,sceneGeneration=scene_process(workspace)))['sceneGeneration']
                    except (OSError,ValueError):scene=None
                    if scene!=binding['sceneGeneration']:
                        trial.fault('scene_generation_changed');return
                    if self.trial_ground_recovery_proof is not None:
                        proof=self.trial_ground_recovery_proof
                        self.trial_ground_recovery_proof=None  # A failed refresh is never replayed.
                        snapshot=self.adapter.ground_recovery_snapshot()
                        if snapshot['settingsSha256']!=trial.current['grant']['settingsSha256']:
                            trial.fault('ground_recovery_settings_changed');return
                        t=snapshot['telemetry'];self.telemetry=t;self.telemetry_received_at=self.clock()
                        trial.begin_ground_recovery(proof,t)
                        return
                    if self.trial_reconcile_requested:
                        rebound=dict(binding,executorInstance=self.session)
                        try:
                            trial.reconcile_ground(t,rebound,self.telemetry_received_at)
                            self.trial_reconcile_error=None
                        except ValueError as error:self.trial_reconcile_error=str(error)
                        if not trial.status()['active']:
                            self.quarantined=False;self.trial_reconcile_requested=False
                        elif self.clock()>=self.trial_reconcile_deadline:self.trial_reconcile_requested=False
                        return
                    if trial.status()['state']=='queued' and self.trial_admission_deadline is not None and self.clock()>=self.trial_admission_deadline:
                        trial.abort(binding)
                    trial.tick(self.adapter,t,binding,received_at=self.telemetry_received_at)
                    return
                if self.collision_probe.status()['active']:
                    from .collision_probe_adapter import CollisionProbeAdapter
                    from .environment_probe import scene_process
                    workspace=self.store.root.parents[2]
                    try:scene=scene_process(workspace)
                    except (OSError,ValueError):scene=None
                    self.collision_probe.tick(CollisionProbeAdapter(self.adapter,workspace),t,scene)
                    return
                self.vertical_context.poll(self.adapter,
                    idle=not self.current and not self.store.active_camera_job() and not self.quarantined and
                        not self.camera.status().get('cameraQuarantined'),
                    executorInstance=self.session)
                if self.store.active_camera_job():
                    if self.current: raise Conflict('Camera and flight reservations conflict')
                    self.camera.tick(t,self.adapter)
                    return
                if self.ground_recovery_requested:
                    self.ground_recovery_requested=False
                    self.current=self.store.diagnostic(self.store.active_diagnostic())
                    self.current['previousExecutorInstance']=self.current.get('executorInstance')
                    self.current['executorInstance']=self.session
                    self.current['reason']=self.current.get('reason') or 'explicit_ground_recovery_after_restart'
                    self._event('ground_recovery_requested',requiresFreshSupport=True)
                    self._phase('landing')  # No descent command is replayed.
                if self.reconcile_requested:
                    self.reconcile_requested=False
                    if t['landed'] and not t['apiControl'] and t['speed']<.2:
                        did=self.store.active_diagnostic()
                        if did:
                            self.store.diagnostic_change(did,active=False,state='interrupted_landed',
                                reconciledAt=now(),finalTelemetry=t,reconciledExecutorInstance=self.session)
                        self.current=self.lease=None
                        self.quarantined=False
                        self.marker.unlink(missing_ok=True)
                    return
                if not self.current:
                    # Restart never replays a previous movement. An airborne restart is quarantined.
                    if not t['landed'] or t['apiControl']:
                        self.quarantined=True
                    return
                c=self.current
                stamp=int(t['sensorTimestampNs'])
                if stamp<=0 or (self.last_active_timestamp is not None and stamp<=self.last_active_timestamp):
                    raise ValueError('Stale or reversed simulator telemetry')
                self.last_active_timestamp=stamp
                if c['state']=='quarantined':
                    return  # Health stays live; do not append unbounded fault telemetry.
                self._event('telemetry',sample=t)
                phase=c['state']
                at=self.clock()
                if phase=='queued':
                    if c.get('reason') or at>=self.lease['deadline']:
                        self._persist(phase,reason=c.get('reason') or 'lease_expired_before_start')
                        self._finish('preflight_rejected')
                        return
                    if not t['landed'] or t['apiControl'] or t['speed']>.2:
                        self._persist(phase,reason='preflight_requires_idle_landed_vehicle')
                        self._finish('preflight_rejected')
                        return
                    c.update(origin=t['position'],initialCollisionTimestampNs=t['collisionTimestampNs'],
                             initialSensorTimestampNs=t['sensorTimestampNs'],
                             startedMonotonicSeconds=at,maxHeight=0,maxHorizontalDrift=0)
                    self._command('enable')
                    self._command('takeoff')
                    self._phase('taking_off')
                    return
                height=c['origin']['z']-t['position']['z']
                drift=math.hypot(t['position']['x']-c['origin']['x'],t['position']['y']-c['origin']['y'])
                c.update(maxHeight=max(c['maxHeight'],height),maxHorizontalDrift=max(c['maxHorizontalDrift'],drift))
                if self.lease and at>=self.lease['deadline'] and not c.get('reason'):
                    c['reason']='runtime_heartbeat_lost'
                    self._event('lease_expired',phase=phase,landingAllowed=c['landingAllowed'])
                    self._persist(phase)
                if phase in ('taking_off','ascending','hovering'):
                    if height>5 or drift>2.5 or t['tiltDeg']>30:
                        c['reason']=c.get('reason') or 'diagnostic_envelope_exceeded'
                    if t['hasCollided'] and int(t['collisionTimestampNs'])>int(c['initialCollisionTimestampNs']):
                        c['reason']=c.get('reason') or 'new_collision'
                    if c.get('reason'):
                        if t['landed']:
                            self._command('disarm')
                            self._phase('confirming_ground')
                        else:
                            self._command('stop')
                            self._command('hover')
                            self._phase('recovery_hold')
                        return
                if phase=='taking_off':
                    if height>=.8 and t['speed']<.5 and not t['landed']:
                        self._command('climb',z=c['origin']['z']-3)
                        self._phase('ascending')
                    elif at-self.phase_at>16:
                        c['reason']='takeoff_timeout'
                elif phase=='ascending':
                    if 2<=height<=4.5 and t['speed']<.5 and not t['landed']:
                        self.stable_at=self.stable_at if self.stable_at is not None else at
                        if at-self.stable_at>=.5:
                            self._command('hover')
                            self._phase('hovering')
                    else:
                        self.stable_at=None
                    if at-self.phase_at>16:
                        c['reason']='climb_timeout'
                elif phase=='hovering':
                    if t['landed'] or height<1.5:
                        c['reason']='hover_not_airborne'
                    elif at-self.phase_at>=self.HOVER_SECONDS:
                        self._command('land')
                        self._phase('landing')
                elif phase=='recovery_hold' and at-self.phase_at>=.7:
                    self._command('land')
                    self._phase('landing')
                elif phase=='landing':
                    support=(abs(height)<.12 and drift<.2 and t['speed']<.1 and t['tiltDeg']<5 and
                        c['maxHeight']>=.8 and int(t['collisionTimestampNs'])>int(c['initialCollisionTimestampNs']))
                    if (t['landed'] and t['speed']<.1) or support:
                        self.stable_at=self.stable_at if self.stable_at is not None else at
                        if at-self.stable_at>=1:
                            self._persist('landing',groundSupport=dict(nativeLandedBeforeDisarm=t['landed'],
                                returnedToOriginGround=support,stableSeconds=at-self.stable_at,
                                deltaHeight=height,horizontalDrift=drift,telemetry=t))
                            self._command('disarm')
                            self._phase('confirming_ground')
                    else:
                        self.stable_at=None
                    if self.current and at-self.phase_at>22:
                        self.quarantined=True
                        self._phase('quarantined')
                        self._persist('quarantined',reason=c.get('reason') or 'landing_timeout')
                elif phase=='confirming_ground':
                    if t['landed'] and t['speed']<.2:
                        self._command('release')
                        self._phase('releasing')
                    elif at-self.phase_at>4:
                        self.quarantined=True
                        self._phase('quarantined')
                        self._persist('quarantined',reason='native_landed_not_confirmed_after_disarm')
                elif phase=='releasing':
                    if t['landed'] and not t['apiControl'] and t['speed']<.2:
                        self._finish('failed_landed' if c.get('reason') else 'passed')
                        self.quarantined=False
                    elif at-self.phase_at>4:
                        self.quarantined=True
                        self._phase('quarantined')
                        self._persist('quarantined',reason='ground_or_api_release_not_confirmed')
            except Exception as exc:
                self.connected=False
                if self.vertical_trial.status()['active']:
                    self.vertical_trial.fault(type(exc).__name__+': '+str(exc)[:180])
                    return
                if self.current and self.current['state']!='quarantined':
                    # Keep the reservation: unknown movement is not safe ownership release.
                    self.quarantined=True
                    self._persist('quarantined',reason=self.current.get('reason') or 'executor_rpc_or_storage_failure',
                        faultReason='executor_rpc_or_storage_failure',error=type(exc).__name__)
                else:
                    self.adapter=None

    def start_worker(self):
        def loop():
            while not self.stop_event.is_set():
                self.tick()
                delay=.1 if (self.current and self.current['state']!='quarantined') or self.store.active_camera_job() or self.collision_probe.status()['active'] or self.vertical_trial.status()['active'] else .5
                self.wake_event.wait(delay)
                self.wake_event.clear()
        self.thread=threading.Thread(target=loop,daemon=True)
        self.thread.start()

    def close(self):
        # Graceful shutdown is allowed only while idle; active owners require recovery first.
        with self.lock:
            if (self.current or self.store.active_camera_job() or self.vertical_preflight_inflight or self.vertical_context.pending or
                self.collision_prepare_pending or self.collision_probe.status()['active']):
                raise Conflict('Active execution; executor cannot shut down before recovery')
            if self.trial_preparing or self.vertical_trial.status()['active']:
                raise Conflict('Vertical trial must finish or confirm ground before shutdown')
            self.stop_event.set()
            self.wake_event.set()
            self.vertical_context.shutdown()
        if self.thread:
            self.thread.join(timeout=5)
