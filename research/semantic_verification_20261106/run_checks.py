"""Run affected offline tests, recording versions and source hashes."""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
OUT=FOLDER/'checks_final';OUT.mkdir(exist_ok=True)
paths=['autms_runtime/semantic_dataset.py','tests/test_semantic_dataset.py',
       'autms_runtime/dataset.py','tests/test_perception_geometry.py']
before={path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest() for path in paths}
code="import sys,unittest; import autms_runtime.executor_server; s=unittest.defaultTestLoader.discover('tests',pattern='test_semantic_dataset.py'); s.addTests(unittest.defaultTestLoader.discover('tests',pattern='test_perception_geometry.py')); r=unittest.TextTestRunner(verbosity=2).run(s); sys.exit(not r.wasSuccessful())"
checks=[]
for name,python in [('python311',sys.executable),('native38','E:/anaconda/envs/airsim_drl/python.exe')]:
    with (OUT/(name+'.log')).open('wb') as stream:
        result=subprocess.run([python,'-c',code],cwd=str(ROOT),stdout=stream,stderr=subprocess.STDOUT,timeout=60)
    import re
    log=(OUT/(name+'.log')).read_text(encoding='utf-8',errors='replace')
    count=re.search(r'Ran (\d+) tests?',log)
    checks.append(dict(name=name,interpreter=python,passed=result.returncode==0,exitCode=result.returncode,
                       testsRun=int(count.group(1)) if count else None))
    if result.returncode:break
record=dict(recordedAt=datetime.now(timezone.utc).isoformat(),checks=checks,
    passed=all(item['passed'] for item in checks) and len(checks)==2,
    sourceUnchanged=all(hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==sha for path,sha in before.items()),
    sourceSha256=before,scope='New offline protocol plus existing feature-export/geometry regression; synthetic and temporary stores only, no P2.0 stage replay')
(OUT/'checks.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
print(json.dumps(record['checks']))
raise SystemExit(not(record['passed'] and record['sourceUnchanged']))
