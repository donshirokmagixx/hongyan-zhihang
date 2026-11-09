"""Immutable phase diagnostics; never promotes a region or starts a movement."""
import copy
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re

from .environment_evidence import evidence_root as environment_root,file_digest,SCOPE as ENVIRONMENT_SCOPE
from .process_identity import generation_alive
from .voxel_geometry import decode_binvox
from .contact_geometry import analyze_contact

SCOPE='ground_contact_diagnostic_only'

def evidence_root(workspace):
    return Path(workspace).resolve()/'research/mainline_20261020/assets/contact_evidence'

def parent_dossier(workspace,reference):
    identifier=reference.get('id')
    if not isinstance(identifier,str) or not re.fullmatch(r'environment-[a-f0-9]{32}',identifier):
        raise ValueError('Invalid parent environment identity')
    root=environment_root(workspace).resolve()
    folder=(root/identifier).resolve();folder.relative_to(root)
    path=(folder/'dossier.json').resolve();path.relative_to(folder)
    if path.stat().st_size>32*1024*1024: raise ValueError('Parent dossier too large')
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=reference.get('artifactSha256'): raise ValueError('Parent environment hash mismatch')
    data=json.loads(raw)
    if data.get('id')!=identifier or data.get('executionEligible') is not False or data.get('scope')!=ENVIRONMENT_SCOPE:
        raise ValueError('Parent environment identity/scope mismatch')
    for item in data['artifacts']:
        file=(folder/item['file']).resolve();file.relative_to(folder)
        if file.stat().st_size>32*1024*1024 or file_digest(file)!=item['sha256']:
            raise ValueError('Parent source artifact changed')
    return folder,data

def build_dossier(identifier,source_reference,parent,probe,raw_grid,mode,vehicle_assets,actor_scale=None):
    grid=decode_binvox(raw_grid,probe['request'])
    region=parent['regionSnapshot']
    target=region['observationCandidates'][0]['position']
    analysis=analyze_contact(grid,probe['bodyAfter']['pose'],region['envelope'],target)
    surface=copy.deepcopy(analysis['supportCandidate'])
    interval=surface['terrainSurfaceIntervalNed']
    surface['terrainSurfaceIntervalNed']=[interval['min'],interval['max']] if interval else None
    handover=copy.deepcopy(analysis['handoverSuggestion'])
    handover['reason']='仅为取样中的空中后段候选；接地与离地阶段仍需独立验证'
    asset_radius=vehicle_assets.get('assetLocalRadiusXYMeters')
    scale_factor=max(actor_scale.values()) if actor_scale else 1.
    radius_insufficient=type(asset_radius) in (int,float) and asset_radius*scale_factor>region['envelope']['bodyRadiusMeters']
    if radius_insufficient:
        handover.update(state='unknown',minimumTestedRiseMeters=None,pose=None,result=None,contactPhaseGap=None,
            reason='当前临时半径小于资产局部凸包参考；原假设下的高度只保留为诊断对照')
    summary=dict(sourceEnvironmentId=source_reference['id'],probeMode=mode,
        resolutionMeters=probe['request']['resolutionMeters'],supportCandidate=surface,
        handoverSuggestion=handover,contactStatus=analysis['contact']['result']['status'],
        airborneCandidates=analysis['airborneCandidates'],unresolved=analysis['unresolved'],
        envelopeReviewState=region['envelope']['reviewState'],
        vehicleEnvelope=dict(originalRadiusMeters=region['envelope']['bodyRadiusMeters'],
            assetLocalRadiusXYMeters=vehicle_assets.get('assetLocalRadiusXYMeters'),actorScale=actor_scale,
            reviewState='provisional',reason='部署资产局部凸包与Actor缩放资料单列；组件变换和旋翼扫掠未核对前不自动修改旧包络'))
    return dict(schemaVersion='1.0',id=identifier,recordedAt=datetime.now(timezone.utc).isoformat(),
        scope=SCOPE,executionEligible=False,acceptedAsCompletionEvidence=False,controlApplied=False,
        sourceEnvironment=copy.deepcopy(source_reference),sceneProcessIdentity=parent.get('sceneProcessIdentity'),
        probeMode=mode,probe=probe,regionDigest=parent['regionDigest'],analysis=analysis,
        vehicleAssets=vehicle_assets,observedActorScale=actor_scale,summary=summary,
        assetInventoryRehashed=False,sourceInventoryScope='frozen parent inventory reused; no new loaded-asset certification')

def publish(workspace,dossier,files):
    root=evidence_root(workspace).resolve();identifier=dossier['id']
    if not re.fullmatch(r'contact-[a-f0-9]{32}',identifier): raise ValueError('Invalid contact record identity')
    folder=(root/identifier).resolve();folder.relative_to(root)
    path=folder/'dossier.json'
    if path.exists(): raise ValueError('Contact record is immutable')
    dossier['artifacts']=[dict(file=name,sha256=file_digest(folder/name)) for name in files]
    raw=json.dumps(dossier,ensure_ascii=False,indent=2,allow_nan=False).encode('utf-8')
    if len(raw)>8*1024*1024: raise ValueError('Contact dossier exceeds bound')
    path.write_bytes(raw)
    record=dict(id=identifier,recordedAt=dossier['recordedAt'],artifactSha256=hashlib.sha256(raw).hexdigest(),
        scope=SCOPE,executionEligible=False,summary=dossier['summary'])
    temp=root/(identifier+'.tmp');temp.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    temp.replace(root/'latest.json')
    return record

def latest(workspace):
    root=evidence_root(workspace).resolve();index=root/'latest.json'
    if not index.exists(): return dict(evidence=None)
    index.resolve().relative_to(root)
    if index.stat().st_size>512*1024: raise ValueError('Contact index exceeds bound')
    record=json.loads(index.read_text(encoding='utf-8'));identifier=record.get('id')
    if (not isinstance(identifier,str) or not re.fullmatch(r'contact-[a-f0-9]{32}',identifier) or
        record.get('scope')!=SCOPE or record.get('executionEligible') is not False):
        raise ValueError('Invalid contact identity or scope')
    folder=(root/identifier).resolve();folder.relative_to(root)
    path=(folder/'dossier.json').resolve();path.relative_to(folder)
    if path.stat().st_size>8*1024*1024: raise ValueError('Contact dossier exceeds bound')
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=record['artifactSha256']: raise ValueError('Contact dossier hash mismatch')
    data=json.loads(raw)
    if (data.get('id')!=identifier or data.get('summary')!=record['summary'] or data.get('scope')!=SCOPE or
        data.get('executionEligible') is not False or data.get('recordedAt')!=record['recordedAt']):
        raise ValueError('Contact metadata mismatch')
    for artifact in data['artifacts']:
        file=(folder/artifact['file']).resolve();file.relative_to(folder)
        if file.stat().st_size>8*1024*1024 or file_digest(file)!=artifact['sha256']: raise ValueError('Contact source artifact changed')
    parent_dossier(workspace,data['sourceEnvironment'])
    identity=data.get('sceneProcessIdentity')
    try: live=bool(identity and generation_alive(identity))
    except (OSError,ValueError,KeyError): live=False
    return dict(evidence=dict(record,currentProcessAssociation='same_process_generation' if live else 'historical_or_unknown'))
