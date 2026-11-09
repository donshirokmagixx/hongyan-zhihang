"""Durable, bounded accounting for one read-only airborne RGB/depth request.

The append-only journal is authoritative; state.json is a replaceable projection.
No function calls AirSim, controls flight, resumes a request or adopts recovered
orphan observations. A worker receipt alone never proves process exit.
"""
import array
import ast
import copy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
import sys
import threading
import time
import uuid

from .data_lock import DataLock, lock_available
from .process_identity import ProcessHandle
from .vertical_guard import _binding, _point

_RUN = re.compile(r'vertical-[a-f0-9]{32}')
_OBS = re.compile(r'obs-[a-f0-9]{32}')
_TEXT = re.compile(r'[A-Za-z0-9_.:-]{1,160}')
_FILES = {'rgb.png', 'depth_planar.npy', 'metadata.json'}
_MAX_JSON = 256*1024
_MAX_BYTES = 16*1024*1024


class MotionCaptureConflict(ValueError):
    pass


def normalize_budget(value=None):
    """Validate desired limits before any motion is submitted."""
    if value is None:
        value = dict(maxFrames=1, maxArtifactBytes=8388608, maxRequestSeconds=.8)
    if (not isinstance(value, dict) or set(value) != {'maxFrames', 'maxArtifactBytes', 'maxRequestSeconds'} or
            type(value['maxFrames']) is not int or value['maxFrames'] != 1 or
            type(value['maxArtifactBytes']) is not int or not 1 <= value['maxArtifactBytes'] <= _MAX_BYTES or
            type(value['maxRequestSeconds']) not in (int, float) or
            not math.isfinite(value['maxRequestSeconds']) or not 0 < value['maxRequestSeconds'] <= 1):
        raise ValueError('One frame, at most 16MiB and at most one second required')
    return dict(value, maxRequestSeconds=float(value['maxRequestSeconds']))


def _name(value, kind):
    if not isinstance(value, str) or not _TEXT.fullmatch(value):raise ValueError('Invalid '+kind)
    return value


def _run(value):
    if not isinstance(value, str) or not _RUN.fullmatch(value):raise ValueError('Invalid motion run ID')
    return value


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


def _json(raw):
    def pairs(items):
        out = {}
        for key, value in items:
            if key in out:raise ValueError('Duplicate JSON key')
            out[key] = value
        return out
    def invalid(_):raise ValueError('Non-finite JSON value')
    return json.loads(raw.decode('utf-8'), object_pairs_hook=pairs, parse_constant=invalid)


def _identity(value):
    if (not isinstance(value, dict) or set(value) != {'pid','creationTicks','executable'} or
            type(value['pid']) is not int or value['pid'] <= 0 or
            not isinstance(value['creationTicks'], str) or not re.fullmatch(r'[1-9][0-9]{0,23}', value['creationTicks']) or
            not isinstance(value['executable'], str) or not Path(value['executable']).is_absolute()):
        raise ValueError('Exact worker PID, creation and executable required')
    return dict(value)


def _canonical_identity(value):
    return dict(value, executable=str(value['executable']).replace('\\','/').casefold())


def _process_alive(expected):
    try:
        with ProcessHandle(expected['pid']) as handle:
            exited = handle.exited()
            if type(exited) is not bool:raise ValueError('Worker exit state unavailable')
            if exited:return False
            actual = handle.identity()
            if actual['creationTicks'] == expected['creationTicks']:
                if _canonical_identity(actual) != _canonical_identity(expected):
                    raise ValueError('Worker creation has inconsistent executable identity')
                return True
            return False  # A reused PID is not the old generation.
    except ProcessLookupError:
        return False


def _png(path):
    raw = path.read_bytes()
    if (len(raw) < 33 or raw[:8] != b'\x89PNG\r\n\x1a\n' or raw[12:16] != b'IHDR' or
            struct.unpack('>II',raw[16:24]) != (640,360)):
        raise ValueError('RGB PNG dimensions or header invalid')
    return raw


def _depth(path):
    raw = path.read_bytes()
    if len(raw) < 10 or raw[:6] != b'\x93NUMPY':raise ValueError('Depth NPY header invalid')
    if raw[6:8] == b'\x01\x00':offset = 10;size = struct.unpack('<H',raw[8:10])[0]
    elif raw[6:8] == b'\x02\x00' and len(raw) >= 12:offset = 12;size = struct.unpack('<I',raw[8:12])[0]
    else:raise ValueError('Unsupported depth NPY version')
    if not 0 < size <= 1024 or offset+size > len(raw):raise ValueError('Unbounded depth NPY header')
    spec = ast.literal_eval(raw[offset:offset+size].decode('ascii').strip())
    if (not isinstance(spec,dict) or spec.get('shape') != (360,640) or spec.get('fortran_order') is not False or
            spec.get('descr') not in ('<f4','=f4','f4') or len(raw)-offset-size != 640*360*4):
        raise ValueError('Depth shape, type or byte count invalid')
    values = array.array('f');values.frombytes(raw[offset+size:])
    if sys.byteorder != 'little':values.byteswap()
    valid = sum(math.isfinite(v) and 0 < v < 1000 for v in values)
    if not valid:raise ValueError('Depth has no valid values')
    return raw,valid/(640*360)


class MotionCaptureLedger:
    def __init__(self, root, owner_instance, *, process_alive=None, lock_probe=None, clock=time.monotonic):
        self.root = Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.owner = _name(owner_instance,'runtime owner');self.clock = clock
        self.marker = self.root/'motion_capture_unresolved.json'
        self.lock = threading.RLock();self.process_alive = process_alive or _process_alive
        self.lock_probe = lock_probe or lock_available

    def _folder(self, run_id):
        path = (self.root/'motion_captures'/_run(run_id)).resolve();path.relative_to(self.root)
        return path

    def _load(self, run_id):
        folder = self._folder(run_id);file = folder/'events.jsonl'
        if file.stat().st_size > 4*1024*1024:raise MotionCaptureConflict('Capture journal exceeds bound')
        raw = file.read_bytes()
        if not raw or not raw.endswith(b'\n'):raise MotionCaptureConflict('Capture journal is incomplete; no replay allowed')
        last = None;initial = None
        for seq,line in enumerate(raw.splitlines(),1):
            row = _json(line);record = row.get('record')
            if (len(line) > _MAX_JSON or row.get('seq') != seq or row.get('runId') != run_id or
                    not isinstance(record,dict) or record.get('seq') != seq or record.get('runId') != run_id or
                    record.get('ownerKind') != 'motion_trial'):
                raise MotionCaptureConflict('Capture journal identity or sequence differs')
            immutable = {k:record.get(k) for k in ('schemaVersion','runId','ownerKind','ownerInstance','reservationId','binding','budget')}
            if initial is None:initial = immutable
            elif initial != immutable:raise MotionCaptureConflict('Capture reservation changed in journal')
            _binding(record['binding']);normalize_budget(record['budget']);last = record
        return last

    def _marker_value(self, record):
        return dict(schemaVersion='1.0',ownerKind='motion_trial',runId=record['runId'],
                    ownerInstance=record['ownerInstance'],reservationId=record['reservationId'])

    def _owned(self, record, current_owner=True):
        if current_owner and record['ownerInstance'] != self.owner:raise MotionCaptureConflict('Another runtime owns this capture')
        if not self.marker.exists() or _json(self.marker.read_bytes()) != self._marker_value(record):
            raise MotionCaptureConflict('Capture ownership marker changed or disappeared')

    def _commit(self, record, kind, require_marker=True):
        if require_marker:self._owned(record,current_owner=False)
        record = copy.deepcopy(record);record['seq'] += 1
        record['updatedAt'] = datetime.now(timezone.utc).isoformat()
        row = dict(kind=kind,seq=record['seq'],runId=record['runId'],record=record)
        raw = _encoded(row)
        if len(raw) > _MAX_JSON:raise MotionCaptureConflict('Capture record exceeds bound')
        folder = self._folder(record['runId'])
        with (folder/'events.jsonl').open('ab') as stream:
            stream.write(raw+b'\n');stream.flush();os.fsync(stream.fileno())
        temporary = folder/'state.json.tmp'
        with temporary.open('wb') as stream:stream.write(_encoded(record));stream.flush();os.fsync(stream.fileno())
        temporary.replace(folder/'state.json')
        if require_marker:self._owned(record,current_owner=False)
        return record

    def read(self, run_id):
        with self.lock:return copy.deepcopy(self._load(_run(run_id)))

    def pending(self):
        """Read-only health projection; no process check, append or reconciliation."""
        with self.lock:
            if not self.marker.exists():return []
            try:
                marker = _json(self.marker.read_bytes());record = self._load(marker['runId'])
                if marker != self._marker_value(record):raise ValueError('Marker does not match journal')
                return [dict(runId=record['runId'],state=record['state'],ownerInstance=record['ownerInstance'],
                             usageRecovery=copy.deepcopy(record['usageRecovery']))]
            except (ValueError,KeyError,OSError,TypeError):
                return [dict(runId=None,state='blocked',usageRecovery=dict(state='blocked',reasons=['capture_marker_or_journal_unreadable']))]

    def reserve(self, run_id, binding, budget=None):
        run_id = _run(run_id);bound = _binding(binding);budget = normalize_budget(budget)
        if bound['runId'] != run_id:raise ValueError('Capture binding run differs')
        with self.lock,DataLock(self.root/'motion_capture_ledger.lock'):
            folder = self._folder(run_id)
            if folder.exists():raise MotionCaptureConflict('Motion capture archive is immutable')
            flight = self.root/'vertical_trial_unresolved.json'
            if flight.exists() and _json(flight.read_bytes()).get('runId') != run_id:
                raise MotionCaptureConflict('Another flight owns the runtime')
            record = dict(schemaVersion='1.0',ownerKind='motion_trial',runId=run_id,binding=bound,
                ownerInstance=self.owner,reservationId='capture-reservation-'+uuid.uuid4().hex,budget=budget,
                seq=0,state='reserved',worker=None,request=None,workerStats=None,packet=None,finalized=False,
                usage=dict(sensorFrameRequests=0,sensorFramesPersisted=0,acceptedObservations=0,
                           discardedObservations=0,artifactBytes=0,partialArtifacts=0),
                usageRecovery=dict(state='pending',reasons=['capture_worker_exit_and_artifacts_not_reconciled'],evidenceAdopted=False),
                missionSuccess='unknown',acceptedAsCompletionEvidence=False,motionReplayAllowed=False)
            try:
                with self.marker.open('xb') as stream:
                    stream.write(_encoded(self._marker_value(record)));stream.flush();os.fsync(stream.fileno())
            except FileExistsError:raise MotionCaptureConflict('Another capture owns the data directory') from None
            folder.mkdir(parents=True,exist_ok=False)
            return copy.deepcopy(self._commit(record,'capture_reserved'))

    def register_worker(self, run_id, worker_id, process_identity):
        worker_id = _name(worker_id,'worker ID');identity = _identity(process_identity)
        with self.lock,DataLock(self.root/'motion_capture_ledger.lock'):
            record = self._load(run_id);self._owned(record)
            worker = dict(workerId=worker_id,processIdentity=identity,activationProtocol='identity_before_activate_v1')
            if record['worker'] is not None:
                if record['worker'] == worker:return copy.deepcopy(record)
                raise MotionCaptureConflict('A different capture worker is already registered')
            if record['request'] is not None:raise MotionCaptureConflict('Cannot replace a requested capture worker')
            record.update(worker=worker,state='preparing')
            return copy.deepcopy(self._commit(record,'capture_worker_registered'))

    def request(self, run_id, request_id, window):
        request_id = _name(request_id,'capture request ID')
        if not isinstance(window,dict):raise ValueError('Capture window required')
        window = copy.deepcopy(window);_name(window.get('windowId'),'window ID')
        bound = _binding(window.get('binding'));_encoded(window)
        with self.lock,DataLock(self.root/'motion_capture_ledger.lock'):
            record = self._load(run_id);self._owned(record)
            if not record['worker']:raise MotionCaptureConflict('Worker identity must be persisted before a request')
            if bound != record['binding']:raise MotionCaptureConflict('Capture window belongs to another execution')
            now = self.clock();deadline = window.get('runtimeDeadlineMonotonic')
            if (type(now) not in (int,float) or not math.isfinite(now) or
                    type(deadline) not in (int,float) or not math.isfinite(deadline) or
                    not 0 < deadline-now <= record['budget']['maxRequestSeconds']+1e-6):
                raise MotionCaptureConflict('Capture window expired or exceeds its runtime-local budget')
            if record['request'] is not None:
                if record['request']['requestId'] == request_id and record['request']['window'] == window:
                    return copy.deepcopy(record)
                raise MotionCaptureConflict('One-frame capture budget exhausted')
            record['usage']['sensorFrameRequests'] += 1
            record.update(state='capturing',request=dict(requestId=request_id,window=window,
                requestedAtMonotonic=float(now),resultReceivedAtMonotonic=None,state='requested',candidate=None,error=None))
            return copy.deepcopy(self._commit(record,'capture_requested'))

    def finish_request(self, run_id, request_id, packet=None, error=None, result_received_at=None):
        request_id = _name(request_id,'capture request ID')
        received = self.clock() if result_received_at is None else result_received_at
        if type(received) not in (int,float) or not math.isfinite(received):raise ValueError('Runtime-local result time required')
        if packet is not None and (not isinstance(packet,dict) or len(_encoded(packet)) > 128*1024):
            raise ValueError('Bounded observation packet required')
        with self.lock,DataLock(self.root/'motion_capture_ledger.lock'):
            record = self._load(run_id);self._owned(record);request = record['request']
            if not request or request['requestId'] != request_id:raise MotionCaptureConflict('Unregistered capture result')
            result = dict(candidate=copy.deepcopy(packet),error=None if error is None else str(error)[:500],
                          resultReceivedAtMonotonic=float(received))
            if request['state'] != 'requested':
                if all(request[k] == v for k,v in result.items()):return copy.deepcopy(record)
                raise MotionCaptureConflict('Capture result already has different contents')
            request.update(result,state='received');record['state'] = 'received'
            return copy.deepcopy(self._commit(record,'capture_result_received'))

    def _exit_reasons(self, record):
        worker = record['worker'];stats = record.get('workerStats') or {}
        if worker is None:
            if stats.get('processStarts') != 0 or stats.get('exitConfirmed') is not True:
                return ['capture_worker_identity_missing']
        else:
            try:
                alive = self.process_alive(worker['processIdentity'])
                if type(alive) is not bool:return ['capture_worker_exit_unknown']
                if alive:return ['capture_worker_alive']
            except (OSError,ValueError,KeyError):return ['capture_worker_identity_unavailable']
        try:
            available = self.lock_probe(self._folder(record['runId'])/'capture.lock')
            if available is not True:return ['capture_lock_still_owned']
        except OSError:return ['capture_lock_unavailable']
        return []

    def _packet(self, record, packet, directory, files):
        request = record['request']
        if (not isinstance(packet,dict) or not request or packet.get('ownerKind') != 'motion_trial' or
                packet.get('runId') != record['runId'] or packet.get('observationId') != directory.name or
                packet.get('ownerInstance') != record['ownerInstance'] or
                packet.get('workerId') != record['worker']['workerId'] or
                packet.get('captureRequestId') != request['requestId'] or
                packet.get('windowId') != request['window']['windowId'] or
                _binding(packet.get('binding')) != record['binding'] or 'missionId' in packet):
            raise MotionCaptureConflict('metadata_owner_request_window_or_binding_mismatch')
        if (packet.get('evidenceState') not in ('unknown','captured_unverified') or
                packet.get('missionSuccess','unknown') != 'unknown' or packet.get('acceptedAsCompletionEvidence',False) is not False):
            raise MotionCaptureConflict('metadata_claims_unverified_task_completion')
        window = request['window']
        for field in ('sensorTimestampNs','depthTimestampNs'):
            stamp = packet.get(field)
            if (not isinstance(stamp,str) or not re.fullmatch(r'[1-9][0-9]{0,19}',stamp) or
                    int(stamp) >= 2**64 or int(stamp) < int(window['openedSensorTimestampNs'])):
                raise ValueError('image_timestamp_predates_window_or_is_invalid')
        origin = _point(window['origin']);anchor = window['anchorZ']
        for field in ('bodyEstimateBefore','bodyEstimateAfter'):
            body = packet.get(field,{})
            p = _point(body.get('pose'));velocity = _point(body.get('linearVelocity'))
            stamp = body.get('sensorTimestampNs')
            if (body.get('available') is not True or body.get('landedState') != 1 or body.get('apiControl') is not True or
                    not isinstance(stamp,str) or not stamp.isdigit() or int(stamp) <= 0 or
                    math.sqrt(sum(v*v for v in velocity.values())) > .05 or
                    math.hypot(p['x']-origin['x']-.4,p['y']-origin['y']) > .05+1e-9 or
                    not 2.6-1e-9 <= origin['z']-p['z'] <= 3.+1e-9 or abs(p['z']-anchor) > .15+1e-9 or
                    any(abs(int(stamp)-int(packet[f])) > 200000000 for f in ('sensorTimestampNs','depthTimestampNs'))):
                raise ValueError('capture_body_support_or_sensor_pairing_invalid')
        scene_check = packet.get('sceneCheck',{})
        if (scene_check.get('settingsSha256') != window['settingsSha256'] or
                any(_binding(dict(record['binding'],sceneGeneration=scene_check.get(f))) != record['binding'] for f in ('before','after'))):
            raise MotionCaptureConflict('capture_scene_or_settings_mismatch')
        if set(files) != _FILES:raise ValueError('incomplete_artifact_set')
        rgb,depth = files['rgb.png'],files['depth_planar.npy']
        if (Path(packet.get('imageRef','')).resolve() != rgb.resolve() or
                Path(packet.get('depthRef','')).resolve() != depth.resolve()):
            raise MotionCaptureConflict('artifact_reference_mismatch')
        rgb_raw = _png(rgb);depth_raw,fraction = _depth(depth)
        if (hashlib.sha256(rgb_raw).hexdigest() != packet.get('sha256') or
                hashlib.sha256(depth_raw).hexdigest() != packet.get('depthSha256')):
            raise ValueError('artifact_hash_mismatch')
        sizes = sum(p.stat().st_size for p in files.values())
        info = packet.get('depth',{});intrinsics = packet.get('intrinsics',{})
        if (packet.get('artifactBytes') != sizes or info.get('available') is not True or
                (info.get('width'),info.get('height')) != (640,360) or
                (intrinsics.get('width'),intrinsics.get('height')) != (640,360) or
                type(info.get('validFraction')) not in (int,float) or abs(info['validFraction']-fraction) > 1e-6):
            raise ValueError('artifact_size_or_dimensions_mismatch')
        return packet

    def _snapshot(self, record):
        folder = self._folder(record['runId'])/'observations'
        result = dict(bytes=0,complete=0,partial=0,issues=[],fatal=[],packets=[])
        if not folder.exists():return result
        for directory in sorted(folder.iterdir()):
            try:
                if not directory.is_dir() or not _OBS.fullmatch(directory.name):
                    if directory.is_file():result['bytes'] += directory.stat().st_size
                    result['fatal'].append('unexpected_observation_entry:'+directory.name);continue
                if directory.resolve().parent != folder.resolve() or directory.is_symlink():
                    result['fatal'].append('observation_directory_outside_run:'+directory.name);continue
                files = {}
                for file in sorted(directory.iterdir()):
                    if file.resolve().parent != directory.resolve() or file.is_symlink() or not file.is_file():
                        result['fatal'].append('artifact_outside_run:'+directory.name+'/'+file.name);continue
                    size = file.stat().st_size;result['bytes'] += size
                    if file.name not in _FILES:
                        if file.name.endswith('.tmp'):
                            result['issues'].append('partial_temporary_artifact:'+directory.name+'/'+file.name)
                        else:result['fatal'].append('unexpected_artifact_file:'+directory.name+'/'+file.name)
                    elif size <= _MAX_BYTES:files[file.name] = file
                    else:result['fatal'].append('artifact_file_exceeds_bound:'+directory.name+'/'+file.name)
                metadata = files.get('metadata.json')
                if metadata is None:
                    result['partial'] += 1;result['issues'].append('partial_observation:'+directory.name);continue
                if metadata.stat().st_size > 128*1024:raise ValueError('metadata_exceeds_bound')
                packet = self._packet(record,_json(metadata.read_bytes()),directory,files)
                result['complete'] += 1;result['packets'].append(packet)
            except MotionCaptureConflict as error:
                result['fatal'].append(str(error)+':'+directory.name)
            except (OSError,ValueError,TypeError,KeyError,AttributeError,UnicodeError,SyntaxError):
                result['partial'] += 1;result['issues'].append('incomplete_or_corrupt_observation:'+directory.name)
        return result

    def _settle(self, record, allow_adopt):
        exit_reasons = self._exit_reasons(record);reasons = list(exit_reasons);snapshot = None;unconfirmed = []
        if not reasons:
            snapshot = self._snapshot(record);reasons.extend(snapshot['fatal'])
            usage = record['usage'];usage['artifactBytes'] = max(usage['artifactBytes'],snapshot['bytes'])
            usage['sensorFramesPersisted'] = max(usage['sensorFramesPersisted'],snapshot['complete'])
            usage['partialArtifacts'] = max(usage['partialArtifacts'],snapshot['partial'])
            request = record.get('request');candidate = None if request is None else request.get('candidate')
            eligible = (allow_adopt and not reasons and request and request['state'] == 'received' and
                not request['error'] and request['requestedAtMonotonic'] <= request['resultReceivedAtMonotonic'] <=
                request['window']['runtimeDeadlineMonotonic'] and usage['artifactBytes'] <= record['budget']['maxArtifactBytes'] and
                (record.get('workerStats') or {}).get('exitConfirmed') is True and
                not (record.get('workerStats') or {}).get('protocolFault'))
            if eligible and candidate in snapshot['packets'] and len(snapshot['packets']) == 1:
                record['packet'] = copy.deepcopy(candidate);usage['acceptedObservations'] = 1
            if not record['packet']:
                if not allow_adopt:unconfirmed.append('recovery_never_adopts_unaccepted_observations')
                if request is None:unconfirmed.append('capture_window_or_request_unavailable')
                elif request['state'] != 'received':unconfirmed.append('capture_result_missing')
                elif request['error']:unconfirmed.append('capture_result_error:'+request['error'])
                elif not request['requestedAtMonotonic'] <= request['resultReceivedAtMonotonic'] <= request['window']['runtimeDeadlineMonotonic']:
                    unconfirmed.append('capture_result_outside_runtime_window')
                if usage['artifactBytes'] > record['budget']['maxArtifactBytes']:unconfirmed.append('capture_artifact_budget_exceeded')
                if (record.get('workerStats') or {}).get('exitConfirmed') is not True:unconfirmed.append('capture_worker_exit_receipt_missing')
                if (record.get('workerStats') or {}).get('protocolFault'):unconfirmed.append('capture_protocol_fault')
                if not unconfirmed:unconfirmed.append('capture_artifacts_incomplete_or_not_adoptable')
            usage['discardedObservations'] = max(usage['discardedObservations'],usage['sensorFramesPersisted']-usage['acceptedObservations'])
        recovery = dict(state='blocked' if reasons else 'reconciled',reasons=reasons,evidenceAdopted=False,
                        motionReplayAllowed=False,workerExitConfirmed=not exit_reasons,
                        scope='motion_trial_rgb_depth_metadata_only')
        if snapshot is not None:
            recovery.update(observedArtifactBytes=snapshot['bytes'],completeArtifacts=snapshot['complete'],
                partialArtifacts=snapshot['partial'],artifactIssues=snapshot['issues'],
                artifactBudgetExceeded=record['usage']['artifactBytes'] > record['budget']['maxArtifactBytes'])
        recovery['unconfirmedReasons'] = unconfirmed
        record.update(usageRecovery=recovery,state='blocked' if reasons else 'captured_unverified' if record['packet'] else 'unconfirmed',
                      reason=reasons[0] if reasons else unconfirmed[0] if unconfirmed else None,
                      finalized=not reasons)
        return record

    def _finish(self, run_id, stats=None, allow_adopt=False):
        record = self._load(run_id)
        if record.get('finalized') and not self.marker.exists():return copy.deepcopy(record)
        self._owned(record,current_owner=allow_adopt)
        before = copy.deepcopy(record)
        if stats is not None:
            if not isinstance(stats,dict) or len(_encoded(stats)) > 16384:raise ValueError('Bounded worker statistics required')
            record['workerStats'] = copy.deepcopy(stats)
        record = self._settle(record,allow_adopt)
        if record != before:record = self._commit(record,'capture_worker_finished' if allow_adopt else 'capture_reconciled')
        if record['finalized']:
            self._owned(record,current_owner=False);self.marker.unlink()
        return copy.deepcopy(record)

    def finish_worker(self, run_id, stats):
        with self.lock,DataLock(self.root/'motion_capture_ledger.lock'):
            return self._finish(_run(run_id),stats,allow_adopt=True)

    def reconcile(self, run_id):
        """Verify exit and all bytes; never starts a worker or adopts orphan evidence."""
        with self.lock,DataLock(self.root/'motion_capture_ledger.lock'):
            return self._finish(_run(run_id),allow_adopt=False)
