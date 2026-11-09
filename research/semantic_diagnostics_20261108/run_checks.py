"""Bounded semantic-workflow regression; no flight, model service or training."""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
OUT=FOLDER/'validation';OUT.mkdir(exist_ok=True)
paths=list((ROOT/'autms_runtime').glob('semantic*.py'))+list((ROOT/'tests').glob('test_semantic*.py'))+[FOLDER/'pipeline.py',FOLDER/'orb_baseline.py']
hashes={path.relative_to(ROOT).as_posix():hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(paths)}
code="import unittest,sys; s=unittest.defaultTestLoader.discover('tests',pattern='test_semantic*.py'); r=unittest.TextTestRunner(verbosity=2).run(s); sys.exit(not r.wasSuccessful())"
checks=[]
for name,python in [('python311',sys.executable),('native38','E:/anaconda/envs/airsim_drl/python.exe')]:
    with (OUT/(name+'.log')).open('wb') as stream:
        result=subprocess.run([python,'-c',code],cwd=str(ROOT),stdout=stream,stderr=subprocess.STDOUT,timeout=60)
    log=(OUT/(name+'.log')).read_text(encoding='utf-8',errors='replace');count=re.search(r'Ran (\d+) tests?',log)
    checks.append(dict(name=name,interpreter=python,exitCode=result.returncode,passed=result.returncode==0,testsRun=int(count.group(1)) if count else None))
record=dict(recordedAt=datetime.now(timezone.utc).isoformat(),passed=all(item['passed'] for item in checks),checks=checks,
    sourceUnchanged=all(hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==sha for path,sha in hashes.items()),sourceSha256=hashes,
    scope='Pure grouping and diagnostic validation plus all existing semantic-data/review storage tests; synthetic inputs and temporary stores only')
(OUT/'checks.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
print(json.dumps(dict(passed=record['passed'],checks=checks)))
raise SystemExit(not(record['passed'] and record['sourceUnchanged']))
