"""Bounded offline regression on the review workflow and its data protocol."""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
OUT=FOLDER/'validation_20261108';OUT.mkdir(exist_ok=True)
paths=['autms_runtime/semantic_dataset.py','autms_runtime/semantic_review.py',
       'tests/test_semantic_dataset.py','tests/test_semantic_review.py','tests/test_semantic_review_workspace.py',
       'research/semantic_review_20261106/workspace.py']
hashes={key:hashlib.sha256((ROOT/key).read_bytes()).hexdigest() for key in paths}
code="import unittest,sys; s=unittest.defaultTestLoader.discover('tests',pattern='test_semantic*.py'); r=unittest.TextTestRunner(verbosity=2).run(s); sys.exit(not r.wasSuccessful())"
checks=[]
for name,python in [('python311',sys.executable),('native38','E:/anaconda/envs/airsim_drl/python.exe')]:
    with (OUT/(name+'.log')).open('wb') as log:
        result=subprocess.run([python,'-c',code],cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT,timeout=60)
    value=(OUT/(name+'.log')).read_text(encoding='utf-8',errors='replace');count=re.search(r'Ran (\d+) tests?',value)
    checks.append(dict(environment=name,interpreter=python,passed=result.returncode==0,
        testsRun=int(count.group(1)) if count else None,exitCode=result.returncode))
with (OUT/'javascript.log').open('wb') as log:
    js=subprocess.run(['node','--check',str(FOLDER/'ui/review.js')],cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT,timeout=30)
record=dict(passed=all(item['passed'] for item in checks) and js.returncode==0,
    recordedAt=datetime.now(timezone.utc).isoformat(),checks=checks,javascriptSyntaxPassed=js.returncode==0,
    sourceSha256=hashes,sourceUnchanged=all(hashlib.sha256((ROOT/key).read_bytes()).hexdigest()==value for key,value in hashes.items()),
    scope='Pure semantic data/review and disposable version storage; no flight, capture, model or original label mutation')
(OUT/'checks.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
print(json.dumps(dict(passed=record['passed'],checks=checks,javascriptSyntaxPassed=record['javascriptSyntaxPassed'])))
raise SystemExit(not(record['passed'] and record['sourceUnchanged']))
