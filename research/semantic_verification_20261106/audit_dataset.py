"""Verify a frozen review package and report gaps without selecting thresholds."""
import argparse
from collections import Counter
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
sys.path.insert(0,str(ROOT))
from autms_runtime.semantic_dataset import validate_manifest,review_labels

def read(path):return json.loads(path.read_text(encoding='utf-8'))
def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')).hexdigest()
def safe(root,value):
    relative=Path(value)
    if relative.is_absolute() or '..' in relative.parts:raise ValueError('Only contained relative source paths are permitted')
    path=root/relative;current=root
    for part in relative.parts:
        current=current/part
        if current.is_symlink() or (getattr(current.lstat(),'st_file_attributes',0)&0x400):
            raise ValueError('Offline source cannot be a symlink or reparse point')
    path.resolve().relative_to(root.resolve())
    return path

def audit(dataset):
    dataset=Path(dataset).resolve();package=read(dataset/'package.json')
    expected={'target_spec.json','manifest.json','labels_pending.json','source_index.json','source_files.json',
              'partition_audit.json','label_audit.json','historical_diagnostics.json'}
    if (package.get('schemaVersion')!='1.0' or package.get('offlineOnly') is not True or
        package.get('acceptedAsCompletionEvidence') is not False or set(package.get('files',{}))!=expected):
        raise ValueError('Unexpected offline package schema or file set')
    for key,value in package['files'].items():
        if hashlib.sha256(safe(dataset,key).read_bytes()).hexdigest()!=value:raise ValueError('Package digest changed: '+key)
    spec=read(dataset/'target_spec.json');manifest=read(dataset/'manifest.json')
    if digest(spec)!=manifest['targetSpecHash'] or digest(spec)!=package['targetSpecHash']:
        raise ValueError('Target specification differs')
    partition=validate_manifest(manifest);truth=review_labels(manifest,read(dataset/'labels_pending.json'))
    if (partition['partitionHash']!=package['partitionHash'] or partition['referenceHash']!=package['referenceHash'] or
        partition!=read(dataset/'partition_audit.json') or truth!=read(dataset/'label_audit.json')):
        raise ValueError('Frozen partition or label projection differs')
    checked=0;source_bytes=0
    source_files=read(dataset/'source_files.json')
    for key,value in source_files.items():
        raw=safe(ROOT,key).read_bytes()
        if len(raw)!=value['bytes'] or hashlib.sha256(raw).hexdigest()!=value['sha256']:
            raise ValueError('Original source digest differs: '+key)
        checked+=1;source_bytes+=len(raw)
    index=read(dataset/'source_index.json');by_id={row['rowId']:row for row in manifest['rows']}
    if len(index)!=len(by_id) or {item['rowId'] for item in index}!=set(by_id):raise ValueError('Source index coverage differs')
    for item in index:
        row=by_id[item['rowId']];source=row['source']
        image_path=safe(ROOT,item['imagePath']);metadata_path=safe(ROOT,item['metadataPath'])
        if item['imageSha256']!=row['imageSha256'] or hashlib.sha256(image_path.read_bytes()).hexdigest()!=item['imageSha256']:
            raise ValueError('Image index does not bind the manifest')
        if hashlib.sha256(metadata_path.read_bytes()).hexdigest()!=item['metadataSha256']:
            raise ValueError('Metadata index differs')
        if (source_files.get(item['imagePath'],{}).get('sha256')!=item['imageSha256'] or
            source_files.get(item['metadataPath'],{}).get('sha256')!=item['metadataSha256']):
            raise ValueError('Index files are outside the frozen source inventory')
        metadata=read(metadata_path)
        if metadata.get('observationId')!=row['rowId'] or metadata.get('sha256')!=row['imageSha256']:
            raise ValueError('Metadata belongs to another observation or image')
        if source['kind']=='legacy_m1':
            actual_run=metadata.get('acquisitionRunId');actual_id=metadata.get('observationId')
            expected_folder=ROOT/'research/vln_integration_20260910/m1_visual/observations'/row['rowId']
            expected_image=expected_folder/'image.png'
        elif source['kind']=='runtime_mission':
            actual_run=metadata.get('runId');actual_id=metadata.get('missionId')
            expected_folder=ROOT/'research/mainline_20261020/runtime_data/missions'/str(actual_id)/'observations'/row['rowId']
            expected_image=expected_folder/'rgb.png'
        elif source['kind']=='motion_capture':
            actual_run=metadata.get('runId');actual_id=metadata.get('observationId')
            expected_folder=ROOT/'research/mainline_20261020/runtime_data/motion_captures'/str(actual_run)/'observations'/row['rowId']
            expected_image=expected_folder/'rgb.png'
        else:raise ValueError('Unknown original source kind')
        if (actual_run!=source['runId'] or actual_id!=source['id'] or
            metadata_path.resolve()!=(expected_folder/'metadata.json').resolve() or image_path.resolve()!=expected_image.resolve()):
            raise ValueError('Metadata source/run/path binding differs')
        expected_observation=dict(kind=source['kind'],missionId=metadata.get('missionId'),runId=actual_run)
        if item['sourceObservation']!=expected_observation:
            raise ValueError('Source index identity differs from original metadata')
    counts=Counter(row['split'] for row in manifest['rows']);states=Counter(label['state'] for label in truth['labels'])
    return dict(schemaVersion='1.0',recordedAt=datetime.now(timezone.utc).isoformat(),
        status='prepared_calibration_blocked',offlineOnly=True,acceptedAsCompletionEvidence=False,
        packageSha256=hashlib.sha256((dataset/'package.json').read_bytes()).hexdigest(),
        targetSpecHash=manifest['targetSpecHash'],partitionHash=partition['partitionHash'],
        rows=len(by_id),conditions=len(truth['labels']),labelStates=dict(states),splits=dict(counts),
        runComponents=len(partition['components']),approvedComponents=sum(group['reviewComplete'] for group in partition['components']),
        checkedSourceFiles=checked,checkedSourceBytes=source_bytes,
        calibration=dict(status='blocked',thresholds=None,reasons=['no_approved_spatial_and_template_groups',
            'no_independently_reviewed_condition_labels','no_calibration_partition','no_independent_test_partition',
            'legacy_orb_is_identity_diagnostic_not_full_evidence_verifier']),
        formalEvaluation=dict(status='not_run',independentTestRows=counts.get('test',0),falseAcceptRate=None,falseRejectRate=None,
            reason='Do not present an empty test set or unreviewed labels as zero error'),
        sensorRequests=0,modelRequests=0,trainingRuns=0,executionRequests=0,
        legacyDiagnostics='Preserved for inspection only; no diagnostic score is converted to a reviewed label')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset',default=str(FOLDER/'dataset_v1'))
    parser.add_argument('--output',required=True)
    args=parser.parse_args();output=Path(args.output)
    if output.exists():raise ValueError('Refusing to overwrite an offline audit report')
    result=audit(args.dataset)
    with output.open('x',encoding='utf-8') as stream:json.dump(result,stream,ensure_ascii=False,indent=2)
    print(json.dumps(dict(status=result['status'],rows=result['rows'],conditions=result['conditions'],sources=result['checkedSourceFiles'])))
