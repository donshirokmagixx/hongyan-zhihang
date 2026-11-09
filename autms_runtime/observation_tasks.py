"""Durable contracts for the reviewed checkpoint RGBD route, not semantic missions.

Only start/abort submit an existing runtime operation. Reads never resume motion,
adopt images, settle costs or alter either the task file or the native archives.
"""
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

from .motion_capture_ledger import normalize_budget
from .store import Conflict, MissionNotFound
from .dispatch import StartNotDispatched, CaptureNotStarted


_TASK = re.compile(r'observation-task-[a-f0-9]{32}')
_RUN = re.compile(r'vertical-[a-f0-9]{32}')
_TOKEN = re.compile(r'[A-Za-z0-9_.:-]{1,128}')
_PENDING = {'start_attempted', 'accepted', 'abort_requested', 'dispatch_unknown', 'interrupted'}
_TERMINAL = {'passed', 'failed_landed', 'preflight_rejected', 'interrupted_landed', 'interrupted_scene_ended'}
_MARKERS = ('vertical_trial_unresolved.json', 'motion_capture_unresolved.json',
            'execution_unresolved.json', 'camera_unresolved.json', 'collision_probe_unresolved.json')
_MAX_JSON = 2 * 1024 * 1024
TEMPLATE = 'checkpoint_rgbd_return_v1'


def _now():
    return datetime.now(timezone.utc).isoformat()


def _raw(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(',', ':')).encode('utf-8')


def _digest(value):
    return hashlib.sha256(_raw(value)).hexdigest()


def _identifier(value, pattern, label):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError('Invalid ' + label)
    return value


def _reference(value):
    keys = {'profileId', 'artifactSha256', 'expectedExecutorInstance'}
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError('An exact horizontal profile reference is required')
    _identifier(value['profileId'], re.compile(r'horizontal-[a-f0-9]{32}'), 'horizontal profile ID')
    _identifier(value['artifactSha256'], re.compile(r'[a-f0-9]{64}'), 'profile hash')
    _identifier(value['expectedExecutorInstance'], _TOKEN, 'executor instance')
    return copy.deepcopy(value)


def _contract(payload):
    required = {'template', 'profileReference', 'landingPolicy'}
    if (not isinstance(payload, dict) or not required <= set(payload) or
            set(payload) - required - {'captureBudget'}):
        raise ValueError('Expected template, profileReference, landingPolicy and optional captureBudget')
    if payload['template'] != TEMPLATE:
        raise ValueError('Only the reviewed checkpoint RGBD return template is supported')
    if payload['landingPolicy'] not in ('return_and_land', 'no_landing'):
        raise ValueError('Unknown landing policy')
    reference = _reference(payload['profileReference'])
    budget = normalize_budget(payload.get('captureBudget'))
    blocked = ['no_landing_hold_and_handover_not_verified'] if payload['landingPolicy'] == 'no_landing' else []
    operations = [dict(kind='takeoff', controller='reviewed_native_trial'),
                  dict(kind='move_checkpoint', referenceFrame='vehicle_local_ned',
                       directionReference='fixed_ned_axes_not_body_heading',
                       displacementMeters=dict(x=.4,y=0.,z=0.)),
                  dict(kind='checkpoint_hold', seconds=1., extendForCapture=False),
                  dict(kind='capture_rgbd_once', width=640, height=360, cameraName='0'),
                  dict(kind='return_original_home'), dict(kind='land_and_release')]
    original = ('按已审核路线起飞，沿NED固定+X方向到相对原home为0.4米的观察点，在原停稳窗口采集一组RGB与深度，'
                '然后返回原基地并降落。' if not blocked else
                '要求观察采集后返回基地且不降落。空中保持与任务交接尚未验证，本任务阻塞，不执行参考路线。')
    return dict(schemaVersion='1.0', template=TEMPLATE, originalText=original,
        sourceMode='reviewed_fixed_template', profileReference=reference,
        landingPolicy=payload['landingPolicy'], captureBudget=budget,
        operations=operations if not blocked else [], supportedTemplatePlan=operations,
        executionEligible='blocked' if blocked else 'unknown_until_live_precheck', blockingReasons=blocked,
        versionBinding='resolved_from_actual_accepted_native_run',
        capabilities=dict(fixedCheckpointRoute=True, singleRgbdCapture=True, abortRequest=True,
                          arbitraryRoute=False, pause=False, noLanding=False, airborneHandover=False,
                          semanticTargetVerification=False),
        missionSuccess='unknown', acceptedAsCompletionEvidence=False)


class ObservationTasks:
    def __init__(self, runtime):
        self.runtime = runtime
        self.root = Path(runtime.store.root).resolve()
        self.directory = self.root / 'observation_tasks'
        self.marker = self.root / 'observation_task_dispatch_unresolved.json'
        self._safe(self.directory)
        self.directory.mkdir(exist_ok=True)

    def _safe(self, path):
        path = Path(path)
        relative = path.relative_to(self.root)
        current = self.root
        for part in relative.parts:
            current = current / part
            if current.is_symlink():
                raise ValueError('Observation task paths cannot contain symlinks')
            try:
                stat = current.lstat()
            except FileNotFoundError:
                continue
            if getattr(stat, 'st_file_attributes', 0) & 0x400:
                raise ValueError('Observation task paths cannot contain reparse points')
        path.resolve().relative_to(self.root)
        return path

    def _path(self, task_id):
        _identifier(task_id, _TASK, 'observation task ID')
        return self._safe(self.directory / (task_id + '.json'))

    def _read(self, path):
        path = self._safe(path)
        if path.stat().st_size > _MAX_JSON:
            raise ValueError('Observation task JSON exceeds limit')
        def pairs(items):
            result = {}
            for key, value in items:
                if key in result:
                    raise ValueError('Duplicate observation task JSON key')
                result[key] = value
            return result
        def invalid(_):
            raise ValueError('Non-finite observation task JSON')
        return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=pairs, parse_constant=invalid)

    def _atomic(self, path, value):
        path = self._safe(path)
        raw = _raw(value)
        if len(raw) > _MAX_JSON:
            raise ValueError('Observation task JSON exceeds limit')
        temporary = self._safe(path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp'))
        try:
            with temporary.open('xb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            self._safe(path)
            os.replace(str(temporary), str(path))
        finally:
            if temporary.exists():
                temporary.unlink()

    def _load(self, task_id):
        try:
            task = self._read(self._path(task_id))
        except FileNotFoundError:
            raise MissionNotFound(task_id) from None
        if (not isinstance(task, dict) or task.get('id') != task_id or task.get('schemaVersion') != '1.0' or
                task.get('source') != 'observation_task' or
                task.get('contractSha256') != _digest(task.get('contract')) or
                task.get('state') not in {'draft','blocked','reconciled','rejected'} | _PENDING or
                task.get('runId') is not None and not _RUN.fullmatch(str(task['runId']))):
            raise ValueError('Observation task identity, version, state or contract hash differs')
        contract = task['contract']
        expected = _contract(dict(template=contract.get('template'), profileReference=contract.get('profileReference'),
            landingPolicy=contract.get('landingPolicy'), captureBudget=contract.get('captureBudget')))
        if contract != expected:
            raise ValueError('Stored observation contract differs from the supported template')
        if task['runId'] is not None:
            accepted = task.get('acceptedReceipt')
            if (not isinstance(accepted, dict) or accepted.get('runId') != task['runId'] or
                    accepted.get('executorInstance') != contract['profileReference']['expectedExecutorInstance']):
                raise ValueError('Stored accepted receipt differs from the exact task run')
        return task

    def _save(self, task, kind, **fields):
        task = copy.deepcopy(task)
        stamp = _now()
        task.update(fields, updatedAt=stamp)
        task['events'].append(dict(seq=len(task['events'])+1, eventType=kind, recordedAt=stamp,
                                   taskId=task['id'], runId=task.get('runId'), payload=copy.deepcopy(fields)))
        self._atomic(self._path(task['id']), task)
        return task

    @staticmethod
    def _capture_not_started_proof(task):
        return (task.get('runId') is not None and task.get('captureInitialization') ==
                dict(state='not_started', runId=task['runId'], ownerInstance=task['ownerInstance'],
                     reason='before_capture_worker_registration'))

    def _mark(self, task, reason):
        marker = dict(schemaVersion='1.0', taskId=task['id'], requestId=task.get('startRequestId'),
                      ownerInstance=task.get('ownerInstance'), runId=task.get('runId'), reason=reason)
        if self.marker.exists():
            previous = self._read(self.marker)
            if any(previous.get(key) != marker[key] for key in
                   ('schemaVersion', 'taskId', 'requestId', 'ownerInstance', 'runId')):
                raise Conflict('Another observation task owns the unresolved dispatch marker')
        self._atomic(self.marker, marker)

    def create(self, payload):
        contract = _contract(payload)
        with self.runtime.operations:
            self.runtime.ensure_writable()
            identifier = 'observation-task-' + uuid.uuid4().hex
            stamp = _now()
            task = dict(schemaVersion='1.0', source='observation_task', id=identifier,
                        state='blocked' if contract['blockingReasons'] else 'draft', runId=None,
                        contract=contract, contractSha256=_digest(contract), createdAt=stamp, updatedAt=stamp,
                        ownerInstance=None, startRequestId=None, dispatchAttempted=False,
                        blockingReasons=copy.deepcopy(contract['blockingReasons']), missionSuccess='unknown', events=[])
            return self._save(task, 'task_created')

    def list(self):
        with self.runtime.operations:
            self._safe(self.directory)
            return sorted([self._load(path.stem) for path in self.directory.glob('observation-task-*.json')],
                          key=lambda task: task['createdAt'], reverse=True)

    def get(self, task_id):
        with self.runtime.operations:
            return self._load(task_id)

    def pending(self):
        with self.runtime.operations:
            result = [dict(taskId=task['id'], state=task['state'], runId=task['runId'],
                           reasons=task.get('blockingReasons', []))
                      for task in self.list() if task['state'] in _PENDING]
            if self.marker.exists():
                marker = self._read(self.marker)
                if not any(row['taskId'] == marker.get('taskId') for row in result):
                    result.append(dict(taskId=marker.get('taskId'), state='blocked', runId=marker.get('runId'),
                                       reasons=[marker.get('reason', 'dispatch_marker_requires_reconciliation')]))
            return result

    def start(self, task_id, payload):
        if not isinstance(payload, dict) or set(payload) != {'requestId'}:
            raise ValueError('Start requires only a durable requestId')
        _identifier(payload['requestId'], _TOKEN, 'start request ID')
        with self.runtime.operations:
            task = self._load(task_id)
            if task['dispatchAttempted']:
                return task  # All repeated starts are reads, including a new client token.
            if task['state'] != 'draft' or task['contract']['blockingReasons']:
                raise Conflict('This task contract is blocked and cannot start')
            self.runtime.ensure_writable()
            if self.pending():
                raise Conflict('An observation task still requires reconciliation')
            task = self._save(task, 'start_attempted', state='start_attempted', dispatchAttempted=True,
                              startRequestId=payload['requestId'], ownerInstance=self.runtime.session)
            accepted_seen = []
            def accepted(receipt):
                nonlocal task
                if not isinstance(receipt, dict):
                    raise ValueError('Native accepted receipt is missing')
                if set(receipt) & {'token', 'ownerInstance'}:
                    raise ValueError('Private native credentials cannot enter a task record')
                run_id = _identifier(receipt.get('runId'), _RUN, 'accepted native run ID')
                if receipt.get('executorInstance') != task['contract']['profileReference']['expectedExecutorInstance']:
                    raise ValueError('Accepted executor differs from the frozen task reference')
                accepted_seen.append(run_id)
                task = self._save(task, 'native_run_accepted', state='accepted', runId=run_id,
                                  acceptedReceipt=copy.deepcopy(receipt), blockingReasons=[])
                self._mark(task, 'accepted_native_run_requires_final_reconciliation')
            try:
                native_payload = dict(task['contract']['profileReference'], captureBudget=task['contract']['captureBudget'])
                self.runtime.start_task_observation_trial(native_payload, accepted)
                if not accepted_seen:
                    raise Conflict('Native start returned without a durable accepted callback')
                return task
            except Exception as error:
                if isinstance(error, StartNotDispatched) and not accepted_seen:
                    return self._save(task, 'native_start_rejected_before_dispatch', state='rejected',
                                      blockingReasons=[str(error)[:500]], dispatchOutcome='not_dispatched')
                reason = 'native_dispatch_outcome_requires_reconciliation:' + type(error).__name__
                # If accepted persistence failed, preserve the exact observed ID in the marker,
                # but do not silently claim it is a successfully persisted task binding.
                marker_task = dict(task, runId=task.get('runId') or (accepted_seen[-1] if accepted_seen else None))
                try:
                    self._mark(marker_task, reason)
                finally:
                    proof = {}
                    if (isinstance(error, CaptureNotStarted) and task.get('runId') is not None and
                            task['runId'] == error.run_id):
                        proof['captureInitialization'] = dict(state='not_started', runId=task['runId'],
                            ownerInstance=task['ownerInstance'], reason='before_capture_worker_registration')
                    task = self._save(task, 'dispatch_outcome_unconfirmed', state='dispatch_unknown',
                                      blockingReasons=[reason], **proof)
                return task

    def abort(self, task_id, payload):
        if not isinstance(payload, dict) or set(payload) != {'requestId'}:
            raise ValueError('Abort requires only a durable requestId')
        _identifier(payload['requestId'], _TOKEN, 'abort request ID')
        with self.runtime.operations:
            task = self._load(task_id)
            if not task['runId']:
                raise Conflict('No exact accepted run is bound to this task')
            if task.get('abortRequestId') or task['state'] == 'reconciled':
                return task
            if task['ownerInstance'] != self.runtime.session:
                raise Conflict('This runtime does not hold the task control lease')
            task = self._save(task, 'abort_requested', state='abort_requested', abortRequestId=payload['requestId'])
            try:
                self.runtime.abort_vertical_trial(task['runId'])
            except Exception as error:
                task = self._save(task, 'abort_receipt_unconfirmed', abortError=type(error).__name__)
            return task

    def _execution(self, task):
        if task['runId'] is None:
            return None
        execution = self.runtime.horizontal_observation_report(task['runId'])
        trial = execution.get('trial', {})
        if trial.get('runId') != task['runId'] or trial.get('captureMode') != 'checkpoint_rgbd_once':
            raise ValueError('Task native run ownership or capture mode differs')
        reference = task['contract']['profileReference']
        actual = trial.get('horizontalAuthorization', {}).get('reference', {})
        if (actual != dict(id=reference['profileId'], artifactSha256=reference['artifactSha256']) or
                trial.get('grant', {}).get('binding', {}).get('executorInstance') != reference['expectedExecutorInstance']):
            raise ValueError('Task frozen profile or executor differs from the native run')
        capture = execution.get('observationCapture')
        if capture is not None:
            if (capture.get('runId') != task['runId'] or
                    capture.get('binding') != trial.get('grant', {}).get('binding') or
                    capture.get('ownerInstance') != task['ownerInstance']):
                raise ValueError('Task capture ledger belongs to another run')
            packet = capture.get('packet')
            if packet and (packet.get('runId') != task['runId'] or packet.get('ownerKind') != 'motion_trial' or
                           'missionId' in packet or
                           'binding' in packet and packet['binding'] != trial.get('grant', {}).get('binding')):
                raise ValueError('Task observation belongs to another owner')
        return execution

    def report(self, task_id):
        with self.runtime.operations:
            task = self._load(task_id)
            execution = self._execution(task)
            trial = execution['trial'] if execution else {}
            capture = execution.get('observationCapture') if execution else None
            released = (trial.get('state') in {'passed','failed_landed','interrupted_landed'} and
                        trial.get('apiReleaseConfirmed') is True and
                        trial.get('groundStopConfirmed') is True and
                        trial.get('lastTelemetry', {}).get('landed') is True and
                        trial.get('lastTelemetry', {}).get('apiControl') is False)
            result = dict(motion=trial.get('state', 'not_started'),
                          capture=(capture.get('state', 'unknown') if capture is not None else
                                   'not_started' if self._capture_not_started_proof(task) else 'not_collected'),
                          controlSession='released' if released else ('unknown' if execution else 'not_started'),
                          semanticMission='unknown', acceptedAsCompletionEvidence=False)
            if trial.get('state') == 'quarantined' or trial.get('quarantined') is True:
                derived = 'blocked'
            elif task['state'] == 'reconciled':
                derived = 'completed_unverified' if result['motion'] == 'passed' and result['capture'] == 'captured_unverified' else 'ended_unconfirmed'
            elif task['state'] in ('dispatch_unknown','interrupted'):
                derived = 'blocked'
            elif trial.get('state') in _TERMINAL:
                derived = 'awaiting_reconciliation'
            elif execution:
                derived = 'running'
            else:
                derived = task['state']
            task = dict(task, derivedState=derived)
            return dict(task=task, contract=task['contract'], execution=execution,
                        observationCapture=capture, result=result, events=task['events'],
                        missionSuccess='unknown', acceptedAsCompletionEvidence=False)

    def reconcile(self, task_id):
        with self.runtime.operations:
            task = self._load(task_id)
            if task['state'] == 'reconciled' and not self.marker.exists():
                return task
            if not task['runId']:
                raise Conflict('Dispatch has no durable exact run binding; automatic release is blocked')
            execution = self._execution(task)
            trial = execution['trial']
            capture = execution.get('observationCapture')
            if trial.get('state') not in _TERMINAL or trial.get('quarantined'):
                raise Conflict('The exact native run is not confirmed terminal')
            if any((self.root / name).exists() for name in _MARKERS):
                raise Conflict('Native execution or capture ownership remains unresolved')
            if capture is None:
                if not self._capture_not_started_proof(task):
                    raise Conflict('No durable proof that capture initialization never started')
                capture_root = self._safe(self.root / 'motion_captures')
                capture_folder = self._safe(capture_root / task['runId'])
                confirm = getattr(getattr(self.runtime, 'motion_observations', None), 'confirm_not_started', None)
                if capture_folder.exists() or not callable(confirm) or confirm(task['runId']) is not True:
                    raise Conflict('Capture absence or inactive worker state cannot be confirmed')
                capture_state = 'not_started'
            else:
                if (capture.get('finalized') is not True or
                        capture.get('usageRecovery', {}).get('state') != 'reconciled' or
                        capture.get('usageRecovery', {}).get('workerExitConfirmed') is not True):
                    raise Conflict('Capture process exit and accounting have not been reconciled')
                capture_state = capture['state']
            if self.marker.exists():
                marker = self._read(self.marker)
                if (marker.get('taskId') != task_id or marker.get('requestId') != task['startRequestId'] or
                        marker.get('ownerInstance') != task['ownerInstance'] or
                        marker.get('runId') != task['runId']):
                    raise Conflict('Unresolved task marker ownership differs')
            if task['state'] != 'reconciled':
                task = self._save(task, 'task_reconciled', state='reconciled', blockingReasons=[],
                                  reconciliation=dict(checkedAt=_now(), nativeState=trial['state'],
                                                      captureState=capture_state, replayed=False,
                                                      captureNeverStarted=capture is None,
                                                      missionSuccess='unknown'))
            if self.marker.exists():
                self._safe(self.marker).unlink()
            return task

    def recover(self):
        """Mark abandoned dispatches; never resume, infer a run ID or send commands."""
        with self.runtime.operations:
            recovered = []
            for task in self.list():
                if task['state'] not in _PENDING:
                    continue
                if task.get('ownerInstance') == self.runtime.session:
                    continue
                if task['state'] != 'interrupted':
                    task = self._save(task, 'runtime_interrupted', state='interrupted',
                                      blockingReasons=['runtime_restarted_no_motion_replay'])
                preserved_observed_run = False
                if task['runId'] is None and self.marker.exists():
                    marker = self._read(self.marker)
                    # Acceptance may have been observed immediately before its task-file
                    # write failed. Preserve that marker without turning it into a binding.
                    preserved_observed_run = (marker.get('taskId') == task['id'] and
                        marker.get('requestId') == task['startRequestId'] and
                        marker.get('ownerInstance') == task['ownerInstance'] and
                        isinstance(marker.get('runId'), str) and _RUN.fullmatch(marker['runId']))
                if not preserved_observed_run:
                    self._mark(task, 'runtime_restarted_no_motion_replay')
                recovered.append(task['id'])
            return recovered
