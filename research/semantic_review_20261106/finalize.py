"""Finalize the offline workflow without rewriting any earlier phase artifact."""
from datetime import datetime,timezone
import importlib.util
import json
from pathlib import Path
import re
import socket

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1];OUT=FOLDER/'validation_20261108'
def load(path,name):
    spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
module=load(FOLDER/'validate_workflow.py','p21b_final_validation');workspace=module.workspace
read=module.read
def save(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')

checks=read(OUT/'checks.json');browser=read(OUT/'browser_acceptance.json');file_probe=read(OUT/'local_file_checks.json')
workflow=read(OUT/'workflow_checks.json');browser_import=read(OUT/'browser_import_checks.json');preview=read(OUT/'preview.json')
assert checks['passed'] and checks['sourceUnchanged'] and browser['passed'] and file_probe['passed']
assert all(value is True for value in browser['checks'].values())
assert all(value is True for value in file_probe['checks'].values())
assert workflow['passed'] and browser_import['passed']
assert preview['active'] is False and preview['exitConfirmed'] is True
with socket.socket() as client:
    client.settimeout(.3);assert client.connect_ex(('127.0.0.1',int(preview['url'].rsplit(':',1)[1])))!=0
assert all(workspace.file_hash(ROOT/key)==value for key,value in checks['sourceSha256'].items())
build=read(FOLDER/'workspace_v2/build.json')
assert workspace.file_hash(FOLDER/'workspace_v2/index.html')==build['htmlSha256']
assert all(workspace.file_hash(FOLDER/'ui'/name)==value for name,value in build['uiSourceSha256'].items())
assert build['htmlSha256']==preview['htmlSha256']
after=module.snapshot();save(OUT/'final_preservation.json',after)
before=read(OUT/'baseline.json')
assert before['runtimeDataFiles']==after['runtimeDataFiles'] and before['databaseRows']==after['databaseRows']
assert not after['changedPriorPhaseArtifacts'] and not after['changedPriorImplementation'] and not after['changedOriginalSources']
versions=[]
for check in (workflow,browser_import):
    folder=Path(check.get('firstImport',check.get('importResult'))['path']);receipt=workspace.inspect_version(folder)
    assert receipt['mode']=='draft'
    assert all(workspace.file_hash(folder/name)==value for name,value in check['versionFilesSha256'].items())
    labels=read(folder/'labels.json');truth=read(folder/'label_audit.json')
    assert all(label['reviewStatus']=='pending' for label in labels) and all(label['state']=='unknown' for label in truth['labels'])
    versions.append(str(folder.relative_to(FOLDER)))
record=dict(dateAsiaShanghai='2026-11-08',recordedAt=datetime.now(timezone.utc).isoformat(),stage='P2.1B',
    status='review_workflow_complete_human_labels_and_calibration_pending',runtimeSourceVersion='0.4.17 unchanged',
    checksEachInterpreter=checks['checks'][0]['testsRun'],browserChecks=len(browser['checks']),localFileChecks=len(file_probe['checks']),
    preservedSourceFiles=after['sourceCount'],priorPhaseArtifactsUnchanged=True,priorBusinessRecordsUnchanged=True,
    newOfflineDraftVersions=versions,realHumanApprovals=0,allEffectiveLabelsUnknown=True,
    previewExitConfirmed=True,criterionConfirmedByUser=True,newFlights=0,newCaptures=0,onlineModelCalls=0,trainingRuns=0,
    calibrated=False,workspace='workspace_v2/index.html',supersededWorkspace='workspace_v1/index.html')
save(OUT/'closeout.json',record)

paths=list((ROOT/'docs/memory').glob('*.md'))+[ROOT/'docs/memory/LOGS/2026-11-08-p21b-review-workflow.md',
    ROOT/'research/mainline_20261020/实施进度.md',FOLDER/'审核使用与验收说明.md']
broken=[];links=0
for path in paths:
    content=path.read_text(encoding='utf-8')
    if path.name=='实施进度.md':content=content.split('## 2026-11-06 P2.1A',1)[0]
    for target in re.findall(r'!?\[[^\]]+\]\(([^)\n]+)\)',content):
        target=target.strip().strip('<>').split('#',1)[0]
        if not target or re.match(r'^[a-z]+://',target):continue
        resolved=Path(target)
        if not resolved.is_absolute():resolved=path.parent/resolved
        links+=1
        if not resolved.exists():broken.append(dict(file=path.relative_to(ROOT).as_posix(),target=target))
save(OUT/'docs_link_audit.json',dict(passed=not broken,linksChecked=links,broken=broken));assert not broken,broken
progress=read(FOLDER/'progress.json')
progress.update(dateAsiaShanghai='2026-11-08',startedDate='2026-11-06',
    state='review_workflow_complete_awaiting_independent_review_and_data',completedAt=record['recordedAt'],
    checks=dict(eachInterpreter=record['checksEachInterpreter'],browser=record['browserChecks'],localFile=record['localFileChecks'],preservation=True),
    actualHumanApprovals=0,overallP21='in_progress_not_calibrated',
    evidence=['validation_20261108/closeout.json','validation_20261108/checks.json','validation_20261108/browser_acceptance.json',
        'validation_20261108/local_file_checks.json','validation_20261108/workflow_checks.json','validation_20261108/browser_import_checks.json'],
    resume=['Use workspace_v2 via 打开图像审核.cmd; do not re-run old flight or overwrite dataset_v1',
        'Operator reviews initial query/insufficient images, exports explicit human package; criterion and original reference identity need no repeat confirmation',
        'Import the new JSON via wrapper; compare source/hash/ROI/reasons and inspect unknowns; do not auto-merge sibling versions',
        'Review spatial/template/near-neighbor grouping and obtain independent coverage before calibration and test',
        'Only after trusted semantic production/adapter validation continue P2.2 constrained recovery'])
save(FOLDER/'progress.json',progress)
save(FOLDER/'artifact_manifest.json',dict(artifacts={path.relative_to(FOLDER).as_posix():workspace.file_hash(path)
    for path in sorted(FOLDER.rglob('*')) if path.is_file() and '__pycache__' not in path.parts and path.name!='artifact_manifest.json'},
    implementationSourceSha256={key:workspace.file_hash(ROOT/key) for key in ('autms_runtime/semantic_review.py','tests/test_semantic_review.py','tests/test_semantic_review_workspace.py')}))
print(json.dumps(dict(passed=True,stage='P2.1B',eachInterpreter=record['checksEachInterpreter'],browser=record['browserChecks'],
    localFile=record['localFileChecks'],originalsPreserved=True,previewStopped=True,links=links)))
