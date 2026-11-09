"""Record final checks and retain the genuine privileged test complement."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2]
commands=[('python_regression',[sys.executable,'-m','unittest','discover','-s','tests','-p','test_*.py','-q']),
    ('native_new_modules',[r'E:/anaconda/envs/airsim_drl/python.exe','-m','unittest','discover','-s','tests','-p','test_vertical*.py','-q']),
    ('native_context',[r'E:/anaconda/envs/airsim_drl/python.exe','-m','unittest','discover','-s','tests','-p','test_preflight_context.py','-q']),
    ('native_compile',[r'E:/anaconda/envs/airsim_drl/python.exe','-m','compileall','-q','autms_runtime','scripts/demo_launcher.py'])]
checks=[]
for name,command in commands:
    value=subprocess.run(command,cwd=str(ROOT),capture_output=True,timeout=180)
    (FOLDER/(name+'.log')).write_bytes(value.stdout+value.stderr)
    checks.append(dict(name=name,exitCode=value.returncode,passed=value.returncode==0))
permission=json.loads((FOLDER.parent/'validation_p1_9_20261028/windows_symlink_permission/result.json').read_text(encoding='utf-8'))
same=all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==sha for name,sha in permission['sourceSha256'].items())
checks.append(dict(name='original_symlink_privileged_complement',passed=permission['passed'] is True and not permission['skipped'] and same))
(FOLDER/'checks.json').write_text(json.dumps(dict(passed=all(v['passed'] for v in checks),checks=checks),indent=2),encoding='utf-8')
print(json.dumps(checks))
if not all(v['passed'] for v in checks):raise SystemExit(1)
