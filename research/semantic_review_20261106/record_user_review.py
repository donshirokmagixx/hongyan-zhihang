"""Record the user's explicit seven-image review as a new offline human version."""
from collections import Counter
from datetime import datetime,timezone
import html
import importlib.util
import json
from pathlib import Path
import re

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
OUT=FOLDER/'human_review_20261108'
spec=importlib.util.spec_from_file_location('p21_user_review_workspace',FOLDER/'workspace.py')
workspace=importlib.util.module_from_spec(spec);spec.loader.exec_module(workspace)

STATEMENT='你现在打开的是手机浏览器模式我根本看不全，而且这些图片我审核过了，除了第3张只要周围大楼的侧面照片之外其他都符合要求，这个审核环节直接过掉'
THIRD='obs-53ff2eb7bc934b4db115c2d95d0cc651'

def read(path):return workspace.read(path)
def tree(path):return {item.relative_to(path).as_posix():workspace.file_hash(item) for item in path.rglob('*') if item.is_file()}
def save(path,value):workspace.save(path,value)

inputs=workspace.parent_inputs();criterion=read(FOLDER/'criterion.json')
page=(FOLDER/'workspace_v2/index.html').read_text(encoding='utf-8')
data=json.loads(re.search(r'<script id="review-data" type="application/json">(.*?)</script>',page,re.S).group(1))
rows=[row for row in data['rows'] if row['firstBatch']]
assert len(rows)==7 and rows[2]['rowId']==THIRD
assert inputs['parent_package_sha256']==data['parentPackageSha256']
mapping=[dict(number=i+1,rowId=row['rowId'],imageSha256=row['imageSha256'],role=row['role'],
    width=row['width'],height=row['height'],overall='insufficient' if i==2 else 'meets_requirements') for i,row in enumerate(rows)]
key=workspace.digest(dict(statement=STATEMENT,mapping=mapping,criterion=criterion,parent=data['parentPackageSha256']))
OUT.mkdir(exist_ok=True)
payload_path=OUT/'human_review_payload.json'
before_parent=tree(workspace.PARENT)
if not payload_path.exists():
    now=datetime.now(timezone.utc).isoformat();annotations=[]
    for i,row in enumerate(rows):
        if i==2:
            annotations.append(dict(rowId=row['rowId'],imageSha256=row['imageSha256'],condition='required_region',
                verdict='violated',reason='用户明确指出第3张只有周围大楼侧面，并将其排除于符合要求的照片；未拍到约定路口取证区域。',
                evidenceSufficient=True,roi=None))
            continue
        reasons={
            'target_identity':'根据用户已逐图审核、除第3张外均符合要求的明确确认，代录本图目标身份有支持；不额外编写具体视觉事实。',
            'required_region':'用户确认本图符合已定道路汇合核心、最近斑马线和相邻路缘可辨的要求；整图矩形是代录核对覆盖，非用户手工框选。',
            'image_quality':'根据用户对本图符合既定审核要求的明确确认，记录画面足以完成当前取证判断。'}
        for condition,reason in reasons.items():
            annotations.append(dict(rowId=row['rowId'],imageSha256=row['imageSha256'],condition=condition,
                verdict='satisfied',reason=reason,evidenceSufficient=True,
                roi=[0,0,row['width'],row['height']] if condition=='required_region' else None))
    payload=dict(schemaVersion='1.0',requestId='review-'+key[:32],parentPackageSha256=data['parentPackageSha256'],
        parentTargetSpecHash=data['parentTargetSpecHash'],criterionSha256=data['criterionSha256'],mode='human_review',
        reviewer=dict(kind='human',id='project-user-via-conversation',reviewedAt=now),
        reviewAcknowledged=True,annotations=annotations)
    save(OUT/'user_confirmation.json',dict(schemaVersion='1.0',confirmationSha256=key,recordedAt=now,
        source='User explicitly declared completed review in this conversation',userStatement=STATEMENT,
        displayOrderSource='workspace_v2 embedded review-data, firstBatch rows in displayed order',mapping=mapping,
        roiScope='Full-image verification coverage transcribed from accepted images; not a claim of manually drawn boxes',
        timeScope='reviewedAt is the time of recording the current declaration; individual viewing times were not provided',
        thirdImageUnspecifiedConditions='Identity and task-quality remain pending/unknown; target absence in frame does not imply blur or nonexistence',
        existingReviewFilesOverwritten=False,modelCalibrationApproved=False))
    save(payload_path,payload)
else:
    assert read(OUT/'user_confirmation.json')['confirmationSha256']==key
    payload=read(payload_path)
first=workspace.import_review(payload_path,FOLDER/'review_versions');folder=Path(first['path'])
before=tree(folder);second=workspace.import_review(payload_path,FOLDER/'review_versions')
assert second['repeated'] and before==tree(folder) and before_parent==tree(workspace.PARENT)
labels=read(folder/'labels.json');audit=read(folder/'label_audit.json');manifest=read(folder/'manifest.json')
counts=Counter(value['state'] for value in audit['labels'])
assert counts=={'satisfied':18,'violated':1,'unknown':203}
assert sum(label['reviewStatus']=='approved' for label in labels)==19
assert manifest['rows']==inputs['manifest']['rows']
third=[label for label in audit['labels'] if label['rowId']==THIRD]
assert {label['condition']:label['state'] for label in third}==dict(target_identity='unknown',required_region='violated',image_quality='unknown')
report=dict(passed=True,dateAsiaShanghai='2026-11-08',source='Actual user review declaration, transcribed without requiring repeated form entry',
    firstImport=first,repeatedImport=second,versionFilesSha256=before,parentUnchanged=True,
    reviewedImages=7,imagesMeetingRequirements=6,insufficientImageNumber=3,insufficientImageId=THIRD,
    approvedConditionLabels=19,effectiveConditionCounts=dict(counts),thirdImageConditions={label['condition']:label['state'] for label in third},
    roiTranscription='Whole-image verification scope only',partitionsUnchanged=True,oldTaskResultsChanged=False,
    calibrated=False,runtimeEvidenceProduced=False,newFlight=False,newCapture=False)
report_path=OUT/'review_record_checks.json'
if not report_path.exists():save(report_path,report)

cards=[]
for i,row in enumerate(rows):
    state='取证不满足' if i==2 else '符合已定要求'
    detail='仅大楼侧面；未覆盖路口区域。身份与目标取证画质保留未知。' if i==2 else '按你的逐图审核确认登记，后续无需重复审核本批。'
    cards.append('<article><h2>第'+str(i+1)+'张 · '+state+'</h2><img alt="第'+str(i+1)+'张原图" src="'+row['imageDataUrl']+'"><p>'+detail+'</p></article>')
summary='''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
<title>AUTMS 首批审核结果 · 桌面</title><style>body{margin:0;background:#101416;color:#e8eef2;font:16px/1.7 'Microsoft YaHei',sans-serif}main{max-width:1400px;margin:auto;padding:32px}h1{margin:0;font-size:28px}header{border-bottom:1px solid #36414a;padding-bottom:20px}header strong{color:#b8d8ed}.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:24px;margin-top:24px}article{padding:16px 0;border-top:1px solid #36414a}article h2{font-size:18px}img{width:100%;aspect-ratio:16/9;object-fit:contain;background:#090b0c}p{color:#bdc9d0}blockquote{margin:12px 0;padding-left:16px;border-left:2px solid #6d9cbd}@media(max-width:1000px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}</style></head><body><main><header><h1>首批图片审核已登记</h1><p><strong>6张符合要求，第3张取证不足。</strong>本批无需再填表或重新导出。</p><p>必要区域：道路汇合核心、最近斑马线及相邻路缘结构清楚可辨。</p><p>这是你的人工审核记录；旧图片、任务和分组保持，新版本独立保存。模型校准继续在后续数据与实验中完成。</p></header><section class="grid">'''+''.join(cards)+'''</section></main></body></html>'''
summary_path=OUT/'review_summary.html'
if not summary_path.exists():summary_path.write_text(summary,encoding='utf-8')
print(json.dumps(dict(passed=True,reviewedImages=7,acceptedImages=6,insufficientImage=3,
    approvedLabels=19,effectiveCounts=dict(counts),version=str(folder),summary=str(summary_path)),ensure_ascii=False))
