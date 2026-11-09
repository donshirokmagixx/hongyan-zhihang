"""Bounded, offline full-frame ORB diagnostics; no threshold fitting or control.

Only the existing features/compare_images definitions are loaded. Query selection
uses the pre-human-review first batch and immutable manifest roles, never labels.
Human label values are read only after the raw matching file has been saved.
"""
import argparse
import ast
from datetime import datetime,timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import time

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
WORKSPACE=ROOT/'research/semantic_review_20261106/workspace.py'
SOURCE=ROOT/'uav_frontend_workspace/frontend_app/bff/visual_evidence.py'
SELECTOR=ROOT/'research/semantic_review_20261106/assistant_review_draft.json'
VERSION=ROOT/'research/semantic_review_20261106/review_versions/dataset-fe7a327b6cef3cacc823c108c6845992'
FLAGS=dict(offlineOnly=True,acceptedAsCompletionEvidence=False,calibrated=False)

def read(path):return json.loads(path.read_text(encoding='utf-8'))
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,value):
    with path.open('x',encoding='utf-8') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
def load(path,name):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
def now():return datetime.now(timezone.utc).isoformat()

def dependencies():
    probe="import importlib.util,json,sys; r={'python':sys.version,'executable':sys.executable}; exec(\"for name in ('cv2','numpy'):\\n try: m=__import__(name); r[name]={'available':True,'version':m.__version__}\\n except ImportError as e: r[name]={'available':False,'reason':type(e).__name__}\"); print(json.dumps(r))"
    rows=[]
    for executable in ('C:/Users/35128/AppData/Local/Programs/Python/Python311/python.exe','E:/anaconda/envs/airsim_drl/python.exe'):
        completed=subprocess.run([executable,'-c',probe],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10)
        if completed.returncode:raise RuntimeError('Dependency probe failed: '+executable)
        rows.append(json.loads(completed.stdout.decode('utf-8')))
    return rows

def matcher():
    """Execute exactly two trusted source definitions, no capture/evaluate code."""
    source=SOURCE.read_text(encoding='utf-8');tree=ast.parse(source,filename=str(SOURCE))
    definitions=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in ('features','compare_images')]
    if len(definitions)!=2 or {node.name for node in definitions}!={'features','compare_images'}:
        raise ValueError('Existing matcher definitions changed')
    namespace={'Path':Path,'__name__':'autms_existing_orb_diagnostic_only'}
    exec(compile(ast.Module(body=definitions,type_ignores=[]),str(SOURCE),'exec'),namespace)
    definition_hash=hashlib.sha256('\n'.join(ast.get_source_segment(source,node) for node in definitions).encode('utf-8')).hexdigest()
    return namespace['compare_images'],definition_hash

def run(output,version):
    output=Path(output).resolve();output.relative_to(FOLDER)
    if output.exists():raise ValueError('Refusing to overwrite existing diagnostic output')
    version=Path(version).resolve();version.relative_to(ROOT/'research/semantic_review_20261106/review_versions')
    sys.path.insert(0,str(ROOT))
    workspace=load(WORKSPACE,'p21_diagnostic_workspace')
    receipt=workspace.inspect_version(version);receipt_sha=sha(version/'version.json')
    if receipt['mode']!='human_review' or receipt['offlineOnly'] is not True:
        raise ValueError('Expected the explicit human-reviewed offline version')
    # Parent integrity/real images are checked without any new human label values.
    parent=workspace.parent_inputs();manifest=read(version/'manifest.json')
    if receipt['parentPackageSha256']!=parent['parent_package_sha256']:
        raise ValueError('Human version belongs to another parent package')
    if workspace.digest(manifest['rows'])!=workspace.digest(parent['manifest']['rows']):
        raise ValueError('Reviewed version changed source identities or partition roles')
    selector=read(SELECTOR);first_batch={row['rowId'] for row in selector['rows']}
    selected=[row for row in manifest['rows'] if row['rowId'] in first_batch]
    queries=sorted([row for row in selected if row['role']=='sample'],key=lambda row:row['rowId'])
    references=sorted([row for row in selected if row['role']=='reference'],key=lambda row:row['rowId'])
    if len(first_batch)!=7 or len(queries)!=4 or len(references)!=3:
        raise ValueError('Diagnostic scope is fixed to the original 4 queries and 3 references')
    index={row['rowId']:row for row in parent['index']};images={}
    for row in selected:
        item=index[row['rowId']];path=ROOT/item['imagePath']
        if sha(path)!=row['imageSha256']:raise ValueError('Original image differs from the source manifest')
        images[row['rowId']]=dict(rowId=row['rowId'],role=row['role'],source=row['source'],
            imagePath=item['imagePath'],imageSha256=row['imageSha256'],metadataPath=item['metadataPath'],
            metadataSha256=item['metadataSha256'],**parent['dimensions'][row['rowId']])
    before_hashes={str(SOURCE):sha(SOURCE),str(WORKSPACE):sha(WORKSPACE),str(SELECTOR):sha(SELECTOR),str(Path(__file__).resolve()):sha(Path(__file__).resolve())}
    dependency_rows=dependencies()
    import cv2
    import numpy as np
    cv2.setNumThreads(1)
    if hasattr(cv2,'ocl'):cv2.ocl.setUseOpenCL(False)
    compare,definition_sha=matcher()
    output.mkdir()
    write(output/'dependency_checks.json',dict(**FLAGS,interpreters=dependency_rows,installationPerformed=False))
    pairs=[];rejected=[];started=now();elapsed=time.monotonic()
    for query in queries:
        for reference in references:
            if len(pairs)+len(rejected)>=12:raise ValueError('Comparison cap exceeded')
            q=images[query['rowId']];r=images[reference['rowId']]
            reason=('missing_run' if not q['source']['runId'] or not r['source']['runId'] else
                'same_run' if q['source']['runId']==r['source']['runId'] else
                'same_image' if q['imageSha256']==r['imageSha256'] else None)
            if reason:
                rejected.append(dict(queryId=q['rowId'],referenceId=r['rowId'],reason=reason));continue
            for image in (q,r):
                if sha(ROOT/image['imagePath'])!=image['imageSha256']:raise ValueError('Image changed before matching')
            cv2.setRNGSeed(0)
            values=compare(ROOT/r['imagePath'],ROOT/q['imagePath'],None)
            if set(values)!={'inliers','goodMatches','inlierRatio','quality'}:
                raise ValueError('Existing matcher output schema differs')
            for image in (q,r):
                if sha(ROOT/image['imagePath'])!=image['imageSha256']:raise ValueError('Image changed during matching')
            if any(sha(Path(path))!=value for path,value in before_hashes.items()):
                raise ValueError('Diagnostic source changed during matching')
            pairs.append(dict(queryId=q['rowId'],referenceId=r['rowId'],queryImageSha256=q['imageSha256'],
                referenceImageSha256=r['imageSha256'],raw=values,sourceImagesUnchangedAfterComparison=True))
    raw_result=dict(**FLAGS,schemaVersion='1.0',status='raw_matching_complete',startedAt=started,finishedAt=now(),
        elapsedSeconds=time.monotonic()-elapsed,sourceVersion=str(version.relative_to(ROOT)),sourceVersionReceiptSha256=receipt_sha,
        selection=dict(source=str(SELECTOR.relative_to(ROOT)),sourceSha256=sha(SELECTOR),
            policy='Pre-human first batch intersected with immutable manifest roles; no label-based selection',queries=len(queries),references=len(references)),
        matcher=dict(backend='orb_hamming_ransac_v1_full_frame',script=str(SOURCE.relative_to(ROOT)),scriptSha256=sha(SOURCE),
            loadedFunctions=['features','compare_images'],loadedDefinitionSha256=definition_sha,
            referencePreprocessing='Full original image; no historical Codex ROI or human ROI used',
            queryPreprocessing='Full original image',rngSeedEachPair=0,opencvThreads=1,openclEnabled=False,
            fixedExistingParameters='ORB nfeatures=800; Hamming ratio=.75; RANSAC reprojection=3px; no dataset tuning'),
        environment=dict(executable=sys.executable,python=sys.version,opencv=cv2.__version__,numpy=np.__version__),
        images=sorted(images.values(),key=lambda row:row['rowId']),comparisonCap=12,comparisons=len(pairs),rejectedPairs=rejected,
        pairs=pairs,scoreMeaning='Raw geometric matches/counts/ratio and image quality; never probability or completion decision',
        thresholdFitted=False,automaticCompletion=False,humanLabelValuesUsedByMatcher=False,
        failureInterpretation='Zero matches do not establish object absence; positive matches alone do not establish semantic sufficiency')
    # This file exists before human values are parsed for the separate comparison.
    write(output/'raw_results.json',raw_result)
    if sha(version/'version.json')!=receipt_sha:raise ValueError('Reviewed version receipt changed')
    if workspace.inspect_version(version)!=receipt:raise ValueError('Reviewed version changed')
    human=read(version/'label_audit.json')
    labels={(item['rowId'],item['condition']):item['state'] for item in human['labels']}
    comparison=[]
    for query in queries:
        comparison.append(dict(queryId=query['rowId'],rawReferenceComparisons=[item for item in pairs if item['queryId']==query['rowId']],
            independentHumanReview={condition:labels.get((query['rowId'],condition),'unknown') for condition in manifest['conditions']},
            interpretation='Descriptive paired review only; not a prediction, independent test or fitted threshold'))
    write(output/'human_review_comparison.json',dict(**FLAGS,schemaVersion='1.0',
        matchingResultsSavedBeforeHumanValuesWereRead=True,rawMatchingFileSha256=sha(output/'raw_results.json'),
        humanLabelSource=str((version/'label_audit.json').relative_to(ROOT)),humanLabelSourceSha256=sha(version/'label_audit.json'),
        queries=comparison,formalErrorRates=None,
        limitation='Only four queries from one route/run and same-junction reference views; not independent calibration/test coverage'))
    workspace.parent_inputs()
    if any(sha(Path(path))!=value for path,value in before_hashes.items()):raise ValueError('Source changed before finalization')
    write(output/'completion.json',dict(**FLAGS,status='completed',recordedAt=now(),comparisons=len(pairs),rejectedPairs=len(rejected),
        sourceImagesUnchanged=True,sourceCodeUnchanged=True,parentIntegrityRechecked=True,
        sourceSha256={str(Path(path).relative_to(ROOT)):value for path,value in before_hashes.items()},
        rawResultsSha256=sha(output/'raw_results.json'),humanComparisonSha256=sha(output/'human_review_comparison.json'),
        newFlight=False,newCapture=False,newModelRequest=False,newTraining=False,thresholdFitted=False))
    print(json.dumps(dict(status='completed',output=str(output),comparisons=len(pairs),rejected=len(rejected),calibrated=False)))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True);parser.add_argument('--version',default=str(VERSION))
    args=parser.parse_args();run(args.output,args.version)
