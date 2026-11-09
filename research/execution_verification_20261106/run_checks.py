"""Final-source regression, logs and interpreter identity retained."""
import datetime
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
OUTPUT=FOLDER/'checks';OUTPUT.mkdir(exist_ok=True)
assert not (ROOT/'research/mainline_20261020/runtime_data/maintenance.json').exists()

def sources():
    paths=list((ROOT/'autms_runtime').glob('*.py'))+list((ROOT/'tests').glob('test_*.py'))+[ROOT/'scripts/demo_launcher.py']
    return {p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}

before=sources();checks=[]
commands=[('python_regression',[sys.executable,'-u','-m','unittest','discover','-s','tests','-p','test_*.py','-q']),
          ('native_selected',['E:/anaconda/envs/airsim_drl/python.exe','-u',str(FOLDER/'native_suite.py')]),
          ('native_compile',['E:/anaconda/envs/airsim_drl/python.exe','-m','compileall','-q','autms_runtime','scripts/demo_launcher.py'])]
for name,command in commands:
    started=datetime.datetime.now(datetime.timezone.utc).isoformat()
    path=OUTPUT/(name+'.log')
    with path.open('wb') as log:
        try:
            result=subprocess.run(command,cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT,timeout=360)
            check=dict(name=name,passed=result.returncode==0,exitCode=result.returncode)
        except subprocess.TimeoutExpired:check=dict(name=name,passed=False,timedOut=True)
    raw=path.read_text(encoding='utf-8',errors='replace')
    counts=re.findall(r'Ran (\d+) tests?',raw)
    check.update(startedAt=started,finishedAt=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                 interpreter=command[0],testsRun=int(counts[-1]) if counts else None,
                 skipped=int(re.search(r'skipped=(\d+)',raw).group(1)) if re.search(r'skipped=(\d+)',raw) else 0)
    checks.append(check)
    record=dict(recordedAt=check['finishedAt'],passed=all(c['passed'] for c in checks),checks=checks,
                sourceUnchangedDuringChecks=before==sources(),sourceSha256=before,
                scope='Temporary test stores and fake SDK only; no new live flight, sensor or model requests')
    (OUTPUT/'checks.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
    print(json.dumps(check),flush=True)
    if not check['passed']:raise SystemExit(1)
if before!=sources():raise SystemExit('Sources changed during final regression')
