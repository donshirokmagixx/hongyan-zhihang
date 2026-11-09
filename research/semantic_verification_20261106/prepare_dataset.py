"""Build a new immutable offline review package; never change source records."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
sys.path.insert(0,str(ROOT))
from autms_runtime.semantic_dataset import validate_manifest,review_labels

CONDITIONS=['target_identity','required_region','image_quality']
TARGET='poi_construction_intersection_01'
def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')).hexdigest()
def read(path):return json.loads(path.read_text(encoding='utf-8'))
def write(path,value):
    with path.open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)

def prepare(output):
    output=Path(output).resolve();output.relative_to(FOLDER)
    if output.exists():raise ValueError('Existing dataset packages are immutable; use a new version directory')
    observations=read(FOLDER/'source_observations.json');inventory=read(FOLDER/'inventory.json')
    sources=read(FOLDER/'source_manifest.json');diagnostics=read(FOLDER/'diagnostic_inventory.json')
    spec=dict(schemaVersion='1.0',targetId=TARGET,targetVersion='construction-intersection-image-v1',
        scope='single_image_evidence_sufficiency_only',conditions=CONDITIONS,
        conditionDefinitions={
            'target_identity':'图中可辨识主体与用户确认的施工路口结构相符；未辨认不能证明对象不存在',
            'required_region':'满足经审核的取证区域要求；区域要求或ROI未审核时保持未知',
            'image_quality':'图像足以核对身份与必要区域；质量分数不能代替逐图审核'},
        taskLevelConditionsNotInImageClassifier=['relation_support','capture_freshness','task_constraints'],
        confirmationSource=inventory['target']['confirmationSource'],
        confirmationScope='Target identity only; Codex ROI and image sufficiency still require review',
        referenceIds=inventory['referenceIds'],
        status='offline_review_specification',offlineOnly=True,acceptedAsCompletionEvidence=False)
    spec_hash=digest(spec);rows=[];labels=[];index=[]
    for item in observations:
        confirmed=item['identityConfirmation']['confirmed'] is True
        source_id=item.get('missionId') or item.get('observationId')
        rows.append(dict(rowId=item['observationId'],source=dict(kind=item['kind'],id=source_id,runId=item.get('runId')),
            routeGroup=None,templateFamily=None,nearDuplicateGroup=None,imageSha256=item['imageSha256'],
            originImageSha256=item['imageSha256'],role='reference' if confirmed else 'sample',
            split='reference' if confirmed else 'unassigned',groupReview='pending'))
        index.append(dict(rowId=item['observationId'],imagePath=item['imagePath'],imageSha256=item['imageSha256'],
            metadataPath=item['metadataPath'],metadataSha256=item['metadataSha256'],
            sceneVersion=item.get('sceneVersion'),sensorVersion=item.get('sensorVersion'),
            missing=item['missing'],legacyIdentityHint=item['identityConfirmation'],
            sourceObservation=dict(kind=item['kind'],missionId=item.get('missionId'),runId=item.get('runId')),
            sourceMetadataAuthority='Sensor metadata preserved; separately recorded event supplements remain in source inventory',
            taskLevelConditions={key:'unknown' for key in spec['taskLevelConditionsNotInImageClassifier']}))
        for condition in CONDITIONS:
            labels.append(dict(labelId='pending-'+digest([item['observationId'],condition])[:24],rowId=item['observationId'],
                imageSha256=item['imageSha256'],targetSpecHash=spec_hash,labelVersion='p21-labels-v1',
                condition=condition,verdict='unknown',reviewStatus='pending',reviewerKind='assistant',
                reviewerId=None,reviewedAt=None,evidenceSufficient=False))
    manifest=dict(schemaVersion='1.0',targetSpecHash=spec_hash,labelVersion='p21-labels-v1',conditions=CONDITIONS,rows=rows)
    partition=validate_manifest(manifest);truth=review_labels(manifest,labels)
    if any(value['state']!='unknown' for value in truth['labels']):raise AssertionError('Pending labels became truth')
    package=dict(schemaVersion='1.0',createdAt=datetime.now(timezone.utc).isoformat(),
        targetSpecHash=spec_hash,partitionHash=partition['partitionHash'],referenceHash=partition['referenceHash'],
        rows=len(rows),pendingConditions=len(labels),offlineOnly=True,acceptedAsCompletionEvidence=False,
        thresholdSelection='not_started_no_approved_calibration_partition',
        sourceInventorySha256=hashlib.sha256((FOLDER/'inventory.json').read_bytes()).hexdigest(),files={})
    outputs={'target_spec.json':spec,'manifest.json':manifest,'labels_pending.json':labels,
        'source_index.json':index,'source_files.json':sources,'partition_audit.json':partition,
        'label_audit.json':truth,'historical_diagnostics.json':diagnostics}
    # All substantive validation occurs before creating the new package.
    output.mkdir()
    for name,value in outputs.items():
        path=output/name;write(path,value);package['files'][name]=hashlib.sha256(path.read_bytes()).hexdigest()
    write(output/'package.json',package)
    print(json.dumps(dict(output=str(output),rows=len(rows),pendingConditions=len(labels),
        candidateRunComponents=len(partition['components']),calibration='blocked',test='not_available')))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',default=str(FOLDER/'dataset_v1'))
    prepare(parser.parse_args().output)
