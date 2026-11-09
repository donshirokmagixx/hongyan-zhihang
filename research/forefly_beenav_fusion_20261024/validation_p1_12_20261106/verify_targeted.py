"""Recheck the affected task/admission paths, without repeating unrelated suites."""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2]
runner=FOLDER.parent/'validation_p1_12_20261031/post_live_checks.py'
paths=sorted((ROOT/'autms_runtime').glob('*.py'))+sorted((ROOT/'tests').glob('test_*.py'))
before={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
results=[]
native_only='--native-only' in sys.argv[1:]
suffix='_recheck' if native_only else ''
environments=[('native38','E:/anaconda/envs/airsim_drl/python.exe')] if native_only else [('python311',sys.executable),('native38','E:/anaconda/envs/airsim_drl/python.exe')]
for name,python in environments:
    result=subprocess.run([python,str(runner)],cwd=str(ROOT),capture_output=True,timeout=100,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    raw=result.stdout+result.stderr
    (FOLDER/(name+'_targeted'+suffix+'.log')).write_bytes(raw)
    count=re.search(rb'Ran (\d+) tests',raw)
    results.append(dict(environment=name,passed=result.returncode==0,exitCode=result.returncode,
                        testsRun=int(count.group(1)) if count else None))
permission=json.loads((FOLDER.parent/'validation_p1_9_20261028/windows_symlink_permission/result.json').read_text(encoding='utf-8'))
permission_matches=all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==sha for p,sha in permission['sourceSha256'].items())
unchanged=all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==sha for p,sha in before.items())
record=dict(recordedAt=datetime.now(timezone.utc).isoformat(),scope='affected task, HTTP, admission, observation and recovery paths; fake SDK and temporary directories only',
            passed=all(v['passed'] for v in results) and unchanged and permission_matches,checks=results,
            sourceUnchangedDuringChecks=unchanged,originalPermissionCaseSourceStillMatches=permission_matches,
            permissionCaseRerunToday=False,sourceSha256=before)
(FOLDER/('targeted_checks'+suffix+'.json')).write_text(json.dumps(record,indent=2),encoding='utf-8')
print(json.dumps({k:record[k] for k in ('passed','checks','sourceUnchangedDuringChecks','originalPermissionCaseSourceStillMatches')}))
raise SystemExit(not record['passed'])
