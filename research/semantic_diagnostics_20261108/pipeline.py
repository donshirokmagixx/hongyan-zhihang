"""Read-only grouping and diagnostic orchestration for the frozen human version."""
import argparse
from datetime import datetime,timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
sys.path.insert(0,str(ROOT))
from autms_runtime.semantic_grouping import audit_groups
from autms_runtime.semantic_dataset import validate_manifest

REVIEW=ROOT/'research/semantic_review_20261106'
HUMAN=REVIEW/'human_review_20261108'
OBSERVATIONS=ROOT/'research/semantic_verification_20261106/source_observations.json'
BASELINE=FOLDER/'orb_native38_fullframe_v1'

def read(path):return json.loads(path.read_text(encoding='utf-8'))
def raw(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')
def digest(value):return hashlib.sha256(raw(value)).hexdigest()
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def save(path,value):
    with path.open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
def load(path,name):
    spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

def trusted_inputs():
    workspace=load(REVIEW/'workspace.py','p21c_workspace')
    checked=read(HUMAN/'review_record_checks.json');version=Path(checked['firstImport']['path']).resolve()
    version.relative_to(REVIEW/'review_versions')
    receipt=workspace.inspect_version(version)
    if receipt['mode']!='human_review':raise ValueError('The initial review has not been recorded as a human declaration')
    for name,value in checked['versionFilesSha256'].items():
        if sha(version/name)!=value:raise ValueError('Frozen human version differs from its review confirmation')
    parent=workspace.parent_inputs();manifest=read(version/'manifest.json');labels=read(version/'labels.json')
    if (receipt['parentPackageSha256']!=parent['parent_package_sha256'] or manifest['rows']!=parent['manifest']['rows']):
        raise ValueError('Human version source provenance or partitions changed')
    if sum(label['reviewStatus']=='approved' for label in labels)!=19:raise ValueError('Human review label coverage changed')
    inventory_sha=sha(OBSERVATIONS)
    original=read(OBSERVATIONS);by_id={item['observationId']:item for item in original}
    observations=[]
    for row in manifest['rows']:
        item=by_id[row['rowId']]
        if item['imageSha256']!=row['imageSha256']:raise ValueError('Observation inventory image hash differs')
        if sha(ROOT/item['metadataPath'])!=item['metadataSha256']:raise ValueError('Original metadata changed')
        camera=item.get('cameraPose') or {};frame=camera.get('frame')
        # Run-local identities deliberately avoid asserting cross-run world registration.
        context=dict(frame=frame,contextId='run-local:'+digest(dict(kind=row['source']['kind'],
            run=row['source']['runId'],scene=item.get('sceneVersion'),home=item.get('homeVersion'),
            clock=item.get('clockSessionId')))) if frame else None
        observations.append(dict(rowId=row['rowId'],imageSha256=row['imageSha256'],source=row['source'],
            sceneVersion=item.get('sceneVersion'),coordinateContext=context,position=camera.get('position')))
    basis_paths=[REVIEW/'assistant_review_draft.json',HUMAN/'user_confirmation.json',OBSERVATIONS]
    basis=[dict(sourceRef=path.relative_to(ROOT).as_posix(),sha256=sha(path)) for path in basis_paths]
    pairs=[('obs-095bbcec04f4499096c1d13603b10a4e','obs-ed66816bbe7646bca4727f090d01d853'),
           ('obs-2e364a14fcd2472d832b68e361beb248','obs-6627c591c35a482ab02f47742b87257b'),
           ('obs-8120b4574be34eeb8e2f3c51757fcf60','obs-9bfb0f0811d94fa5837ce17e9252c99f')]
    rows={row['rowId']:row for row in manifest['rows']};links=[]
    for i,(a,b) in enumerate(pairs):
        links.append(dict(linkId='initial-overlap-'+str(i+1),kind='conservative_visual_overlap',
            a=dict(rowId=a,imageSha256=rows[a]['imageSha256']),b=dict(rowId=b,imageSha256=rows[b]['imageSha256']),
            basis=basis,reason='实际看图的参考/查询布局近重复，且用户确认同一目标；只保守合并防泄漏，不授予标签或跨run几何配准。'))
    if sha(OBSERVATIONS)!=inventory_sha:raise ValueError('Source inventory changed during reading')
    return dict(workspace=workspace,version=version,receipt=receipt,parent=parent,manifest=manifest,labels=labels,
        observations=observations,links=links,basisPaths=basis_paths,inventorySha256=inventory_sha)

def prepare(output):
    output=Path(output).resolve();output.relative_to(FOLDER)
    if output.exists():raise ValueError('Preserve prior grouping outputs; use a new directory')
    inputs=trusted_inputs();audit=audit_groups(inputs['manifest'],inputs['observations'],inputs['links'])
    proof={path.relative_to(ROOT).as_posix():sha(path) for path in inputs['basisPaths']}
    for link in inputs['links']:
        for item in link['basis']:
            if proof[item['sourceRef']]!=item['sha256']:raise ValueError('Overlap basis bytes changed')
    if sha(OBSERVATIONS)!=inputs['inventorySha256']:raise ValueError('Source inventory changed')
    output.mkdir()
    save(output/'group_inputs.json',dict(manifest=inputs['manifest'],observations=inputs['observations'],overlapLinks=inputs['links']))
    save(output/'group_audit.json',audit)
    save(output/'basis_verification.json',dict(passed=True,sourceBytesVerified=True,sourceSha256=proof,
        groupAuditSha256=sha(output/'group_audit.json'),sourceVersionReceiptSha256=sha(inputs['version']/'version.json'),
        sourceManifestSha256=validate_manifest(inputs['manifest'])['partitionHash'],
        actualLabelApprovalsUnchanged=True,geometryRegistrationClaimed=False,
        scope='Verified actual bytes of conservative visual-overlap basis; no claim of test independence'))
    print(json.dumps(audit['summary']))

def analyze(output):
    from autms_runtime.semantic_diagnostics import build_development_report
    output=Path(output).resolve();output.relative_to(FOLDER)
    if (output/'development_report.json').exists():raise ValueError('Preserve the existing analysis; use a new output')
    inputs=trusted_inputs();saved=read(output/'group_audit.json')
    expected=audit_groups(inputs['manifest'],inputs['observations'],inputs['links'])
    if digest(expected)!=digest(saved):raise ValueError('Grouping inputs changed since the saved audit')
    proof=read(output/'basis_verification.json')
    if not proof['passed'] or proof['groupAuditSha256']!=sha(output/'group_audit.json'):raise ValueError('Grouping proof changed')
    for path,value in proof['sourceSha256'].items():
        if sha(ROOT/path)!=value:raise ValueError('Grouping basis changed before analysis')
    complete=read(BASELINE/'completion.json');matches=read(BASELINE/'raw_results.json')
    if (not complete['sourceCodeUnchanged'] or not complete['sourceImagesUnchanged'] or
        complete['rawResultsSha256']!=sha(BASELINE/'raw_results.json')):raise ValueError('Raw matcher integrity proof differs')
    for path,value in complete['sourceSha256'].items():
        if sha(ROOT/path)!=value:raise ValueError('Matcher source version changed')
    selector=REVIEW/'assistant_review_draft.json'
    selection=[row['rowId'] for row in read(selector)['rows']]
    report=build_development_report(inputs['manifest'],inputs['labels'],saved,matches,selection,
        sha(inputs['version']/'version.json'),sha(selector))
    save(output/'development_report.json',report)
    save(output/'analysis_provenance.json',dict(recordedAt=datetime.now(timezone.utc).isoformat(),
        humanVersion=str(inputs['version'].relative_to(ROOT)),humanVersionReceiptSha256=sha(inputs['version']/'version.json'),
        originalHumanReviewChecksSha256=sha(HUMAN/'review_record_checks.json'),
        groupingAuditSha256=sha(output/'group_audit.json'),rawMatchesSha256=sha(BASELINE/'raw_results.json'),
        matcherCompletionSha256=sha(BASELINE/'completion.json'),reportSha256=sha(output/'development_report.json'),
        sourceLabelsAndPartitionsChanged=False,calibrationReleased=False,runtimeEvidenceProduced=False))
    print(json.dumps(dict(completed=True,queries=len(report['queries']),formalTestEligible=False,formalErrorRates=None)))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('command',choices=['prepare','analyze'])
    parser.add_argument('--output',default=str(FOLDER/'analysis_v1'));args=parser.parse_args()
    {'prepare':prepare,'analyze':analyze}[args.command](args.output)
