"""Base-only collision refinement and offline contact diagnostics; no flight RPC."""
import argparse
import copy
import json
import math
import os
from pathlib import Path
import shutil
import uuid

from .data_lock import DataLock
from .environment_evidence import latest as latest_environment,evidence_root as environment_root
from .environment_probe import service_health,scene_process,reconcile_interrupted
from .maintenance import marker_path,write_marker
from .process_identity import identity
from .camera_geometry import compare_poses
from .contact_evidence import evidence_root,parent_dossier,build_dossier,publish
from .environment_evidence import file_digest

def bind_asset_inventory(workspace,assets,parent):
    package=Path(workspace)/'A_No_CNN 150K/CityEnviron/WindowsNoEditor'
    entries={v['relativePath'].replace('\\','/').casefold():v for v in parent['deployment']['files']}
    for source in assets['sourceFiles']:
        path=(Path(workspace)/source['relativePath']).resolve()
        key=path.relative_to(package.resolve()).as_posix().casefold()
        reference=entries.get(key)
        if not reference or reference['sha256']!=source['sha256'] or file_digest(path)!=source['sha256']:
            raise ValueError('Vehicle asset differs from the frozen parent deployment inventory')
    return dict(state='parent_inventory_match',sourceFiles=len(assets['sourceFiles']),
        runtimeComponentTransformsCertified=False,rotorSweepCertified=False)

def _scale(client,actor):
    value=client.simGetObjectScale(actor)
    result={k:float(getattr(value,k+'_val')) for k in ('x','y','z')}
    if not all(math.isfinite(v) and 0<v<=100 for v in result.values()): raise ValueError('Invalid actor scale')
    return result

def _last_contact(client,probe):
    """Record a past collision event, never infer contact from the current pose."""
    try:
        collision=client.simGetCollisionInfo()
        stamp=int(collision.time_stamp)
        before=int(probe['bodyBefore']['sensorTimestampNs']);after=int(probe['bodyAfter']['sensorTimestampNs'])
        result=dict(state='historical_event' if stamp>0 else 'unavailable',sensorTimestampNs=str(stamp),
            objectName=str(collision.object_name),hasCollidedFlag=bool(collision.has_collided),
            ageIntervalSeconds=[(before-stamp)/1e9,(after-stamp)/1e9] if 0<stamp<=before else None,
            frame='vehicle_local_ned',currentContactVerified=False)
        for source,key in (('normal','normal'),('impact_point','impactPoint'),('position','bodyPositionAtEvent')):
            vector=getattr(collision,source)
            values={axis:float(getattr(vector,axis+'_val')) for axis in ('x','y','z')}
            if not all(math.isfinite(v) for v in values.values()): raise ValueError('Nonfinite collision event')
            result[key]=values
        return result
    except Exception as error:
        return dict(state='unavailable',errorType=type(error).__name__,currentContactVerified=False)

def collect(workspace,offline=False,client=None,vector_factory=None):
    workspace=Path(workspace).resolve();root=evidence_root(workspace);root.mkdir(parents=True,exist_ok=True)
    # Share the environment probe lock, so reconciliation cannot race collection.
    with DataLock(environment_root(workspace)/'probe.lock'):
        source=latest_environment(workspace)['evidence']
        if source is None: raise ValueError('Record environment evidence before contact diagnostics')
        reference=dict(id=source['id'],artifactSha256=source['artifactSha256'])
        source_folder,parent=parent_dossier(workspace,reference)
        job=uuid.uuid4().hex;identifier='contact-'+job;folder=root/identifier
        marker=marker_path(workspace);owns_marker=False;rpc_started=False;published=False
        if not offline:
            if marker.exists(): raise ValueError('Maintenance is already owned')
            write_marker(workspace,dict(jobId=job,kind='readonly_environment_probe',phase='contact_refinement',
                workspace=str(workspace),ownerIdentity=identity(os.getpid())))
            owns_marker=True
        try:
            actor_scale=None
            if offline:
                folder.mkdir(exist_ok=False)
                probe=copy.deepcopy(parent['sceneProbe'])
                expected={'settings.json','registration.json','voxel_request.json','collision.binvox','body_samples.json'}
                if set(probe['files'])!=expected: raise ValueError('Unexpected frozen source file list')
                for name in probe['files']:
                    source_file=(source_folder/name).resolve();source_file.relative_to(source_folder)
                    shutil.copyfile(source_file,folder/name)
                mode='offline_parent'
            else:
                before=service_health(workspace)
                if before['runtime'].get('maintenance') is not True: raise ValueError('Runtime maintenance barrier is not active')
                if source.get('currentProcessAssociation')!='same_process_generation' or scene_process(workspace)!=parent['sceneProcessIdentity']:
                    raise ValueError('Parent environment belongs to another scene process; refresh it first')
                for name in ('execution_unresolved.json','camera_unresolved.json'):
                    if (marker.parent/name).exists(): raise ValueError('Unresolved control marker exists')
                if client is None:
                    import airsim
                    client=airsim.MultirotorClient(ip='127.0.0.1',port=41451,timeout_value=25);vector_factory=airsim.Vector3r
                from .environment_scene_probe import collect_scene_probe
                actor=parent['sceneProbe']['registration'].get('actorName')
                if not actor: raise ValueError('Parent actor correspondence is unknown')
                rpc_started=True
                scale_before=_scale(client,actor)
                probe=collect_scene_probe(client,folder,parent['regionSnapshot'],vector_factory,profile='ground_contact_v1')
                actor_scale=_scale(client,actor)
                if actor_scale!=scale_before: raise ValueError('Actor scale changed during contact probe')
                if (probe['settingsSha256']!=parent['sceneProbe']['settingsSha256'] or
                    not compare_poses(probe['bodyBefore'],parent['sceneProbe']['bodyAfter'],.01,.2)['matches']):
                    raise ValueError('Parent settings/body reference changed; refresh environment evidence')
                after=service_health(workspace)
                if (scene_process(workspace)!=parent['sceneProcessIdentity'] or any(
                    before[n]['instanceId']!=after[n]['instanceId'] for n in ('runtime','executor'))):
                    raise ValueError('Scene or services changed during contact probe')
                mode='refined_current'
                last_contact=_last_contact(client,probe)
                (folder/'last_contact.json').write_text(json.dumps(last_contact,ensure_ascii=False,indent=2),encoding='utf-8')
                probe['files'].append('last_contact.json')
            from .vehicle_asset_geometry import inspect_vehicle_assets
            assets=inspect_vehicle_assets(workspace)
            binding=bind_asset_inventory(workspace,assets,parent)
            dossier=build_dossier(identifier,reference,parent,probe,(folder/'collision.binvox').read_bytes(),mode,assets,actor_scale)
            dossier['vehicleAssetBinding']=binding
            baseline=dossier['analysis']['handoverSuggestion']['minimumTestedRiseMeters']
            if baseline is not None:
                dossier['summary']['vehicleEnvelope']['reason']+=f' 原 {parent["regionSnapshot"]["envelope"]["bodyRadiusMeters"]}m 假设下的后段对照起点为上移 {baseline}m，不作为当前接管许可。'
            # Also preserve the coarse comparison under exactly its original assumptions.
            from .contact_geometry import analyze_contact
            from .voxel_geometry import decode_binvox
            coarse=decode_binvox((source_folder/'collision.binvox').read_bytes(),parent['sceneProbe']['request'])
            dossier['coarseComparison']=analyze_contact(coarse,parent['sceneProbe']['bodyAfter']['pose'],
                parent['regionSnapshot']['envelope'],parent['regionSnapshot']['observationCandidates'][0]['position'])
            elements=assets['assetLocal']['body']['collision']['convexElements']
            asset_identity_transform=dict(rotationXYZW=[0.,0.,0.,1.],translationCm=[0.,0.,0.],scale=[1.,1.,1.])
            if elements and all(v['transform']==asset_identity_transform for v in elements):
                radius=max(math.sqrt(sum(c*c for c in point))/100 for v in elements for point in v['vertexData']['value'])
                reference_radius=math.ceil(max(radius,parent['regionSnapshot']['envelope']['bodyRadiusMeters'])*20)/20
                reference_envelope=dict(parent['regionSnapshot']['envelope'],bodyRadiusMeters=reference_radius,reviewState='provisional')
                fine=decode_binvox((folder/'collision.binvox').read_bytes(),probe['request'])
                scenario=analyze_contact(fine,probe['bodyAfter']['pose'],reference_envelope,
                    parent['regionSnapshot']['observationCandidates'][0]['position'])
                dossier['assetReferenceScenario']=dict(scope='unit_component_transform_hypothesis_only',
                    assetLocalConvexRadius3DMeters=radius,bodyRadiusMeters=reference_radius,analysis=scenario,
                    actorScaleObserved=actor_scale,componentTransformsVerified=False,executionEligible=False)
                handover=scenario['handoverSuggestion']['minimumTestedRiseMeters']
                dossier['summary']['vehicleEnvelope']['reason']+=f' 以局部凸包向上取整为 {reference_radius}m 球半径的未审核对照，后段起点为 {handover}m；组件与旋翼条件仍需核对。'
            result=publish(workspace,dossier,probe['files']);published=True
            return result
        except Exception as error:
            if folder.exists():
                (folder/'failure.json').write_text(json.dumps(dict(errorType=type(error).__name__,reason=str(error),
                    evidencePublished=False,controlApplied=False),ensure_ascii=False,indent=2),encoding='utf-8')
            raise
        finally:
            if owns_marker and (published or not rpc_started) and marker.exists() and json.loads(marker.read_text(encoding='utf-8')).get('jobId')==job:
                marker.unlink()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--workspace',default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument('--offline',action='store_true')
    parser.add_argument('--reconcile-interrupted',action='store_true')
    args=parser.parse_args();workspace=Path(args.workspace).resolve()
    result=reconcile_interrupted(workspace) if args.reconcile_interrupted else collect(workspace,args.offline)
    print(json.dumps(result,ensure_ascii=False),flush=True)

if __name__=='__main__': main()
