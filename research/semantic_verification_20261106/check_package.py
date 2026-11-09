"""Exercise real-package integrity rejection in disposable copies, without services."""
import copy
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile

FOLDER=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('p21_package_audit',FOLDER/'audit_dataset.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
DATA=FOLDER/'dataset_v1'
def read(path):return json.loads(path.read_text(encoding='utf-8'))
def write(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
def rehash(folder,name):
    import hashlib
    package=read(folder/'package.json');package['files'][name]=hashlib.sha256((folder/name).read_bytes()).hexdigest();write(folder/'package.json',package)

checks={}
actual=module.audit(DATA)
checks['real_74_rows_all_222_conditions_unknown']=actual['rows']==74 and actual['labelStates']=={'unknown':222}
checks['no_calibration_thresholds_or_fake_zero_error']=actual['calibration']['thresholds'] is None and actual['formalEvaluation']['falseAcceptRate'] is None
checks['no_random_train_or_test_split']=actual['splits']=={'unassigned':71,'reference':3}
checks['offline_no_actions']=actual['offlineOnly'] is True and actual['acceptedAsCompletionEvidence'] is False and not any(actual[key] for key in ('sensorRequests','modelRequests','trainingRuns','executionRequests'))

def corrupt_label(folder):
    path=folder/'labels_pending.json';value=read(path);value[0]['verdict']='satisfied';write(path,value)
def corrupt_source_digest(folder):
    path=folder/'source_files.json';value=read(path);value[next(iter(value))]['sha256']='0'*64;write(path,value);rehash(folder,path.name)
def corrupt_index(folder):
    path=folder/'source_index.json';value=read(path);value[0]['imageSha256']='0'*64;write(path,value);rehash(folder,path.name)
def escape_path(folder):
    path=folder/'source_files.json';value=read(path);entry=value.pop(next(iter(value)));value['../outside.png']=entry;write(path,value);rehash(folder,path.name)
def change_partition(folder):
    path=folder/'manifest.json';value=read(path);value['rows'][0]['split']='test';write(path,value);rehash(folder,path.name)
def swap_metadata(folder):
    path=folder/'source_index.json';value=read(path)
    other=next(item for item in value if item['sourceObservation']['runId']!=value[0]['sourceObservation']['runId'])
    value[0]['metadataPath']=other['metadataPath'];value[0]['metadataSha256']=other['metadataSha256']
    write(path,value);rehash(folder,path.name)

for name,mutate in [('changed_label_bytes',corrupt_label),('wrong_original_hash_even_with_new_package_digest',corrupt_source_digest),
                    ('cross_image_source_index',corrupt_index),('path_escape',escape_path),('unreviewed_test_assignment',change_partition),
                    ('valid_metadata_from_different_run',swap_metadata)]:
    with tempfile.TemporaryDirectory() as directory:
        folder=Path(directory)/'copy';shutil.copytree(DATA,folder);mutate(folder)
        try:module.audit(folder)
        except (ValueError,OSError):checks[name]=True
        else:checks[name]=False
assert all(checks.values()),checks
result=dict(passed=True,checks=checks,scope='Real package read-only plus disposable corrupted copies; no source file mutation or service calls')
write(FOLDER/'package_checks.json',result)
print(json.dumps(dict(passed=True,checks=len(checks))))
