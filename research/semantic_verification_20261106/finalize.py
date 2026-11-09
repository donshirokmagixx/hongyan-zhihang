"""Read-only final checks and durable handoff; never update prior phase artifacts."""
from datetime import datetime,timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import re

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
def read(path):return json.loads(path.read_text(encoding='utf-8'))
def save(name,value):(FOLDER/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
def load(name):
    spec=importlib.util.spec_from_file_location('p21_final_'+name,FOLDER/(name+'.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

checks=read(FOLDER/'checks_final/checks.json');package=read(FOLDER/'package_checks.json')
assert checks['passed'] and checks['sourceUnchanged'] and package['passed'] and all(package['checks'].values())
assert all(hashlib.sha256((ROOT/key).read_bytes()).hexdigest()==value for key,value in checks['sourceSha256'].items())
audit=load('audit_dataset').audit(FOLDER/'dataset_v1')
assert audit['labelStates']=={'unknown':222} and audit['calibration']['thresholds'] is None
context=load('audit_context').audit();save('context_final.json',context)
assert context['previousCloseoutComplete'] and context['noPriorArtifactChanges']
health=context.get('runtimeHealth',{})
assert health.get('version')=='0.4.17' and context['runtimeMatchesPrevious']
assert not health['activeMissionId'] and not health['activeCameraJobId']
assert not any(context['ports'][str(port)] for port in (5181,5182,41451))
assert all(service['matchesPreviousIdentity'] for service in context['services'].values())
record=dict(recordedAt=datetime.now(timezone.utc).isoformat(),stage='P2.1A',
    status='preparation_complete_calibration_not_released',priorStage='P2.0 complete and preserved',
    sourceVersion='0.4.17 service unchanged; p21 offline protocol v1',
    rows=audit['rows'],pendingConditions=audit['conditions'],runCandidateComponents=audit['runComponents'],
    reviewedComponents=audit['approvedComponents'],sourceFilesVerified=audit['checkedSourceFiles'],
    checks=checks['checks'],packageChecks=len(package['checks']),independentReview='Two findings fixed and original reproductions rejected',
    priorBusinessArtifactsUnchanged=True,newPackageStillImmutable=True,
    calibration='blocked_by_review_and_independent_coverage',formalEvaluation='not_run',
    thresholdsSelected=False,runtimeEvidenceProduced=False,
    newServices=0,newFlights=0,newCaptures=0,paidApiCalls=0,trainingRuns=0,
    scope='Offline data/protocol/tool preparation; no P2.0 replay or model-effect claim')
save('closeout.json',record)

documents=list((ROOT/'docs/memory').glob('*.md'))+[
    ROOT/'docs/memory/LOGS/2026-11-06-p21-offline-preparation.md',ROOT/'research/mainline_20261020/实施进度.md']+list(FOLDER.glob('*.md'))
broken=[];links=0
for path in documents:
    text=path.read_text(encoding='utf-8')
    if path.name=='实施进度.md':text=text.split('## 2026-11-06 方案交接',1)[0]
    for target in re.findall(r'!?\[[^\]]+\]\(([^)\n]+)\)',text):
        target=target.strip().strip('<>').split('#',1)[0]
        if not target or re.match(r'^[a-z]+://',target):continue
        resolved=Path(target)
        if not resolved.is_absolute():resolved=path.parent/resolved
        links+=1
        if not resolved.exists():broken.append(dict(file=path.relative_to(ROOT).as_posix(),target=target))
save('docs_link_audit.json',dict(passed=not broken,linksChecked=links,broken=broken))
assert not broken,broken
progress=read(FOLDER/'progress.json')
progress.update(state='preparation_complete_calibration_pending',completedAt=record['recordedAt'],
    overallP21='in_progress_not_calibrated',
    checks=dict(python311=checks['checks'][0]['testsRun'],native38=checks['checks'][1]['testsRun'],packageChecks=len(package['checks']),preservation=True),
    evidence=['context_audit.json','inventory.json','offline_audit_final.json','checks_final/checks.json','package_checks.json','closeout.json'],
    resume=['Keep P2.0 and dataset_v1 immutable; use handoff and fresh runtime identity',
        'Review initial image-condition examples and region definition; create a new label/data version with independent reviewer basis',
        'Review spatial/template/near-neighbor grouping; acquire additional independent coverage only under the applicable new request/validation scope',
        'Use calibration data only to freeze verifier/scope/thresholds, then evaluate independent test; preserve unknown if insufficient',
        'After semantic production/source adapter validation, continue P2.2 software review and bounded recapture; Q13 component remains to be selected'])
save('progress.json',progress)
save('artifact_manifest.json',dict(artifacts={path.relative_to(FOLDER).as_posix():hashlib.sha256(path.read_bytes()).hexdigest()
    for path in sorted(FOLDER.rglob('*')) if path.is_file() and '__pycache__' not in path.parts and path.name!='artifact_manifest.json'},
    implementationSourceSha256={key:hashlib.sha256((ROOT/key).read_bytes()).hexdigest() for key in ('autms_runtime/semantic_dataset.py','tests/test_semantic_dataset.py')}))
print(json.dumps(dict(stage='P2.1A',prepared=True,calibrated=False,priorDataUnchanged=True,checksEach=checks['checks'][0]['testsRun'],packageChecks=len(package['checks']),links=links)))
