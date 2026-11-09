"""Fixed read-only component queries and immutable envelope records (Python 3.8+).

Console RPC success is never taken as property evidence. Every query needs fresh
matching log output. No user-provided console commands, flight or camera writes.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import time
import uuid

from .camera_geometry import compare_poses
from .data_lock import DataLock
from .environment_evidence import evidence_root as environment_root, file_digest
from .environment_probe import service_health, scene_process, reconcile_interrupted
from .environment_scene_probe import _body, _pair, _paired_registration, _settings
from .maintenance import marker_path, write_marker
from .process_identity import identity

SCOPE='vehicle_component_envelope_diagnostic_only'
LOG_PATH='A_No_CNN 150K/CityEnviron/WindowsNoEditor/CityEnviron/Saved/Logs/CityEnviron.log'
_MAX_LOG=2*1024*1024


def evidence_root(workspace):
    return Path(workspace).resolve()/'research/mainline_20261020/assets/vehicle_envelopes'


def _log_identity(path):
    value=path.stat()
    if path.is_symlink() or not path.is_file():raise ValueError('Unsafe scene log')
    return (value.st_dev,value.st_ino)


def read_query(client,log,command,timeout=5.):
    """Wait for this property, then a quiet log; never assume immediate flushing."""
    if not re.fullmatch(r'getall [A-Za-z]+ [A-Za-z0-9]+ (?:NAME=SimpleFlight|OUTER=/[A-Za-z0-9_./:]+)',command):
        raise ValueError('Not a fixed read-only property query')
    from .vehicle_components import component_queries
    discovery='getall Actor RootComponent NAME=SimpleFlight'
    if command!=discovery:
        suffix=command.split()[-1]
        if not suffix.startswith('OUTER='):
            # The only other NAME query is the fixed actor collision flag.
            if command!='getall Actor bActorEnableCollision NAME=SimpleFlight':
                raise ValueError('Property query is not allowlisted')
        elif command not in component_queries(suffix[6:]):
            raise ValueError('Property query is not allowlisted')
    field=command.split()[2]
    return _read_command(client,log,command,re.compile(r'\.'+re.escape(field)+r' = '),timeout)


def _read_command(client,log,command,pattern,timeout):
    log=Path(log);generation=_log_identity(log);offset=log.stat().st_size
    start=time.monotonic();last_change=start;last_size=offset;raw=b'';found=False
    reply=client.simRunConsoleCommand(command)
    if reply is not True:raise ValueError('Console transport unavailable')
    while time.monotonic()-start<timeout:
        if _log_identity(log)!=generation:raise ValueError('Scene log rotated during component query')
        size=log.stat().st_size
        if size<offset or size-offset>_MAX_LOG:raise ValueError('Truncated or oversized component query log')
        if size!=last_size:
            last_change=time.monotonic();last_size=size
            with log.open('rb') as stream:
                stream.seek(offset);raw=stream.read(_MAX_LOG+1)
            found=bool(pattern.search(raw.decode('utf-8',errors='strict')))
        if found and time.monotonic()-last_change>=.25:
            return dict(command=command,rpcReply=True,logOffset=offset,logEnd=offset+len(raw),
                logIdentity=list(generation),log=raw.decode('utf-8'),
                elapsedMilliseconds=round((time.monotonic()-start)*1000))
        time.sleep(.05)
    raise ValueError('No complete fresh property output for '+command.split()[2])


def read_child_inventory(client,log,references):
    """Bounded enumeration of the five observed camera actors, not all the city."""
    if not isinstance(references,dict) or len(references)!=5:raise ValueError('Expected five observed child camera references')
    from .vehicle_components import parse_camera_glyph
    results=[]
    for name,reference in sorted(references.items()):
        path=reference.get('objectPath','') if isinstance(reference,dict) else ''
        if not re.fullmatch(r'/Game/[A-Za-z0-9_/]+\.[A-Za-z0-9_]+:PersistentLevel\.BP_PIPCamera_C_[0-9]+',path):
            raise ValueError('Unsupported exact child camera path')
        for cls in ('PrimitiveComponent','ChildActorComponent'):
            command='obj list class='+cls+' INSIDE='+path
            query=_read_command(client,log,command,re.compile(r'\]\s*\d+ Objects \(Total:'),5.)
            counts=re.findall(r'\]\s*(\d+) Objects \(Total:',query['log'])
            if len(counts)!=1:raise ValueError('Ambiguous child component enumeration')
            if query['log'].count('Obj List: class='+cls+' INSIDE='+path)!=1:
                raise ValueError('Child component enumeration has no exact query identity')
            entry=dict(camera=name,className=cls,count=int(counts[0]),query=query)
            glyph_row=re.search(r'StaticMeshComponent\s+'+re.escape(path+'.LookAtGlyph')+r'\s+\d',query['log'])
            if cls=='PrimitiveComponent' and entry['count']==1 and glyph_row:
                glyph_queries=[]
                for field in ('StaticMesh','BodyInstance','bHiddenInGame','bVisible'):
                    glyph_queries.append(_read_command(client,log,'getall StaticMeshComponent '+field+' OUTER='+path,
                        re.compile(r'\.'+field+r' = '),5.))
                entry['glyphQueries']=glyph_queries
                entry['glyphReview']=parse_camera_glyph(path,''.join(v['log'] for v in glyph_queries))
            results.append(entry)
    all_zero=all(v['count']==0 for v in results)
    all_accounted=all(v['count']==0 or v.get('glyphReview',{}).get('excludedFromActiveSimulationEnvelope') is True for v in results)
    return dict(state='no_extra_primitives_or_child_components' if all_zero else
        'disabled_debug_glyphs_only' if all_accounted else 'additional_components_unresolved',
        entries=results,scope='reflected_child_actor_outer_chains_only',
        consoleRequests=len(results)+sum(len(v.get('glyphQueries',[])) for v in results),
        arbitraryAttachedActorsVerified=False,executionEligible=False)


def _json(path,value):
    raw=json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False).encode('utf-8')
    if len(raw)>8*1024*1024:raise ValueError('Envelope artifact exceeds bound')
    with path.open('xb') as stream:stream.write(raw)
    return dict(file=path.name,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())


def _require_owner(marker,job,owner):
    data=json.loads(marker.read_text(encoding='utf-8')) if marker.exists() else {}
    if (data.get('jobId')!=job or data.get('kind')!='readonly_environment_probe' or
        data.get('ownerIdentity')!=owner):
        raise ValueError('Component probe maintenance ownership changed')


def collect(workspace,client=None):
    from .vehicle_asset_geometry import inspect_vehicle_assets
    from .vehicle_components import discover_actor,component_queries,parse_component_snapshot,envelope_bindings
    from .vehicle_envelope import build_vehicle_envelope
    workspace=Path(workspace).resolve();root=evidence_root(workspace)
    root.mkdir(parents=True,exist_ok=True)
    with DataLock(environment_root(workspace)/'probe.lock'):
        marker=marker_path(workspace)
        if marker.exists():raise ValueError('Maintenance is already owned')
        job=uuid.uuid4().hex;identifier='envelope-'+job;folder=root/identifier
        rpc_started=False;published=False
        owner=identity(os.getpid())
        write_marker(workspace,dict(jobId=job,kind='readonly_environment_probe',phase='vehicle_components',
            workspace=str(workspace),ownerIdentity=owner))
        try:
            before=service_health(workspace)
            _require_owner(marker,job,owner)
            if before['runtime'].get('maintenance') is not True:raise ValueError('Maintenance barrier is not visible')
            for name in ('execution_unresolved.json','camera_unresolved.json'):
                if (marker.parent/name).exists():raise ValueError('Unresolved control marker exists')
            scene=scene_process(workspace)
            log=(workspace/LOG_PATH).resolve();log.relative_to(workspace)
            if client is None:
                import airsim
                client=airsim.MultirotorClient(ip='127.0.0.1',port=41451,timeout_value=12)
            folder.mkdir(exist_ok=False)
            rpc_started=True
            body_before=_body(client);pair_before=_pair(client);settings_before,settings_sha=_settings(client)
            discovery=read_query(client,log,'getall Actor RootComponent NAME=SimpleFlight')
            actor_path=discover_actor(discovery['log'])
            if pair_before.get('actorName')!='SimpleFlight':raise ValueError('Named RPC vehicle does not match the component actor')
            queries=[read_query(client,log,command) for command in component_queries(actor_path)]
            query_artifact=_json(folder/'queries.json',dict(discovery=discovery,queries=queries))
            snapshot=parse_component_snapshot(actor_path,''.join(v['log'] for v in queries))
            child_inventory=read_child_inventory(client,log,snapshot['childActorReferences'])
            assets=inspect_vehicle_assets(workspace)
            # Recheck the six small inputs without recomputing the whole deployment inventory.
            if any(file_digest(workspace/v['relativePath'])!=v['sha256'] for v in assets['sourceFiles']):
                raise ValueError('Vehicle assets changed during collection')
            bindings=envelope_bindings(snapshot)
            envelope=build_vehicle_envelope(assets,bindings)
            body_after=_body(client);pair_after=_pair(client);settings_after,after_sha=_settings(client)
            registration=_paired_registration(pair_before,pair_after,body_before,body_after)
            if registration['state']!='verified' or settings_sha!=after_sha or settings_before!=settings_after:
                raise ValueError('Scene/body/settings association changed during collection')
            if not compare_poses(body_before,body_after,.01,.2)['matches']:raise ValueError('Body moved during component collection')
            after=service_health(workspace)
            _require_owner(marker,job,owner)
            if (scene_process(workspace)!=scene or not after['runtime'].get('maintenance') or
                any(before[n]['instanceId']!=after[n]['instanceId'] for n in ('runtime','executor'))):
                raise ValueError('Scene or service generation changed during component collection')
            artifacts=[query_artifact,_json(folder/'child_inventory.json',child_inventory),
                _json(folder/'components.json',snapshot),_json(folder/'assets.json',assets),
                _json(folder/'envelope.json',envelope),_json(folder/'settings.json',json.loads(settings_before))]
            radius=envelope['physicalBoundsReference']['fullAttitudeSphereRadiusMeters']
            candidate_radius=math.ceil((radius+.0001)*20)/20
            candidate=dict(id='city_simpleflight_envelope_candidate_v2',reviewState='pending',
                bodyRadiusMeters=candidate_radius,sourceEnvelopeId=identifier,
                sourceScope='body_and_four_rotors_asset_bounds_with_runtime_property_bindings',
                localisationMarginIncluded=False,safetyMarginIncluded=False,
                childCameraPrimitiveInventoryState=child_inventory['state'],physxShapesVerified=False,
                numericRoundingAllowanceMeters=.0001,
                executionEligible=False,acceptedAsCompletionEvidence=False)
            artifacts.append(_json(folder/'candidate_profile.json',candidate))
            dossier=dict(schemaVersion='1.0',id=identifier,recordedAt=datetime.now(timezone.utc).isoformat(),
                scope=SCOPE,sceneProcessIdentity=scene,serviceInstances={n:before[n]['instanceId'] for n in before},
                actorPath=actor_path,settingsSha256=settings_sha,registration=registration,
                bodyBefore=body_before,bodyAfter=body_after,pairBefore=pair_before,pairAfter=pair_after,
                runtimePropertiesObserved=True,physxShapesVerified=False,executionEligible=False,
                loadedAssetBytesVerified=False,
                acceptedAsCompletionEvidence=False,controlApplied=False,artifacts=artifacts,
                summary=dict(bindingState=snapshot['state'],physicalBounds=envelope['physicalBoundsReference'],
                    collisionHullBounds=envelope['collisionHullReference'],candidateProfile=candidate,
                    legacyRadiusComparison=envelope['legacyRadiusComparison']),
                limitations=['Sequential read-only queries are not a frozen physics snapshot.',
                    'Disk asset hashes and reflected mesh paths do not certify loaded native asset/PhysX bytes.',
                    'ChildActor camera internals and native PhysX per-shape/weld state are not enumerated.',
                    'No flight corridor, terrain contact permission, or task completion is granted.'],
                usage=dict(consoleRequests=1+len(queries)+child_inventory.get('consoleRequests',len(child_inventory['entries'])),
                    imageRequests=0,modelRequests=0,flightRequests=0))
            dossier_ref=_json(folder/'dossier.json',dossier)
            record=dict(id=identifier,recordedAt=dossier['recordedAt'],artifactSha256=dossier_ref['sha256'],
                scope=SCOPE,summary=dossier['summary'],executionEligible=False)
            temporary=root/(identifier+'.tmp')
            _json(temporary,record);temporary.replace(root/'latest.json')
            published=True
            return record
        except Exception as error:
            if folder.exists():
                _json(folder/'failure.json',dict(errorType=type(error).__name__,reason=str(error),
                    evidencePublished=False,controlApplied=False))
            raise
        finally:
            if (published or not rpc_started) and marker.exists():
                data=json.loads(marker.read_text(encoding='utf-8'))
                if (data.get('jobId')==job and data.get('kind')=='readonly_environment_probe' and
                    data.get('ownerIdentity')==owner):
                    marker.unlink()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--workspace',default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument('--reconcile-interrupted',action='store_true')
    args=parser.parse_args();workspace=Path(args.workspace).resolve()
    result=reconcile_interrupted(workspace) if args.reconcile_interrupted else collect(workspace)
    print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
