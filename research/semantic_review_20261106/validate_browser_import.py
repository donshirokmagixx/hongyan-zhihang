"""Import the browser's real assistant-only export; never fabricate human labels."""
import importlib.util
import json
from pathlib import Path

FOLDER=Path(__file__).resolve().parent;OUT=FOLDER/'validation_20261108'
spec=importlib.util.spec_from_file_location('p21b_browser_workspace',FOLDER/'workspace.py')
workspace=importlib.util.module_from_spec(spec);spec.loader.exec_module(workspace)
def read(path):return json.loads(path.read_text(encoding='utf-8'))
payload_path=OUT/'draft_export.json';payload=read(payload_path)
assert payload['mode']=='draft' and payload['reviewer']['kind']=='assistant' and payload['reviewAcknowledged'] is False
first=workspace.import_review(payload_path,FOLDER/'review_versions')
path=Path(first['path']);before={file.name:workspace.file_hash(file) for file in path.iterdir() if file.is_file()}
second=workspace.import_review(payload_path,FOLDER/'review_versions')
assert second['repeated'] and before=={file.name:workspace.file_hash(file) for file in path.iterdir() if file.is_file()}
labels=read(path/'labels.json');truth=read(path/'label_audit.json')
assert len(labels)==222 and all(label['reviewStatus']=='pending' for label in labels)
assert all(label['state']=='unknown' for label in truth['labels'])
result=dict(passed=True,source='Actual browser draft export',requestId=payload['requestId'],
    importResult=first,repeatedResult=second,annotations=len(payload['annotations']),labels=222,
    allEffectiveUnknown=True,realHumanApprovals=0,versionFilesSha256=before,sourceExportSha256=workspace.file_hash(payload_path))
(OUT/'browser_import_checks.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(dict(passed=True,annotations=len(payload['annotations']),labels=222,repeatedUnchanged=True)))
