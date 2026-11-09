"""Explicit offline retirement after the exact simulator generation has ended.

No simulator RPC, process termination, ground confirmation, or motion replay is
performed. Both service locks and an exclusive RPC-port reservation stay held
until the old ownership marker has been archived and retired.
"""
from contextlib import closing,contextmanager
from datetime import datetime, timezone
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import socket

from .control_lock import workspace_lock
from .data_lock import DataLock
from .process_identity import ProcessHandle
from .vertical_guard import _binding

TERMINAL='interrupted_scene_ended'
_MAX_BYTES=32*1024*1024


def _sha(raw):return hashlib.sha256(raw).hexdigest()


def _json(raw):
    def pairs(items):
        out={}
        for key,value in items:
            if key in out:raise ValueError('Duplicate JSON key')
            out[key]=value
        return out
    def invalid(value):raise ValueError('Non-finite JSON value')
    return json.loads(raw.decode('utf-8'),object_pairs_hook=pairs,parse_constant=invalid)


def _encoded(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,sort_keys=True,indent=2).encode('utf-8')


def _path(root,*parts):
    result=root.joinpath(*parts).resolve();result.relative_to(root)
    return result


def _read(path):
    if path.stat().st_size>_MAX_BYTES:raise ValueError('Retirement archive exceeds size bound')
    return path.read_bytes()


def _immutable(path,raw):
    try:
        with path.open('xb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    except FileExistsError:
        if _read(path)!=raw:raise ValueError('Immutable retirement archive differs or is incomplete')


def _atomic(path,raw):
    temp=path.with_suffix(path.suffix+'.retirement.tmp')
    with temp.open('wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    temp.replace(path)


def _scene_absence(scene):
    """Only an absent/exited/reused generation is proof; access errors propagate."""
    try:
        with ProcessHandle(scene['pid']) as handle:
            exited=handle.exited()
            if type(exited) is not bool:raise ValueError('Process exit state is unknown')
            if exited:
                # A signalled process object proves this PID's opened generation
                # ended even when Windows can no longer read its executable path.
                return dict(oldGenerationAbsent=True,reason='opened_process_exited',
                    requestedGeneration=scene,observedProcess=None)
            actual=handle.identity()
            canonical=dict(actual,executable=actual['executable'].replace('\\','/').casefold())
            if canonical['creationTicks']==scene['creationTicks'] and canonical!=scene:
                raise ValueError('Original creation time has an inconsistent executable identity')
            if canonical==scene:
                raise ValueError('The original simulator generation is still alive')
            return dict(oldGenerationAbsent=True,reason='pid_reused',
                requestedGeneration=scene,observedProcess=actual)
    except ProcessLookupError:
        return dict(oldGenerationAbsent=True,reason='pid_absent',requestedGeneration=scene,observedProcess=None)


@contextmanager
def _reserve_rpc_port():
    if os.name!='nt' or not hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
        raise ValueError('Scene retirement requires Windows exclusive port ownership')
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as reservation:
        reservation.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        reservation.bind(('127.0.0.1',41451))
        yield dict(host='127.0.0.1',port=41451,exclusiveBindHeld=True)


def _database_idle(root):
    # Read the existing database without creating schema or changing records.
    import sqlite3
    path=_path(root,'runtime.sqlite3')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'control_lease','execution_diagnostics','camera_jobs','missions'}<=tables:
            raise ValueError('Runtime ownership schema is incomplete')
        for sql in ('SELECT 1 FROM control_lease LIMIT 1',
                    'SELECT 1 FROM execution_diagnostics WHERE active<>0 LIMIT 1',
                    'SELECT 1 FROM camera_jobs WHERE active<>0 LIMIT 1'):
            if db.execute(sql).fetchone():raise ValueError('Another SQLite execution slot is occupied')
        for raw, in db.execute('SELECT data FROM missions'):
            mission=_json(raw.encode('utf-8'))
            if mission.get('state') in ('running','paused') or mission.get('usageRecovery',{}).get('state') in ('pending','blocked'):
                raise ValueError('A mission or capture recovery is unresolved')
        if 'geometry_surveys' in tables and db.execute("SELECT 1 FROM geometry_surveys WHERE state='building' LIMIT 1").fetchone():
            raise ValueError('A geometry survey is still pending')


def _source(state,marker,events,run_id):
    if not isinstance(state,dict) or state!=marker or state.get('runId')!=run_id:
        raise ValueError('Trial state and ownership marker do not match')
    if state.get('state')!='quarantined' or state.get('quarantined') is not True or not state.get('reason'):
        raise ValueError('Only an explicitly quarantined unresolved trial can be retired')
    grant=state.get('grant',{})
    binding=_binding(grant.get('binding'))
    if grant.get('scope')!='native_vertical_trial_only' or binding['runId']!=run_id:
        raise ValueError('Trial grant scope or run identity differs')
    if not events or not events.endswith(b'\n'):raise ValueError('Trial event journal is incomplete')
    rows=[_json(line) for line in events.splitlines()]
    if any(not isinstance(row,dict) or row.get('runId')!=run_id for row in rows):
        raise ValueError('Trial journal has a foreign run')
    if rows[-1].get('kind')!='quarantined':raise ValueError('Trial journal has no final quarantine receipt')
    horizontal=[row for row in rows if row.get('kind')=='horizontal_telemetry']
    authorization=state.get('horizontalAuthorization')
    scope=state.get('scope','native_vertical_trial_only')
    if authorization is not None:
        from .vertical_trial import _horizontal_plan
        from .horizontal_admission import SCOPE
        plan=_horizontal_plan(authorization)
        if (scope!=SCOPE or plan['scope']!=scope or
            _binding(dict(binding,sceneGeneration=plan['sceneProcessIdentity']))!=binding or
            plan['origin']!=grant.get('origin') or plan['settingsSha256']!=grant.get('settingsSha256') or
            plan['sourceBaseAdmission']!=grant.get('profileReference')):
            raise ValueError('Horizontal authorization differs from the original grant')
        for row in horizontal:
            stage=row.get('stage',{})
            if (not isinstance(stage,dict) or stage.get('scope')!=scope or
                _binding(stage.get('binding'))!=binding):
                raise ValueError('Horizontal telemetry stage scope or binding differs')
    elif horizontal or scope!='native_vertical_trial_only':
        raise ValueError('Horizontal telemetry requires its validated authorization')
    samples=[row for row in rows if row.get('kind') in ('telemetry','horizontal_telemetry')]
    if not samples or samples[-1].get('sample')!=state.get('lastTelemetry'):
        raise ValueError('Last archived telemetry differs from the ownership record')
    return binding


def _final_state(original,proof):
    state=copy.deepcopy(original)
    state.update(state=TERMINAL,quarantined=False,finishedAt=proof['recordedAt'],updatedAt=proof['recordedAt'],
        sceneRetirement=dict(proofFile='scene_end_archive/proof.json',proofSha256=_sha(_encoded(proof)),
            oldGenerationAbsent=True,priorState='quarantined',priorReason=original['reason']),
        nativeGroundVerified=False,apiReleaseConfirmed=False,missionSuccess='unknown',acceptedAsCompletionEvidence=False,
        groundConfirmationMethod=None,motionReplayAllowed=False)
    return state


def _event(proof):
    return dict(kind='scene_generation_retired',runId=proof['runId'],recordedAt=proof['recordedAt'],
        state=TERMINAL,retirementId=proof['retirementId'],sourceSha256=proof['sourceSha256'],
        originalReason=proof['originalReason'],nativeGroundVerified=False,apiReleaseConfirmed=False,
        missionSuccess='unknown',controlApplied=False,flightControlApplied=False)


def _event_raw(proof):
    return json.dumps(_event(proof),ensure_ascii=False,allow_nan=False,sort_keys=True).encode('utf-8')+b'\n'


def _proof_from_archive(archive,run_id,expected_sha):
    proof=_json(_read(archive/'proof.json'))
    originals={name:_read(archive/name) for name in ('state_before.json','marker_before.json','events_before.jsonl')}
    hashes={name:_sha(raw) for name,raw in originals.items()}
    if (proof.get('runId')!=run_id or proof.get('scope')!='closed_scene_retirement_only' or
        proof.get('sourceSha256')!=hashes or hashes['marker_before.json']!=expected_sha or
        proof.get('retirementId')!='scene-retire-'+expected_sha[:32] or proof.get('nativeGroundVerified') is not False or
        proof.get('apiReleaseConfirmed') is not False):
        raise ValueError('Retirement proof or immutable original archive differs')
    original=_json(originals['state_before.json'])
    binding=_source(original,_json(originals['marker_before.json']),originals['events_before.jsonl'],run_id)
    if proof.get('sceneGeneration')!=binding['sceneGeneration'] or proof.get('originalReason')!=original['reason']:
        raise ValueError('Retirement source generation or reason changed')
    return proof,originals,original,binding


def retire_closed_scene(workspace,run_id,expected_marker_sha256):
    """Explicitly retire one ended world; unknown process/ownership stays blocked.

    Interrupted file writes can resume from complete immutable originals and
    proof. Partial immutable originals or unexpected state are blocked. Repeated
    completed calls only verify the same archive and never append another event.
    """
    if not isinstance(run_id,str) or not re.fullmatch(r'vertical-[a-f0-9]{32}',run_id):raise ValueError('Invalid vertical run ID')
    if not isinstance(expected_marker_sha256,str) or not re.fullmatch(r'[a-f0-9]{64}',expected_marker_sha256):
        raise ValueError('Exact original marker SHA256 is required')
    workspace=Path(workspace).resolve();root=_path(workspace,'research','mainline_20261020','runtime_data')
    marker=_path(root,'vertical_trial_unresolved.json');folder=_path(root,'vertical_trials',run_id)
    state_path=_path(folder,'state.json');events_path=_path(folder,'events.jsonl');archive=_path(folder,'scene_end_archive')
    with DataLock(_path(root,'runtime.lock')),workspace_lock(workspace,allow_unresolved=True):
        for name in ('maintenance.json','execution_unresolved.json','camera_unresolved.json','collision_probe_unresolved.json','motion_capture_unresolved.json'):
            if _path(root,name).exists():raise ValueError('Another unresolved or maintenance marker blocks retirement: '+name)
        _database_idle(root)
        proof_path=_path(archive,'proof.json')
        if proof_path.exists():
            proof,originals,original,binding=_proof_from_archive(archive,run_id,expected_marker_sha256)
        else:
            marker_raw=_read(marker)
            if _sha(marker_raw)!=expected_marker_sha256:raise ValueError('Ownership marker SHA256 changed')
            state_raw=_read(state_path);events_raw=_read(events_path)
            original=_json(state_raw);binding=_source(original,_json(marker_raw),events_raw,run_id)
            originals={'state_before.json':state_raw,'marker_before.json':marker_raw,'events_before.jsonl':events_raw}
            proof=None
        final_raw=None if proof is None else _encoded(_final_state(original,proof))
        expected_events=None if proof is None else originals['events_before.jsonl']+_event_raw(proof)
        if not marker.exists():
            if proof is None or _read(state_path)!=final_raw or _read(events_path)!=expected_events:
                raise ValueError('Missing marker without a complete matching retirement transaction')
            return dict(state=TERMINAL,runId=run_id,alreadyRetired=True,proof=proof,
                proofSha256=_sha(_encoded(proof)),nativeGroundVerified=False,apiReleaseConfirmed=False,controlApplied=False)
        if _read(marker)!=originals['marker_before.json']:raise ValueError('Ownership marker changed during retirement')
        with _reserve_rpc_port() as port:
            absence=_scene_absence(binding['sceneGeneration'])
            if proof is None:
                archive.mkdir(parents=True,exist_ok=True)
                for name,raw in originals.items():_immutable(_path(archive,name),raw)
                proof=dict(schemaVersion='1.0',scope='closed_scene_retirement_only',runId=run_id,
                    retirementId='scene-retire-'+expected_marker_sha256[:32],recordedAt=datetime.now(timezone.utc).isoformat(),
                    sceneGeneration=binding['sceneGeneration'],sceneAbsence=absence,rpcReservation=port,
                    sourceSha256={name:_sha(raw) for name,raw in originals.items()},originalReason=original['reason'],
                    nativeGroundVerified=False,apiReleaseConfirmed=False,missionSuccess='unknown',
                    controlApplied=False,flightControlApplied=False,motionReplayAllowed=False)
                _immutable(proof_path,_encoded(proof))
            final_raw=_encoded(_final_state(original,proof))
            expected_events=originals['events_before.jsonl']+_event_raw(proof)
            current_events=_read(events_path);current_state=_read(state_path)
            if current_events not in (originals['events_before.jsonl'],expected_events) or current_state not in (originals['state_before.json'],final_raw):
                raise ValueError('Trial files changed outside the retirement transaction')
            if current_events!=expected_events:
                with events_path.open('ab') as stream:
                    stream.write(expected_events[len(originals['events_before.jsonl']):]);stream.flush();os.fsync(stream.fileno())
            if current_state!=final_raw:_atomic(state_path,final_raw)
            if _read(marker)!=originals['marker_before.json']:raise ValueError('Ownership changed before marker retirement')
            marker.unlink()
        return dict(state=TERMINAL,runId=run_id,alreadyRetired=False,proof=proof,
            proofSha256=_sha(_encoded(proof)),nativeGroundVerified=False,apiReleaseConfirmed=False,controlApplied=False)


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',required=True);parser.add_argument('--run-id',required=True)
    parser.add_argument('--marker-sha256',required=True)
    args=parser.parse_args()
    print(json.dumps(retire_closed_scene(args.workspace,args.run_id,args.marker_sha256),ensure_ascii=False))


if __name__=='__main__':main()
