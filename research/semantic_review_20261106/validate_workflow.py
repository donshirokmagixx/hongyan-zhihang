"""Check actual assistant-draft import and preservation of prior data."""
from datetime import datetime,timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
import urllib.request

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
OUT=FOLDER/'validation_20261108';OUT.mkdir(exist_ok=True)
spec=importlib.util.spec_from_file_location('p21b_workspace',FOLDER/'workspace.py')
workspace=importlib.util.module_from_spec(spec);spec.loader.exec_module(workspace)
def read(path):return json.loads(path.read_text(encoding='utf-8'))
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def save(name,value):(OUT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
def tree(folder):
    return {path.relative_to(folder).as_posix():sha(path) for path in sorted(folder.rglob('*'))
        if path.is_file() and '__pycache__' not in path.parts}

def snapshot():
    prior=ROOT/'research/semantic_verification_20261106'
    archived=read(prior/'artifact_manifest.json')
    mismatches=[key for key,value in archived['artifacts'].items() if sha(prior/key)!=value]
    source_mismatches=[key for key,value in archived['implementationSourceSha256'].items() if sha(ROOT/key)!=value]
    files=read(prior/'source_manifest.json')
    changed=[key for key,value in files.items() if sha(ROOT/key)!=value['sha256']]
    data=ROOT/'research/mainline_20261020/runtime_data';current={}
    for path in sorted(data.rglob('*')):
        if not path.is_file() or path.name in ('runtime.sqlite3-shm','runtime.sqlite3-wal'):continue
        current[path.relative_to(data).as_posix()]='lock-size:'+str(path.stat().st_size) if path.suffix=='.lock' else sha(path)
    with sqlite3.connect((data/'runtime.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        db.execute('PRAGMA query_only=ON')
        rows={}
        for table in ('missions','events','execution_diagnostics','geometry_surveys','control_lease'):
            rows[table]=workspace.digest(db.execute('SELECT * FROM '+table).fetchall())
    health=None
    try:
        http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with http.open('http://127.0.0.1:5180/api/runtime/health',timeout=2) as response:health=json.load(response)
    except OSError:pass
    return dict(recordedAt=datetime.now(timezone.utc).isoformat(),
        changedPriorPhaseArtifacts=mismatches,changedPriorImplementation=source_mismatches,
        changedOriginalSources=changed,priorPhaseArtifactManifestSha256=sha(prior/'artifact_manifest.json'),
        sourceCount=len(files),runtimeDataFiles=current,databaseRows=rows,runtimeHealth=health)

def run():
    baseline_path=OUT/'baseline.json'
    if baseline_path.exists():raise ValueError('Preserve the existing baseline; run final/read-only checks separately')
    before=snapshot();save('baseline.json',before)
    assert not before['changedPriorPhaseArtifacts'] and not before['changedPriorImplementation'] and not before['changedOriginalSources']
    payload=FOLDER/'workspace_v2/assistant_draft_payload.json'
    first=workspace.import_review(payload,FOLDER/'review_versions')
    folder=Path(first['path']);first_files=tree(folder)
    second=workspace.import_review(payload,FOLDER/'review_versions')
    assert not first['repeated'] and second['repeated'] and first_files==tree(folder)
    receipt=workspace.inspect_version(folder)
    labels=read(folder/'labels.json');audit=read(folder/'label_audit.json');record=read(folder/'review_record.json')
    manifest=read(folder/'manifest.json');parent=read(workspace.PARENT/'manifest.json')
    assert receipt['mode']=='draft' and record['mode']=='draft' and not record['runtimeEvidenceProduced']
    assert len(labels)==222 and all(label['reviewStatus']=='pending' for label in labels)
    assert all(value['state']=='unknown' for value in audit['labels'])
    assert manifest['rows']==parent['rows'] and manifest['targetSpecHash']!=parent['targetSpecHash']
    assert len(record['payload']['annotations'])==21
    assert read(folder/'target_spec.json')['regionCriterion']==read(FOLDER/'criterion.json')
    after=snapshot();save('after_import.json',after)
    assert before['runtimeDataFiles']==after['runtimeDataFiles'] and before['databaseRows']==after['databaseRows']
    assert not after['changedPriorPhaseArtifacts'] and not after['changedOriginalSources']
    result=dict(passed=True,recordedAt=datetime.now(timezone.utc).isoformat(),
        mode='real_assistant_draft_only',firstImport=first,repeatedImport=second,versionFilesSha256=first_files,
        annotations=21,labels=222,effectiveUnknown=222,approvedHumanLabels=0,partitionsUnchanged=True,
        originalSourcesPreserved=True,originalBusinessRecordsPreserved=True,
        paidModelCalls=0,newCaptures=0,newFlights=0,calibrated=False,
        scope='Actual old images and assistant proposals; no real human approval was fabricated')
    save('workflow_checks.json',result)
    print(json.dumps(dict(passed=True,annotations=21,allUnknown=222,repeatedUnchanged=True,version=str(folder))))

if __name__=='__main__':run()
