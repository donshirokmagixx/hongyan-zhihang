import json
from pathlib import Path
import threading
import time
import uuid
import urllib.request
import urllib.error

from .artifacts import observation, perception_result
from .configuration import (bind_configuration, resolve_configuration, capture_context,
                            observation_mismatches, VERSION_KEYS)
from .budgets import normalize_budget, initial_usage, reserve, BudgetExceeded, StorageBudgetExceeded
from .capture_session import CaptureSession
from .capture_recovery import reconcile, worker_exit_reasons
from .motion_observation import MotionObservationManager
from .motion_capture_ledger import normalize_budget as normalize_motion_budget
from .observation_tasks import ObservationTasks
from .task_verification import TaskVerifications
from .data_lock import DataLock
from .maintenance import active as maintenance_active
from .regions import check_path,point,region_digest
from .surveys import GeometrySurveys
from .camera_collection import CameraCollections

from .policy import decide, validate_proposal
from .store import Store, Conflict
from .dispatch import StartNotDispatched, CaptureNotStarted
from .semantics import Knowledge, parse_contract, parse_online, load_env
from . import __version__


class Runtime:
    def __init__(self, workspace, data_root, capture=None):
        self.workspace = Path(workspace)
        self.root_lock=DataLock(Path(data_root).resolve()/'runtime.lock').acquire()
        try:
            self.store = Store(Path(data_root).resolve())
            self.knowledge = Knowledge(workspace)
        except Exception:
            self.root_lock.close()
            raise
        self.session = uuid.uuid4().hex
        self.capture = capture or self.capture_real
        self.closed = threading.Event()
        self.threads = {}
        self.operations = threading.RLock()
        self.diagnostic_threads={}
        self.execution_credentials={}
        self.vertical_preflight_inflight=False
        self.vertical_trial_credentials={}
        self.capture_sessions = {}
        self.capture_session_factory=CaptureSession
        self.camera_collections=CameraCollections(self)
        self.motion_observations=MotionObservationManager(self)
        try:
            self.observation_tasks=ObservationTasks(self)
            self.task_verifications=TaskVerifications(self)
            self.surveys=GeometrySurveys(self)
            self.motion_observations.recover_pending()
            self.observation_tasks.recover()
            for mid in self.store.recover():
                self.reconcile_capture(mid)
        except Exception:
            self.root_lock.close()
            raise

    def ensure_writable(self, *, allow_task_dispatch=False):
        if (self.closed.is_set() or maintenance_active(self.workspace) or
            any((self.store.root/name).exists() for name in ('collision_probe_unresolved.json','vertical_trial_unresolved.json','motion_capture_unresolved.json','observation_task_dispatch_unresolved.json')) or
            not allow_task_dispatch and self.observation_tasks.pending()):
            raise Conflict('存在待核对的执行占用，或研究服务正在关闭、维护升级。')

    def reconcile_capture(self,mid,elapsed_seconds=None):
        with self.operations:
            thread=self.threads.get(mid)
            if thread and thread.is_alive() and thread is not threading.current_thread():
                raise Conflict('采集线程尚未结束，不能提前核销占用。')
            record=self.store.get(mid)
            if not record.get('captureLifecycle') and record['state'] not in ('running','paused','interrupted') and self.store.active()!=mid:
                return record  # Historical completed records are not backfilled.
            jid=record.get('cameraJobId')
            blocked=['camera_original_pose_unverified'] if jid and self.store.active_camera_job()==jid else []
            return reconcile(self.store,mid,elapsed_seconds=elapsed_seconds,blocking_reasons=blocked)

    def recover_camera(self):
        with self.operations:
            self.ensure_writable()
            jid=self.store.active_camera_job()
            if not jid:
                raise Conflict('没有待恢复的相机作业。')
            job=self.store.camera_job(jid)
            mid=job['missionId']
            worker=self.threads.get(mid)
            if worker and worker.is_alive():
                raise Conflict('采集线程尚未退出，不能恢复相机。')
            record=self.store.get(mid)
            reasons=worker_exit_reasons(self.store,record) if record.get('captureLifecycle') else []
            if reasons:
                raise Conflict('采集进程退出尚未确认：'+', '.join(reasons))
            return self.executor_request('camera/recover',{})

    def create(self, payload):
        self.ensure_writable()
        text = payload.get('text')
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 8000:
            raise ValueError('指令必须为 1–8000 字符。')
        mode = payload.get('mode', 'shadow')
        if mode not in ('shadow', 'flight'):
            raise ValueError('mode 必须为 shadow 或 flight')
        budget = normalize_budget(payload.get('budget', {}))
        # Validate configuration before a potentially paid semantic request.
        profile = resolve_configuration(self.workspace, payload.get('runConfigId'))
        if payload.get('parser', 'online') == 'online':
            if budget['maxLlmCalls'] < 1:
                raise ValueError('在线解析需要至少一次 LLM 调用预算。')
            env = load_env(self.workspace / 'uav_frontend_workspace/frontend_app/.env.local')
            contract = parse_online(text, self.knowledge, env)
        elif payload.get('parser') == 'offline':
            contract = parse_contract(text, self.knowledge)
        else:
            raise ValueError('parser 必须为 online 或 offline')
        contract['budget'] = budget
        return self.store.create(bind_configuration(contract, profile),mode,
                                 usage=initial_usage(payload.get('parser','online')=='online'))

    def start(self, mid):
        with self.operations:
            self.ensure_writable()
            if self.store.pending_recoveries():
                raise Conflict('存在尚未核对结束的采集记录，请先核对占用。')
            existing = self.store.get(mid)
            if existing.get('cameraJobId') and not self.camera_collections.owns(mid):
                raise Conflict('当前运行时不持有该相机采集租约，不能重放旧任务')
            if existing['state'] == 'draft':
                if existing.get('usageSchemaVersion') != '1.0':
                    raise Conflict('此旧草稿缺少独立预算账本，请重新创建任务；历史记录保持原样。')
                if not existing['contract'].get('runConfiguration'):
                    raise Conflict('此旧草稿缺少冻结运行配置，请重新创建任务；历史记录保持原样。')
                capture_context(existing)
                current = resolve_configuration(self.workspace, existing['contract']['runConfigId'])
                if current != existing['contract']['runConfiguration']:
                    raise Conflict('运行配置已变更，请重新创建任务；不会重新绑定旧契约。')
            record, created = self.store.start(mid)
            if created:
                thread = threading.Thread(target=self._run, args=(mid,), daemon=True)
                self.threads[mid] = thread
                thread.start()
            return record

    def executor_request(self, route, payload=None, timeout=2):
        http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req=urllib.request.Request('http://127.0.0.1:5182/api/executor/'+route,
            data=None if payload is None else json.dumps(payload).encode(),
            headers={'Content-Type':'application/json'})
        try:
            with http.open(req,timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            error=json.loads(exc.read())
            if (route in ('vertical-trial/start','horizontal-trial/start','horizontal-observation-trial/start') and
                    exc.code==409 and error.get('dispatchOutcome')=='not_dispatched'):
                raise StartNotDispatched(error.get('error','Executor rejected before dispatch')) from None
            raise Conflict(error.get('error','Executor refused request')) from None

    def executor_status(self):
        try:
            status=self.executor_request('health')
            if (status.get('service')!='autms-executor' or status.get('version')!=__version__ or
                Path(status.get('workspace','')).resolve()!=self.workspace.resolve()):
                raise ValueError('Foreign executor')
            return dict(status,available=True)
        except Exception:
            return dict(available=False,generalFlightEnabled=False)

    def start_diagnostic(self, payload):
        if payload.get('kind')!='in_place_takeoff_hover_land_v1':
            raise ValueError('仅开放明确指定的原地起飞—悬停—降落诊断。')
        with self.operations:
            self.ensure_writable()
            if self.store.pending_recoveries():
                raise Conflict('采集中断恢复尚未完成，不能启动起降诊断。')
            health=self.executor_status()
            if not health.get('connected') or health.get('quarantined') or health.get('diagnosticId'):
                raise Conflict('执行服务未就绪或占用中。')
            record=self.store.reserve_diagnostic(self.session)
            did=record['id']
            try:
                credential=self.executor_request('begin',dict(diagnosticId=did,ownerInstance=self.session))
            except Exception as exc:
                # Ambiguous network delivery cannot release a possibly executing reservation.
                self.store.diagnostic_change(did,coordinatorError=type(exc).__name__)
                raise
            credential['ownerInstance']=self.session
            self.execution_credentials[did]=credential
            def heartbeat():
                try:
                    while not self.closed.is_set():
                        if self.store.active_diagnostic()!=did:
                            return
                        self.executor_request('heartbeat',credential)
                        if self.closed.wait(.5):
                            return
                except Exception as exc:
                    self.store.diagnostic_change(did,coordinatorError=type(exc).__name__)
                finally:
                    self.execution_credentials.pop(did,None)
            thread=threading.Thread(target=heartbeat,daemon=True)
            self.diagnostic_threads[did]=thread
            thread.start()
            return self.store.diagnostic(did)

    def abort_diagnostic(self, did):
        credential=self.execution_credentials.get(did)
        if credential is None:
            raise Conflict('当前运行时不持有此诊断的有效租约。')
        return self.executor_request('abort',credential)

    def vertical_preflight(self,payload):
        """Read-only inspection, with no reservation, heartbeat token or flight."""
        from .vertical_preflight import validate_preflight_request
        validate_preflight_request(payload)
        with self.operations:
            self.ensure_writable()
            if (self.store.active() or self.store.active_diagnostic() or self.store.active_camera_job() or
                self.store.pending_recoveries() or self.surveys.pending()):
                raise Conflict('Active or unresolved work blocks a vertical preflight')
            self.vertical_preflight_inflight=True
            try:
                return self.executor_request('vertical/preflight',payload,timeout=12)
            finally:
                self.vertical_preflight_inflight=False

    def collision_attribution(self,payload):
        with self.operations:
            self.ensure_writable()
            if (self.store.active() or self.store.active_diagnostic() or self.store.active_camera_job() or
                self.store.pending_recoveries() or self.surveys.pending()):
                raise Conflict('Active or unresolved work blocks collision attribution')
            return self.executor_request('collision-probe/start',payload,timeout=8)

    def start_vertical_trial(self,payload):
        return self._start_native_trial(payload,'vertical-trial/start')

    def start_horizontal_trial(self,payload):
        return self._start_native_trial(payload,'horizontal-trial/start')

    def start_horizontal_observation_trial(self,payload):
        keys={'profileId','artifactSha256','expectedExecutorInstance'}
        if not isinstance(payload,dict) or not keys<=set(payload) or set(payload)-keys-{'captureBudget'}:
            raise ValueError('Expected exact profile reference, executor and optional captureBudget')
        budget=normalize_motion_budget(payload.get('captureBudget'))
        return self._start_native_trial({key:payload[key] for key in keys},
            'horizontal-observation-trial/start',observation_budget=budget)

    def start_task_observation_trial(self,payload,on_accepted):
        """Internal coordinator entry; HTTP cannot supply callbacks or control facts."""
        keys={'profileId','artifactSha256','expectedExecutorInstance'}
        if not callable(on_accepted) or not isinstance(payload,dict) or set(payload)!=keys|{'captureBudget'}:
            raise ValueError('Expected a frozen task reference and an internal acceptance writer')
        return self._start_native_trial({key:payload[key] for key in keys},
            'horizontal-observation-trial/start',
            observation_budget=normalize_motion_budget(payload['captureBudget']),on_accepted=on_accepted)

    def _start_native_trial(self,payload,route,observation_budget=None,on_accepted=None):
        if not isinstance(payload,dict) or set(payload)!={'profileId','artifactSha256','expectedExecutorInstance'}:
            raise ValueError('Expected exact profile reference and executor instance')
        with self.operations:
            try:self.ensure_writable(allow_task_dispatch=on_accepted is not None)
            except Conflict as error:raise StartNotDispatched(str(error)) from None
            if (self.store.active() or self.store.active_diagnostic() or self.store.active_camera_job() or
                self.store.pending_recoveries() or self.surveys.pending()):
                raise StartNotDispatched('Active or unresolved work blocks a vertical trial')
            credential=self.executor_request(route,dict(payload,ownerInstance=self.session),timeout=12)
            run_id=credential['runId']
            secret={key:credential[key] for key in ('runId','token','ownerInstance')}
            self.vertical_trial_credentials[run_id]=secret
            public={key:value for key,value in credential.items() if key not in ('token','ownerInstance')}
            if on_accepted is not None:
                try:
                    on_accepted(public)  # Bind the real run before any capture initialization.
                except Exception:
                    try:self.executor_request('vertical-trial/abort',secret)
                    except Exception:pass  # Independent finite control/lease remains authoritative.
                    raise Conflict('Task acceptance could not be saved; inspect accepted run '+run_id+'; do not resubmit') from None
            def heartbeat():
                try:
                    while not self.closed.is_set():
                        response=self.executor_request('vertical-trial/heartbeat',secret)
                        if response.get('active') is False:return
                        if self.closed.wait(.5):return
                except Exception:
                    return  # The independent worker handles lease expiry and recovery.
                finally:self.vertical_trial_credentials.pop(run_id,None)
            thread=threading.Thread(target=heartbeat,daemon=True)
            self.diagnostic_threads['vertical:'+run_id]=thread;thread.start()
            if observation_budget is not None:
                manager_entered=False
                try:
                    state=self.executor_request('vertical-trial')
                    if state.get('runId')!=run_id:raise Conflict('Accepted observation run changed')
                    manager_entered=True
                    self.motion_observations.begin(state,observation_budget)
                except Exception as error:
                    try:self.executor_request('vertical-trial/abort',secret)
                    except Exception:pass  # Preserve the capture-stage proof; motion remains unresolved.
                    if not manager_entered or isinstance(error,CaptureNotStarted):
                        raise CaptureNotStarted(run_id,'Accepted motion aborted before any capture worker was registered') from None
                    raise Conflict('Observation reservation failed; inspect accepted run '+run_id+'; do not resubmit') from None
            return public

    def horizontal_observation_report(self,run_id):
        from .vertical_trial_service import report
        value=report(self.store,run_id)
        return dict(value,observationCapture=self.motion_observations.read(run_id),
            missionSuccess='unknown',acceptedAsCompletionEvidence=False)

    def motion_observation_artifact(self,run_id,observation_id,name):
        import hashlib
        record=self.motion_observations.read(run_id)
        packet=record.get('packet') if record else None
        if not packet or packet.get('observationId')!=observation_id or name not in ('rgb.png','depth_planar.npy','metadata.json'):
            raise ValueError('No adopted motion observation artifact matches this reference')
        root=(self.store.root/'motion_captures'/run_id/'observations').resolve()
        path=(root/observation_id/name).resolve();path.relative_to(root)
        if path.stat().st_size>16*1024*1024:raise ValueError('Motion observation artifact exceeds limit')
        raw=path.read_bytes()
        if name=='metadata.json':
            if json.loads(raw)!=packet:raise ValueError('Motion metadata differs from its adopted record')
            kind='application/json; charset=utf-8'
        else:
            expected=packet['sha256'] if name=='rgb.png' else packet['depthSha256']
            if hashlib.sha256(raw).hexdigest()!=expected:raise ValueError('Motion artifact hash mismatch')
            kind='image/png' if name=='rgb.png' else 'application/octet-stream'
        return kind,raw

    def abort_vertical_trial(self,run_id):
        credential=self.vertical_trial_credentials.get(run_id)
        if credential is None:raise Conflict('Runtime does not hold this trial lease')
        return self.executor_request('vertical-trial/abort',credential)

    def command(self, mid, payload):
        with self.operations:
            record = self.store.get(mid)
            cmd = payload.get('command')
            if cmd!='abort':
                self.ensure_writable()
            next_version = record.get('commandVersion', 0) + 1
            if cmd == 'pause' and record['state'] == 'running':
                return self.store.change(mid, 'task_paused', state='paused', commandVersion=next_version)
            if cmd == 'resume' and record['state'] == 'paused':
                return self.store.change(mid, 'task_resumed', state='running', commandVersion=next_version)
            if cmd == 'abort' and record['state'] in ('draft', 'running', 'paused'):
                # Worker releases the slot only after its in-flight read has stopped.
                result = self.store.change(mid, 'task_aborted', state='aborted', commandVersion=next_version)
                if mid not in self.threads or not self.threads[mid].is_alive():
                    self.store.release(mid)
                return result
            if cmd == 'clarify' and record['state'] == 'draft':
                raise Conflict('请使用澄清后的完整指令创建新契约；原契约与记录保留。')
            raise Conflict('此状态不支持该命令。')

    def capture_real(self, record):
        mid = record['id']
        if mid not in self.capture_sessions:
            worker_id='worker-'+uuid.uuid4().hex
            lifecycle=dict(protocolVersion='1.0',state='preparing',workerId=worker_id,
                lockPath=str(self.store.root/'missions'/mid/'capture.lock'))
            with self.operations:
                self.store.change(mid,'capture_worker_preparing',lifecycle,captureLifecycle=lifecycle)
            def spawned(process_identity):
                with self.operations:
                    lifecycle.update(state='launched',processIdentity=process_identity)
                    self.store.change(mid,'capture_worker_registered',dict(lifecycle),captureLifecycle=dict(lifecycle))
            def ready():
                with self.operations:
                    lifecycle['state']='ready'
                    self.store.change(mid,'capture_worker_ready',dict(lifecycle),captureLifecycle=dict(lifecycle))
            self.capture_sessions[mid] = self.capture_session_factory(self.workspace,self.store.root,mid,record['runId'],self.session,
                worker_id=worker_id,on_spawn=spawned,on_ready=ready)
        return self.capture_sessions[mid].capture(record)

    def _run(self, mid):
        started = time.monotonic()
        started_ns = time.monotonic_ns()
        try:
            while not self.closed.is_set():
                with self.operations:
                    record = self.store.get(mid)
                    if record['state'] not in ('running', 'paused'):
                        return
                    if time.monotonic() - started >= record['contract']['budget']['maxSeconds']:
                        self.store.change(mid, 'time_budget_exhausted', state='unconfirmed')
                        return
                    if record['observationCount'] >= record['contract']['budget']['maxObservations']:
                        self.store.change(mid, 'shadow_collection_complete', state='unconfirmed')
                        return
                    if record.get('cameraJobId') and record['usage']['sensorFrameRequests']>=record['contract']['budget']['maxSensorFrames']:
                        self.store.change(mid,'capture_budget_exhausted',{'reason':'camera_view_budget_exhausted'},state='unconfirmed')
                        return
                if record['state'] == 'paused':
                    self.closed.wait(.2)
                    continue
                try:
                    camera_receipt=self.camera_collections.before_capture(record,record['usage']['sensorFrameRequests'])
                except Conflict:
                    if self.store.get(mid)['state']=='paused': continue
                    raise
                with self.operations:
                    # A pause may arrive between the snapshot and this reservation.
                    record = self.store.get(mid)
                    if record['state'] != 'running':
                        continue
                    try:
                        usage = reserve(record['usage'],record['contract']['budget'],'sensor')
                    except BudgetExceeded as exc:
                        self.store.change(mid,'capture_budget_exhausted',{'reason':str(exc)},state='unconfirmed')
                        return
                    request_id='capture-'+uuid.uuid4().hex
                    request_context=capture_context(record)
                    request_context.pop('sensor',None)
                    record = self.store.change(mid,'capture_requested',dict(request_context,requestId=request_id),usage=usage,
                        pendingCaptureRequest=dict(requestId=request_id))
                    record['captureRequestId']=request_id
                    record['captureDeadlineMonotonicNs'] = started_ns+record['contract']['budget']['maxSeconds']*1_000_000_000
                try:
                    observation = self.capture(record)
                except Exception as exc:
                    with self.operations:
                        latest = self.store.get(mid)
                        usage = dict(latest['usage'])
                        usage['captureFailures'] += 1
                        self.store.change(mid,'capture_failed',{'requestId':request_id,'errorType':type(exc).__name__,'reason':str(exc)},usage=usage)
                        if isinstance(exc,StorageBudgetExceeded):
                            if latest['state'] == 'running':
                                self.store.change(mid,'capture_budget_exhausted',{'reason':str(exc)},state='unconfirmed')
                            return
                        if isinstance(exc,TimeoutError) and time.monotonic()-started >= record['contract']['budget']['maxSeconds']:
                            if latest['state'] == 'running':
                                self.store.change(mid,'time_budget_exhausted',state='unconfirmed')
                            return
                    raise
                with self.operations:
                    latest = self.store.get(mid)
                    usage = dict(latest['usage'])
                    usage['sensorFramesPersisted'] += 1
                    usage['artifactBytes'] += observation.get('artifactBytes',0)
                    self.store.change(mid,'capture_finished',{'observationId':observation.get('observationId'),
                        'requestId':request_id,'workerReceivedMonotonicNs':observation.get('workerReceivedMonotonicNs')},usage=usage,
                        pendingCaptureRequest=None)
                    if camera_receipt is not None:
                        try:
                            observation['cameraActionReceipt']=self.camera_collections.validate_capture(record,observation,camera_receipt)
                        except Exception:
                            usage['discardedObservations']+=1
                            self.store.change(mid,'camera_capture_rejected',{'requestId':request_id},usage=usage)
                            raise
                    if self.closed.is_set():
                        return
                    if latest['state'] != 'running' or latest.get('commandVersion', 0) != record.get('commandVersion', 0):
                        usage['discardedObservations'] += 1
                        self.store.change(mid, 'observation_ignored_after_state_change', {'observationId': observation['observationId']},usage=usage)
                        continue
                    if time.monotonic() - started >= record['contract']['budget']['maxSeconds']:
                        usage['discardedObservations'] += 1
                        self.store.change(mid, 'observation_after_budget', {'observationId': observation.get('observationId')}, state='unconfirmed',usage=usage)
                        return
                    contract = record['contract']
                    mismatches = observation_mismatches(observation, record)
                    if mismatches:
                        raise RuntimeError('观测归属或配置不匹配：' + ', '.join(mismatches))
                    received = observation.get('receivedMonotonicNs')
                    if (not isinstance(received, int) or isinstance(received, bool) or
                        not 0 <= time.monotonic_ns() - received <= 5_000_000_000 or
                        observation.get('clockSessionId') != self.session):
                        raise RuntimeError('观测时间或时钟会话无效。')
                    count = latest['observationCount'] + 1
                    usage['acceptedObservations'] += 1
                    self.store.change(mid, 'observation_captured', observation, observationCount=count,
                                      latestObservation=observation,usage=usage)
                    decision = decide(observation, record['contract'], count)
                    decision.update(proposalId='proposal-' + uuid.uuid4().hex,
                        missionId=mid, runId=record['runId'], taskVersion=contract['taskVersion'],
                        sceneVersion=contract['sceneVersion'], mapVersion=contract['mapVersion'],
                        observationId=observation['observationId'], clockSessionId=self.session,
                        validUntilMonotonicNs=received + 5_000_000_000, frame='airsim_ned',
                        sourcePolicy='uncalibrated_observation_rule', controlApplied=False)
                    decision.update({key: contract[key] for key in VERSION_KEYS})
                    decision.update(commandVersion=record.get('commandVersion', 0), taskIndex=record.get('taskIndex', 0))
                    decision['filter'] = validate_proposal(decision, observation,
                        dict(contract, runId=record['runId'], commandVersion=record.get('commandVersion', 0),
                             taskIndex=record.get('taskIndex', 0)), time.monotonic_ns())
                    self.store.change(mid, 'shadow_decision', decision, latestDecision=decision)
                    self.store.change(mid, 'evidence_unconfirmed', {
                        'observationId': observation['observationId'], 'state': 'unknown',
                        'reasonCodes': ['visual_verifier_not_calibrated'], 'predictionUsedAsEvidence': False})
                    self.store.change(mid, 'foresight_unavailable', {'reason': 'trained_checkpoint_not_available', 'executionMode': 'shadow'})
                self.closed.wait(.5)
        except Exception as exc:
            with self.operations:
                if self.store.get(mid)['state'] not in ('aborted', 'interrupted'):
                    self.store.change(mid, 'runtime_error', {'error': str(exc)}, state='failed', error=str(exc))
        finally:
            session = self.capture_sessions.pop(mid,None)
            cleanup_stage='capture_shutdown'
            try:
                stats = session.close() if session else dict(processStarts=0,exitConfirmed=True,scope='no_capture_process_started')
                if stats.get('exitConfirmed') is not True:
                    raise Conflict('采集进程退出尚未确认。')
                with self.operations:
                    latest = self.store.get(mid)
                    usage = dict(latest['usage'])
                    lifecycle=dict(latest.get('captureLifecycle',{}),protocolVersion='1.0',state='exited',exitConfirmed=stats['exitConfirmed'])
                    self.store.change(mid,'capture_worker_stopped',stats,captureSession=stats,captureLifecycle=lifecycle)
                cleanup_stage='camera_restore'
                self.camera_collections.after_collection(mid)
                cleanup_stage='usage_reconcile'
                with self.operations:
                    self.reconcile_capture(mid,elapsed_seconds=time.monotonic()-started)
            except Exception as exc:
                event='camera_restoration_unconfirmed' if cleanup_stage=='camera_restore' else 'capture_worker_exit_unconfirmed'
                self.store.change(mid,event,{'errorType':type(exc).__name__,'cleanupStage':cleanup_stage},state='failed')
                if cleanup_stage=='camera_restore':
                    self.reconcile_capture(mid,elapsed_seconds=time.monotonic()-started)
                elif cleanup_stage=='capture_shutdown':
                    self.camera_collections.abandon(mid)
                return  # Keep the slot until process exit can be established.
            # Reconciliation alone releases a verified capture lease.

    def report(self, mid):
        record = self.store.get(mid)
        events = self.store.events(mid)
        return dict(mission=record, result=record['result'],
                    costs=dict(observations=record['observationCount'],
                               localPerceptionRequests=sum(e['eventType']=='perception_diagnostic' for e in events),
                               modelUsage=record['contract'].get('modelUsage'), money='unknown',
                               resourceUsage=record.get('usage'),
                               storageScope='observation_rgb_depth_metadata_only; excludes SQLite, logs and model sidecars'),
                    source='sqlite_runtime_events', eventCount=len(events),
                    usageRecovery=record.get('usageRecovery'),
                    geometrySurveys=self.surveys.list(mid),
                    cameraJob=self.store.camera_job(record['cameraJobId']) if record.get('cameraJobId') else None,
                    limitations=['ground_camera_collection_only' if record.get('cameraJobId') else 'read_only_shadow',
                                 'visual_verifier_not_calibrated', 'no_flight_execution'])

    def perception_status(self):
        try:
            http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with http.open('http://127.0.0.1:5181/api/perception/health',timeout=1) as response:
                health=json.load(response)
            if health.get('service')!='autms-perception' or Path(health.get('workspace','')).resolve()!=self.workspace.resolve():
                return dict(available=False,reason='workspace_mismatch')
            return dict(available=True,**health)
        except Exception:
            return dict(available=False,reason='perception_service_not_ready')

    def analyze(self, mid, payload):
        self.ensure_writable()
        metered = False
        with self.operations:
            record = self.store.get(mid)
            if record.get('usageSchemaVersion') == '1.0':
                usage = reserve(record['usage'],record['contract']['budget'],payload.get('backend','openclip'))
                self.store.change(mid,'perception_requested',{'backend':payload.get('backend','openclip'),
                    'observationId':payload.get('observationId')},usage=usage)
                metered = True
        try:
            return self._analyze_unmetered(mid,payload)
        except Exception as exc:
            if metered:
                with self.operations:
                    usage = dict(self.store.get(mid)['usage'])
                    usage['perceptionFailures'] += 1
                    self.store.change(mid,'perception_request_failed',{'errorType':type(exc).__name__},usage=usage)
            raise

    def check_path(self,mid,payload):
        self.ensure_writable()
        if not isinstance(payload,dict) or any(k not in ('waypoints','frame','startSource','observationId') for k in payload):
            raise ValueError('路径核验不接受区域覆盖、动作或许可字段。')
        with self.operations:
            record=self.store.get(mid)
            profile=record['contract'].get('runConfiguration',{})
            region=profile.get('regionSnapshot')
            if not region:
                raise Conflict('此任务未绑定低空区域快照，请使用路径影子核验配置新建任务。')
            capture_context(record)  # Verify the entire frozen configuration, including region digest.
            if region_digest(region)!=profile.get('regionDigest'):
                raise ValueError('冻结区域摘要不一致。')
            source=payload.get('startSource','recorded_body')
            points=payload.get('waypoints')
            if not isinstance(points,list) or not 1<=len(points)<=64:
                raise ValueError('路径点列表无效或超过上限。')
            for p in points: point(p)
            points=[dict(p) for p in points]
            usage=reserve(record['usage'],record['contract']['budget'],'path_check')
            base_observation=None
            body_age=None
            unavailable=False
            if source=='recorded_body':
                oid=payload.get('observationId') or record.get('latestObservation',{}).get('observationId')
                if not oid:
                    raise ValueError('请先采集真实机体估计，或明确选择假设起点。')
                packet,_=observation(self.store,mid,oid)
                body=packet.get('bodyEstimateAfter',{})
                if (not isinstance(body,dict) or not body.get('available') or body.get('source')!='getMultirotorState.kinematics_estimated' or
                    body.get('frame')!='airsim_ned'):
                    raise ValueError('机体估计不可用，不能替换成相机位置。')
                point(body.get('pose'))
                points.insert(0,dict(body['pose']))
                base_observation=oid
                same_clock=packet.get('clockSessionId')==self.session
                received=body.get('receivedMonotonicNs')
                if same_clock and type(received) is int:
                    age=time.monotonic_ns()-received
                    body_age=age/1e9 if age>=0 else None
                unavailable=body_age is None or body_age>1
            elif source!='hypothetical':
                raise ValueError('startSource 必须为 recorded_body 或 hypothetical。')
            elif payload.get('observationId'):
                raise ValueError('假设路径不能冒充真实观测关联。')
            result=check_path(region,points,payload.get('frame','airsim_ned'))
            result.update(pathCheckId='path-'+uuid.uuid4().hex,missionId=mid,runId=record['runId'],
                taskVersion=record['contract']['taskVersion'],planVersion=record['contract']['planVersion'],
                runConfigDigest=record['contract']['runConfigDigest'],commandVersion=record.get('commandVersion',0),
                startSource=source,baseObservationId=base_observation,bodyAgeSeconds=body_age,
                poseTiming='separately_read_body_estimate_not_image_synchronized' if base_observation else 'hypothetical',
                acceptedAsCompletionEvidence=False)
            result['blockingReasons'].append('hypothetical_start' if source=='hypothetical' else 'historical_pose_not_execution_authority')
            if unavailable: result['blockingReasons'].append('body_pose_not_current')
            if any(c['kind'] in ('avoid','numeric_limit') for c in record['contract']['constraints']):
                result['blockingReasons'].append('task_constraints_require_independent_geometry_review')
            self.store.change(mid,'path_check_completed',result,latestPathCheck=result,usage=usage)
            return result

    def _analyze_unmetered(self, mid, payload):
        record=self.store.get(mid)
        oid=payload.get('observationId') or record.get('latestObservation',{}).get('observationId')
        if not oid:
            raise ValueError('请先采集真实观测。')
        if not self.perception_status()['available']:
            raise Conflict('独立感知服务未就绪，请使用研究启动入口。')
        data={k:payload[k] for k in ('backend','queries','pixel','mode','validUntilMonotonicNs') if k in payload}
        data.update(missionId=mid,observationId=oid)
        http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req=urllib.request.Request('http://127.0.0.1:5181/api/perception/analyze',
            data=json.dumps(data).encode('utf-8'),headers={'Content-Type':'application/json'})
        try:
            with http.open(req,timeout=90) as response:
                result=json.load(response)
        except urllib.error.HTTPError as exc:
            error=json.loads(exc.read())
            raise Conflict(error.get('message') or error.get('error','感知请求失败')) from None
        if result.get('missionId')!=mid or result.get('runId')!=record['runId'] or result.get('observationId')!=oid:
            raise ValueError('感知结果归属不匹配。')
        packet,_=observation(self.store,mid,oid)
        perception_result(self.store,result,packet)
        # Historical diagnostics can be stored after task end, but never satisfy the task.
        result['acceptedAsCompletionEvidence']=False
        self.store.change(mid,'perception_diagnostic',result,latestPerception=result)
        return result

    def close(self):
        with self.operations:
            self.closed.set()
        for thread in self.diagnostic_threads.values():
            thread.join(timeout=3)
        self.motion_observations.close()
        for thread in list(self.threads.values()):
            thread.join(timeout=27)
        for record in self.store.list():
            if record['state'] in ('running', 'paused'):
                self.store.change(record['id'], 'runtime_shutdown', state='interrupted')
                thread = self.threads.get(record['id'])
                if thread is None or not thread.is_alive():
                    self.reconcile_capture(record['id'])
        self.surveys.finished.wait(timeout=18)
        if (not any(t.is_alive() for t in self.threads.values()) and self.surveys.finished.is_set() and
            not self.motion_observations.active()):
            self.root_lock.close()
