"""Validate the actual human review and prior data; save the current handoff."""
from datetime import datetime,timezone
import importlib.util
import json
from pathlib import Path
import re

FOLDER=Path(__file__).resolve().parent;BASE=FOLDER.parent;ROOT=BASE.parents[1]
def load(path,name):
    spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
module=load(BASE/'validate_workflow.py','p21_actual_human_validation');workspace=module.workspace
read=workspace.read
def save(name,value):
    (FOLDER/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
check=read(FOLDER/'review_record_checks.json');confirmation=read(FOLDER/'user_confirmation.json')
assert check['passed'] and check['approvedConditionLabels']==19 and check['effectiveConditionCounts']=={'unknown':203,'satisfied':18,'violated':1}
version=Path(check['firstImport']['path']);receipt=workspace.inspect_version(version)
assert receipt['mode']=='human_review' and receipt['calibrationEligible'] is False
assert all(workspace.file_hash(version/name)==sha for name,sha in check['versionFilesSha256'].items())
assert workspace.file_hash(BASE/'workspace_v2/index.html')==read(BASE/'workspace_v2/build.json')['htmlSha256']
snapshot=module.snapshot();baseline=read(BASE/'validation_20261108/baseline.json')
assert not snapshot['changedPriorPhaseArtifacts'] and not snapshot['changedPriorImplementation'] and not snapshot['changedOriginalSources']
assert snapshot['runtimeDataFiles']==baseline['runtimeDataFiles'] and snapshot['databaseRows']==baseline['databaseRows']
prior=read(BASE/'artifact_manifest.json')
assert all(workspace.file_hash(BASE/name)==sha for name,sha in prior['artifacts'].items())
assert all(workspace.file_hash(ROOT/name)==sha for name,sha in prior['implementationSourceSha256'].items())
desktop=read(FOLDER/'desktop_window.json')
assert desktop['opened'] and desktop['maximized'] and desktop['nativeWidth']>=1000 and desktop['viewportEmulationUsed'] is False
save('preservation_checks.json',dict(passed=True,originalSourceFiles=snapshot['sourceCount'],priorArtifactsUnchanged=True,
    priorBusinessRecordsUnchanged=True,parentPackageUnchanged=check['parentUnchanged'],priorDraftVersionsUnchanged=True,
    humanVersionVerified=True,desktopNativeSize=[desktop['nativeWidth'],desktop['nativeHeight']]))
record=dict(dateAsiaShanghai='2026-11-08',recordedAt=datetime.now(timezone.utc).isoformat(),state='initial_human_review_complete',
    source='Actual user reviewed the seven displayed images and authorized transcription',
    reviewedImages=7,meetsRequirements=6,insufficientImage=3,approvedConditions=19,
    effectiveConditions=check['effectiveConditionCounts'],datasetVersion=str(version.relative_to(BASE)),
    reviewNoLongerRequiresUserForm=True,desktopSummaryOpened=True,
    sourceCalibrationCompleted=False,runtimeEvidenceProduced=False,newFlight=False,newCapture=False,newOnlineModel=False,
    next=['Do not ask for repeated review of these seven images or the confirmed region definition',
        'Use the actual human version for conservative group/overlap and reference-contamination checks',
        'Keep this overlapping initial batch as development review data; prepare independent coverage before calibration/test',
        'Then continue offline verifier comparison and the constrained recovery prerequisites'])
save('progress.json',record)
documents=[FOLDER/'审核记录与续接.md',ROOT/'docs/memory/PROGRESS.md',ROOT/'docs/memory/NEXT_STEPS.md',ROOT/'docs/memory/DECISIONS.md',ROOT/'research/mainline_20261020/实施进度.md']
broken=[];count=0
for path in documents:
    text=path.read_text(encoding='utf-8')
    if path.name=='实施进度.md':text=text.split('## 2026-11-08 P2.1B',1)[0]
    for target in re.findall(r'!?\[[^\]]+\]\(([^)\n]+)\)',text):
        target=target.strip().strip('<>').split('#',1)[0]
        if not target or re.match(r'^[a-z]+://',target):continue
        resolved=Path(target)
        if not resolved.is_absolute():resolved=path.parent/resolved
        count+=1
        if not resolved.exists():broken.append(dict(file=str(path.relative_to(ROOT)),target=target))
save('link_checks.json',dict(passed=not broken,checked=count,broken=broken));assert not broken,broken
save('artifact_manifest.json',{path.relative_to(FOLDER).as_posix():workspace.file_hash(path) for path in sorted(FOLDER.rglob('*'))
    if path.is_file() and '__pycache__' not in path.parts and path.name!='artifact_manifest.json'})
print(json.dumps(dict(passed=True,reviewCompleted=True,images=7,accepted=6,insufficient=3,humanLabels=19,desktopMaximized=True,oldDataPreserved=True)))
