"""Final regression plus the separately completed Windows-privilege case."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2]
commands=[('python_regression',[sys.executable,'-m','unittest','discover','-s','tests','-p','test_*.py','-q']),
    ('native_liftoff',[r'E:/anaconda/envs/airsim_drl/python.exe','-m','unittest','discover','-s','tests','-p','test_liftoff*.py','-q']),
    ('native_compile',[r'E:/anaconda/envs/airsim_drl/python.exe','-m','compileall','-q','autms_runtime','scripts/verify_windows_symlink.py'])]
checks=[]
for name,command in commands:
    result=subprocess.run(command,cwd=str(ROOT),capture_output=True,timeout=180)
    (FOLDER/(name+'.log')).write_bytes(result.stdout+result.stderr)
    checks.append(dict(name=name,exitCode=result.returncode,passed=result.returncode==0))
permission=json.loads((FOLDER.parent/'validation_p1_9_20261028/windows_symlink_permission/result.json').read_text(encoding='utf-8'))
same_sources=all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==value for name,value in permission['sourceSha256'].items())
checks.append(dict(name='original_real_file_symlink_privileged_complement',passed=permission['passed'] is True and not permission['skipped'] and same_sources,
    note='Separate exact original-case run, with unchanged source hashes; normal token still lacks the Windows privilege.'))
(FOLDER/'checks.json').write_text(json.dumps(dict(passed=all(v['passed'] for v in checks),checks=checks),indent=2),encoding='utf-8')
print(json.dumps(checks))
if not all(v['passed'] for v in checks):raise SystemExit(1)
