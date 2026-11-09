"""Final-source checks, streaming logs retained even if a subprocess times out."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

FOLDER=Path(__file__).resolve().parent
ROOT=FOLDER.parents[2]
OUTPUT=FOLDER/'checks_final_0416'
OUTPUT.mkdir(exist_ok=True)
assert not (ROOT/'research/mainline_20261020/runtime_data/maintenance.json').exists()
native='E:/anaconda/envs/airsim_drl/python.exe'
commands=[('python_regression',[sys.executable,'-m','unittest','discover','-s','tests','-p','test_*.py','-q']),
          ('native_selected',[native,'-u',str(FOLDER/'native_suite.py')]),
          ('native_compile',[native,'-m','compileall','-q','autms_runtime','scripts/demo_launcher.py'])]
checks=[]
for name,command in commands:
    with (OUTPUT/(name+'.log')).open('wb') as log:
        try:
            result=subprocess.run(command,cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT,timeout=240)
            check=dict(name=name,passed=result.returncode==0,exitCode=result.returncode)
        except subprocess.TimeoutExpired:
            check=dict(name=name,passed=False,timedOut=True)
    checks.append(check)
    (OUTPUT/'checks.json').write_text(json.dumps(dict(passed=all(c['passed'] for c in checks),checks=checks),indent=2),encoding='utf-8')
    print(json.dumps(check),flush=True)
    if not check['passed']:raise SystemExit(1)
permission=json.loads((FOLDER.parent/'validation_p1_9_20261028/windows_symlink_permission/result.json').read_text(encoding='utf-8'))
checks.append(dict(name='original_windows_permission_case',passed=permission['passed'] is True and not permission['skipped'] and
    all(hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==sha for path,sha in permission['sourceSha256'].items())))
(OUTPUT/'checks.json').write_text(json.dumps(dict(passed=all(c['passed'] for c in checks),checks=checks),indent=2),encoding='utf-8')
raise SystemExit(not all(c['passed'] for c in checks))
