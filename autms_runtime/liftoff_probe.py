"""Refresh only the base voxel neighbourhood and evaluate vertical shadow phases.

The frozen deployment inventory is not rehashed. An exact envelope record,
current process generation, input hashes and bracketing poses are bound instead.
This CLI cannot arm, take off, change pose, move a camera, or grant flight.
"""
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

from .data_lock import DataLock
from .camera_geometry import compare_poses
from .environment_evidence import evidence_root as environment_root,file_digest
from .environment_probe import service_health,scene_process,reconcile_interrupted
from .environment_scene_probe import collect_scene_probe,_body
from .maintenance import marker_path,write_marker
from .process_identity import identity
from .regions import load_region,region_digest
from .vehicle_envelope_probe import evidence_root as envelope_root,_json,_require_owner
from .voxel_geometry import decode_binvox

SCOPE='vertical_liftoff_shadow_diagnostic_only'


def evidence_root(workspace):
    return Path(workspace).resolve()/'research/mainline_20261020/assets/liftoff_evidence'


def _read(path,root):
    path=Path(path).resolve();path.relative_to(root)
    if not path.is_file() or path.stat().st_size>8*1024*1024:raise ValueError('Missing or oversized envelope source')
    return path.read_bytes()


def load_envelope(workspace):
    root=envelope_root(workspace).resolve()
    reference=json.loads(_read(root/'latest.json',root))
    identifier=reference.get('id')
    if not isinstance(identifier,str) or not re.fullmatch(r'envelope-[a-f0-9]{32}',identifier):
        raise ValueError('Invalid source envelope identity')
    folder=(root/identifier).resolve();folder.relative_to(root)
    raw=_read(folder/'dossier.json',folder)
    if hashlib.sha256(raw).hexdigest()!=reference.get('artifactSha256'):raise ValueError('Source envelope hash mismatch')
    dossier=json.loads(raw)
    if (dossier.get('id')!=identifier or dossier.get('scope')!='vehicle_component_envelope_diagnostic_only' or
        dossier.get('executionEligible') is not False or dossier.get('controlApplied') is not False):
        raise ValueError('Source envelope identity or permission scope mismatch')
    if (reference.get('scope')!=dossier['scope'] or reference.get('executionEligible') is not False or
        reference.get('recordedAt')!=dossier.get('recordedAt')):
        raise ValueError('Source envelope index scope or metadata mismatch')
    artifacts=dossier.get('artifacts',[])
    if not isinstance(artifacts,list) or not 1<=len(artifacts)<=12:raise ValueError('Unbounded envelope sources')
    sources={}
    for item in artifacts:
        name=item['file']
        if name in sources or not re.fullmatch(r'[a-z_]+\.json',name):raise ValueError('Unsafe/duplicate source artifact')
        content=_read(folder/name,folder)
        if hashlib.sha256(content).hexdigest()!=item['sha256'] or len(content)!=item['bytes']:
            raise ValueError('Source envelope artifact changed')
        sources[name]=json.loads(content)
    if not all(name in sources for name in ('candidate_profile.json','assets.json','envelope.json','components.json')):
        raise ValueError('Incomplete source envelope artifacts')
    return reference,dossier,sources


def _check_asset_inputs(workspace,assets):
    items=assets.get('sourceFiles')
    if not isinstance(items,list) or not 1<=len(items)<=8:raise ValueError('Unbounded envelope asset inputs')
    for item in items:
        path=(workspace/item['relativePath']).resolve();path.relative_to(workspace)
        if path.stat().st_size>8*1024*1024 or file_digest(path)!=item['sha256']:
            raise ValueError('Envelope asset inputs changed')


def collect(workspace,client=None,vector_factory=None):
    from .liftoff_policy import analyze_liftoff,compute_grid_digest
    from .contact_geometry import analyze_contact
    workspace=Path(workspace).resolve();root=evidence_root(workspace)
    root.mkdir(parents=True,exist_ok=True)
    with DataLock(environment_root(workspace)/'probe.lock'):
        marker=marker_path(workspace)
        if marker.exists():raise ValueError('Maintenance is already owned')
        job=uuid.uuid4().hex;identifier='liftoff-'+job;folder=root/identifier
        owner=identity(os.getpid());rpc_started=False;published=False
        write_marker(workspace,dict(jobId=job,kind='readonly_environment_probe',phase='liftoff_shadow',
            workspace=str(workspace),ownerIdentity=owner))
        try:
            before=service_health(workspace);_require_owner(marker,job,owner)
            if before['runtime'].get('maintenance') is not True:raise ValueError('Maintenance barrier is not visible')
            for name in ('execution_unresolved.json','camera_unresolved.json'):
                if (marker.parent/name).exists():raise ValueError('Unresolved control marker exists')
            reference,source,sources=load_envelope(workspace)
            scene=scene_process(workspace)
            if scene!=source['sceneProcessIdentity']:raise ValueError('Envelope belongs to another scene process; refresh it first')
            _check_asset_inputs(workspace,sources['assets.json'])
            region=load_region(workspace,'city_spawn_low_candidate_v1')
            candidate=sources['candidate_profile.json']
            if (candidate.get('sourceEnvelopeId')!=reference['id'] or candidate.get('executionEligible') is not False or
                type(candidate.get('bodyRadiusMeters')) not in (int,float) or not .5<=candidate['bodyRadiusMeters']<=2):
                raise ValueError('Invalid bounded source envelope candidate')
            envelope=dict(region['envelope'],bodyRadiusMeters=candidate['bodyRadiusMeters'],reviewState='provisional')
            derived=copy.deepcopy(region);derived['envelope']=envelope
            folder.mkdir(exist_ok=False)
            if client is None:
                import airsim
                client=airsim.MultirotorClient(ip='127.0.0.1',port=41451,timeout_value=25)
                vector_factory=airsim.Vector3r
            rpc_started=True
            probe=collect_scene_probe(client,folder/'scene',derived,vector_factory,profile='ground_contact_v1')
            if probe['settingsSha256']!=source['settingsSha256']:raise ValueError('Effective settings changed since envelope binding')
            if probe['registration'].get('state')!='verified':raise ValueError('Current voxel frame could not be registered')
            raw_grid=(folder/'scene/collision.binvox').read_bytes()
            grid=decode_binvox(raw_grid,probe['request']);grid_sha=hashlib.sha256(raw_grid).hexdigest()
            body=probe['bodyAfter']['pose'];target=dict(body,z=body['z']-3.)
            contact=analyze_contact(grid,body,envelope,target)
            evaluated=_body(client)
            if not compare_poses(probe['bodyAfter'],evaluated,.01,.2)['matches']:
                raise ValueError('Body moved before the phase evaluation')
            request=dict(riseMeters=3.,facts=dict(sceneGeneration=scene,gridSceneGeneration=scene,
                envelopeSceneGeneration=source['sceneProcessIdentity'],gridDigest=compute_grid_digest(grid),
                configurationSha256=probe['settingsSha256'],
                gridSensorTimestampNs=probe['bodyBefore']['sensorTimestampNs'],
                evaluatedSensorTimestampNs=evaluated['sensorTimestampNs'],maxObservationAgeSeconds=5.,
                checks=dict(singleControlOwnerVerified=False,homeRegistered=False,envelopeReviewed=False,
                    localizationBoundsReviewed=False,corridorReviewed=False,dynamicsStopPolicyReviewed=False,
                    telemetryGrounded=evaluated['landed'],telemetryStationary=evaluated['speed']<=.05,
                    apiReleased=evaluated['apiControl'] is False,currentVehicleBinding=False),
                contactSupport=None))
            # Fresh observations never substitute for reviewed ground ownership,
            # localisation calibration, a flight grant or a control lease.
            analysis=analyze_liftoff(grid,body,envelope,request)
            _check_asset_inputs(workspace,sources['assets.json'])
            after=service_health(workspace);_require_owner(marker,job,owner)
            if (scene_process(workspace)!=scene or not after['runtime'].get('maintenance') or
                any(before[n]['instanceId']!=after[n]['instanceId'] for n in before)):
                raise ValueError('Scene or service generation changed during the local refresh')
            artifacts=[_json(folder/'analysis.json',analysis),_json(folder/'contact_comparison.json',contact),
                _json(folder/'candidate_envelope.json',dict(sourceEnvelope=reference,envelope=envelope,
                    registeredRegionDigest=region_digest(region),registeredRegionModified=False)),
                _json(folder/'policy_request.json',request)]
            for name in probe['files']:
                path=folder/'scene'/name
                artifacts.append(dict(file='scene/'+name,bytes=path.stat().st_size,sha256=file_digest(path)))
            dossier=dict(schemaVersion='1.0',id=identifier,recordedAt=datetime.now(timezone.utc).isoformat(),
                scope=SCOPE,sourceEnvelope=reference,sourceEnvelopeRecordedAt=source['recordedAt'],
                sceneProcessIdentity=scene,serviceInstances={n:before[n]['instanceId'] for n in before},
                probe=probe,gridSha256=grid_sha,regionDigest=region_digest(region),envelope=envelope,
                policyInputsBound=True,policyFactsReviewed=False,analysis=analysis,
                sampledSupportCandidate=contact['supportCandidate'],artifacts=artifacts,
                executionEligible=False,acceptedAsCompletionEvidence=False,controlApplied=False,
                usage=dict(voxelBuildRequests=1,sourceGridCells=len(grid['cellValues']),
                    occupiedCellsRetained=sum(grid['cellValues']),imageRequests=0,modelRequests=0,flightRequests=0),
                fullDeploymentRehashed=False,sourceInventoryScope='existing envelope asset inputs rechecked; no full deployment inventory refresh')
            digest=_json(folder/'dossier.json',dossier)
            record=dict(id=identifier,recordedAt=dossier['recordedAt'],artifactSha256=digest['sha256'],
                scope=SCOPE,executionEligible=False)
            temp=root/(identifier+'.tmp');_json(temp,record);temp.replace(root/'latest.json')
            published=True
            return record
        except Exception as error:
            if folder.exists():_json(folder/'failure.json',dict(errorType=type(error).__name__,reason=str(error),
                controlApplied=False,evidencePublished=False))
            raise
        finally:
            if (published or not rpc_started) and marker.exists():
                data=json.loads(marker.read_text(encoding='utf-8'))
                if data.get('jobId')==job and data.get('ownerIdentity')==owner and data.get('kind')=='readonly_environment_probe':
                    marker.unlink()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--workspace',default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument('--reconcile-interrupted',action='store_true')
    args=parser.parse_args();workspace=Path(args.workspace).resolve()
    result=reconcile_interrupted(workspace) if args.reconcile_interrupted else collect(workspace)
    print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
