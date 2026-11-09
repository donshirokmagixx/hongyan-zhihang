"""Build a self-contained image review page and import only new offline versions."""
import argparse
import base64
from datetime import datetime,timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import struct
import sys
import uuid

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
PARENT=ROOT/'research/semantic_verification_20261106/dataset_v1'
sys.path.insert(0,str(ROOT))

def read(path):
    def unique(items):
        result={}
        for key,value in items:
            if key in result:raise ValueError('Duplicate review JSON key')
            result[key]=value
        return result
    return json.loads(path.read_text(encoding='utf-8'),object_pairs_hook=unique,
        parse_constant=lambda _:(_ for _ in ()).throw(ValueError('Non-finite review JSON')))
def raw(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')
def digest(value):return hashlib.sha256(raw(value)).hexdigest()
def file_hash(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def save(path,value):
    with path.open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
def load_module(path,name):
    spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

def parent_inputs():
    module=load_module(ROOT/'research/semantic_verification_20261106/audit_dataset.py','p21b_parent_audit')
    audit=module.audit(PARENT)
    if audit['offlineOnly'] is not True or audit['acceptedAsCompletionEvidence'] is not False:raise ValueError('Parent is not offline data')
    manifest=read(PARENT/'manifest.json');index=read(PARENT/'source_index.json');dimensions={};images={}
    for item in index:
        path=module.safe(ROOT,item['imagePath']);data=path.read_bytes()
        if hashlib.sha256(data).hexdigest()!=item['imageSha256']:raise ValueError('Source image changed')
        if data[:8]!=b'\x89PNG\r\n\x1a\n' or data[12:16]!=b'IHDR':raise ValueError('Expected original PNG image')
        width,height=struct.unpack('>II',data[16:24])
        if not 0<width<=4096 or not 0<height<=4096:raise ValueError('Image dimensions exceed the review scope')
        dimensions[item['rowId']]=dict(width=width,height=height);images[item['rowId']]=data
    return dict(audit=audit,manifest=manifest,labels=read(PARENT/'labels_pending.json'),
        target_spec=read(PARENT/'target_spec.json'),index=index,dimensions=dimensions,images=images,
        parent_package_sha256=file_hash(PARENT/'package.json'))

def draft_payload(inputs,criterion):
    draft=read(FOLDER/'assistant_review_draft.json');rows={row['rowId']:row for row in inputs['manifest']['rows']};annotations=[]
    for item in draft['rows']:
        if item['rowId'] not in rows or item['imageSha256']!=rows[item['rowId']]['imageSha256']:raise ValueError('Draft image provenance differs')
        for condition in item['conditions']:
            verdict=condition['suggestedVerdict'];reason=condition['reason']
            if condition['condition']=='required_region':
                verdict=condition.get('candidateOnlyAssessment','unknown')
                reason='用户本轮已确认区域标准；以下仍是助手看图建议，未作为人工标签批准。'+reason
            annotations.append(dict(rowId=item['rowId'],imageSha256=item['imageSha256'],condition=condition['condition'],
                verdict=verdict,reason=reason,evidenceSufficient=False,roi=None))
    return dict(schemaVersion='1.0',requestId='review-'+digest(dict(draft=file_hash(FOLDER/'assistant_review_draft.json'),
        parent=inputs['parent_package_sha256'],criterion=criterion))[:32],
        parentPackageSha256=inputs['parent_package_sha256'],parentTargetSpecHash=inputs['manifest']['targetSpecHash'],
        criterionSha256=digest(criterion),mode='draft',reviewer=dict(kind='assistant',id='Codex visual review',reviewedAt=None),
        reviewAcknowledged=False,annotations=annotations)

def workspace_data(inputs,criterion):
    from autms_runtime.semantic_dataset import validate_manifest
    draft=read(FOLDER/'assistant_review_draft.json');drafts={row['rowId']:row for row in draft['rows']}
    by_id={row['rowId']:row for row in inputs['manifest']['rows']};rows=[]
    for item in inputs['index']:
        row=by_id[item['rowId']];hint=drafts.get(item['rowId'])
        rows.append(dict(rowId=row['rowId'],imageSha256=row['imageSha256'],
            imageDataUrl='data:image/png;base64,'+base64.b64encode(inputs['images'][row['rowId']]).decode('ascii'),
            source=row['source'],role=row['role'],firstBatch=hint is not None,
            sourceLabel=row['source']['kind']+' / '+str(row['source']['runId']),
            hints=dict(identityScope=item['legacyIdentityHint']['scope'],assistantDraft=hint),**inputs['dimensions'][row['rowId']]))
    groups=validate_manifest(inputs['manifest'])['components']
    return dict(schemaVersion='1.0',parentPackageSha256=inputs['parent_package_sha256'],
        parentTargetSpecHash=inputs['manifest']['targetSpecHash'],criterionSha256=digest(criterion),criterion=criterion,
        conditions=[dict(id='target_identity',label='目标身份',help='与已确认施工路口的道路和邻楼布局相符；没认出不等于目标不存在。'),
            dict(id='required_region',label='必要区域',help=criterion['definition']),
            dict(id='image_quality',label='取证画质',help='画面是否足以核对当前身份与必要区域；目标未入画不等于低画质。')],
        rows=rows,referenceIds=[row['rowId'] for row in rows if row['role']=='reference'],
        groups=[dict(componentId=group['componentId'],rowIds=group['rowIds'],summary='同一完整采集组，空间/模板独立性仍待审核；不自动分配训练或测试') for group in groups])

def build(output):
    output=Path(output).resolve();output.relative_to(FOLDER)
    if output.exists():raise ValueError('Review workspace already exists; use a new folder')
    inputs=parent_inputs();criterion=read(FOLDER/'criterion.json');data=workspace_data(inputs,criterion)
    template=(FOLDER/'ui/review.html').read_text(encoding='utf-8')
    css=(FOLDER/'ui/review.css').read_text(encoding='utf-8');js=(FOLDER/'ui/review.js').read_text(encoding='utf-8')
    serialized=json.dumps(data,ensure_ascii=False,allow_nan=False).replace('<','\\u003c')
    template=template.replace('__REVIEW_DATA__',serialized)
    template=template.replace('__REVIEW_STYLE__',css).replace('__REVIEW_SCRIPT__',js)
    template=re.sub(r'<link\b[^>]*href=[\"\'](?:\./)?review\.css[\"\'][^>]*>',lambda _: '<style>'+css+'</style>',template)
    template=re.sub(r'<script\b[^>]*src=[\"\'](?:\./)?review\.js[\"\'][^>]*>\s*</script>',lambda _: '<script>'+js+'</script>',template)
    if '__REVIEW_' in template:raise ValueError('Review template has unresolved placeholders')
    output.mkdir()
    (output/'index.html').write_text(template,encoding='utf-8')
    save(output/'assistant_draft_payload.json',draft_payload(inputs,criterion))
    save(output/'build.json',dict(parentPackageSha256=inputs['parent_package_sha256'],criterionSha256=digest(criterion),
        htmlSha256=file_hash(output/'index.html'),rows=len(data['rows']),firstBatch=sum(row['firstBatch'] for row in data['rows']),
        embeddedOriginalImageBytes=sum(len(value) for value in inputs['images'].values()),
        uiSourceSha256={name:file_hash(FOLDER/'ui'/name) for name in ('review.html','review.css','review.js')},
        offlineOnly=True,networkRequestsRequired=0,acceptedAsCompletionEvidence=False))
    print(json.dumps(dict(workspace=str(output/'index.html'),rows=len(data['rows']),firstBatch=7,mode='offline_local_file')))

def import_review(payload_file,output_root):
    from autms_runtime.semantic_review import build_review_version
    payload_file=Path(payload_file)
    if payload_file.stat().st_size>1024*1024:raise ValueError('Review input exceeds 1 MiB')
    payload=read(payload_file);inputs=parent_inputs();criterion=read(FOLDER/'criterion.json')
    version=build_review_version(inputs['manifest'],inputs['labels'],inputs['target_spec'],inputs['dimensions'],payload,
        inputs['parent_package_sha256'],criterion,datetime.now(timezone.utc).isoformat())
    request_id=payload['requestId']
    if not re.fullmatch(r'review-[a-f0-9]{32}',request_id):raise ValueError('Invalid review request identity')
    output_root=Path(output_root).resolve();output_root.relative_to(FOLDER)
    if output_root==FOLDER:raise ValueError('Version root must be a distinct child directory')
    destination=output_root/('dataset-'+request_id[7:]);request_hash=digest(payload)
    if destination.exists():
        receipt=inspect_version(destination)
        if (receipt['requestSha256']!=request_hash or receipt['parentPackageSha256']!=inputs['parent_package_sha256'] or
            receipt.get('requestId')!=request_id or receipt.get('mode')!=payload['mode']):
            raise ValueError('Request identity reused for different review content')
        for key in ('manifest','labels','target_spec','partition_audit','label_audit','review_record'):
            if digest(read(destination/(key+'.json')))!=digest(version[key]):
                raise ValueError('Saved review differs from the current request and parent')
        for name in ('source_index.json','source_files.json'):
            if (destination/name).read_bytes()!=(PARENT/name).read_bytes():
                raise ValueError('Saved original-source index differs from its parent')
        return dict(path=str(destination),repeated=True,mode=payload['mode'])
    output_root.mkdir(parents=True,exist_ok=True)
    temporary=output_root/('.pending-'+uuid.uuid4().hex)
    temporary.mkdir()
    try:
        names={}
        for key,value in version.items():
            if key not in ('manifest','labels','target_spec','partition_audit','label_audit','review_record'):continue
            name=key+'.json';save(temporary/name,value);names[name]=file_hash(temporary/name)
        for name in ('source_index.json','source_files.json'):
            (temporary/name).write_bytes((PARENT/name).read_bytes());names[name]=file_hash(temporary/name)
        save(temporary/'version.json',dict(schemaVersion='1.0',requestId=request_id,requestSha256=request_hash,
            parentPackageSha256=inputs['parent_package_sha256'],mode=payload['mode'],files=names,
            offlineOnly=True,acceptedAsCompletionEvidence=False,calibrationEligible=False))
        if destination.exists():raise ValueError('Review version appeared concurrently; inspect before retrying')
        temporary.rename(destination)
    finally:
        if temporary.exists():
            # The temporary child is verified and contains only files written above.
            temporary.resolve().relative_to(output_root)
            for item in temporary.iterdir():
                if not item.is_file():raise ValueError('Unexpected temporary review entry')
                item.unlink()
            temporary.rmdir()
    return dict(path=str(destination),repeated=False,mode=payload['mode'])

def inspect_version(folder):
    folder=Path(folder).resolve();receipt=read(folder/'version.json')
    expected={'manifest.json','labels.json','target_spec.json','partition_audit.json','label_audit.json','review_record.json','source_index.json','source_files.json'}
    if (receipt.get('schemaVersion')!='1.0' or receipt.get('offlineOnly') is not True or
        receipt.get('acceptedAsCompletionEvidence') is not False or receipt.get('calibrationEligible') is not False or set(receipt.get('files',{}))!=expected):
        raise ValueError('Invalid review version receipt')
    for name,value in receipt['files'].items():
        path=folder/name
        if path.is_symlink() or getattr(path.lstat(),'st_file_attributes',0)&0x400 or file_hash(path)!=value:
            raise ValueError('Saved review version changed')
    return receipt

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    build_args=sub.add_parser('build');build_args.add_argument('--output',default=str(FOLDER/'workspace_v1'))
    imp=sub.add_parser('import');imp.add_argument('--payload',required=True);imp.add_argument('--output-root',default=str(FOLDER/'review_versions'))
    inspect=sub.add_parser('inspect');inspect.add_argument('folder')
    args=parser.parse_args()
    if args.command=='build':build(args.output)
    elif args.command=='import':print(json.dumps(import_review(args.payload,args.output_root)))
    else:print(json.dumps(inspect_version(args.folder)))
