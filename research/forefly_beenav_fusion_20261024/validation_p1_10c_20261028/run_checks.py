import hashlib
import json
from pathlib import Path
import subprocess
import sys
FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2]
assert not (ROOT/'research/mainline_20261020/runtime_data/maintenance.json').exists(),'Run regression outside live maintenance'
commands=[('python_regression',[sys.executable,'-m','unittest','discover','-s','tests','-p','test_*.py','-q']),
    ('native_collision',[r'E:/anaconda/envs/airsim_drl/python.exe','-m','unittest','discover','-s','tests','-p','test_collision_probe*.py','-q']),
    ('native_geometry',[r'E:/anaconda/envs/airsim_drl/python.exe','-m','unittest','discover','-s','tests','-p','test_attribution_geometry.py','-q']),
    ('native_compile',[r'E:/anaconda/envs/airsim_drl/python.exe','-m','compileall','-q','autms_runtime','scripts/demo_launcher.py'])]
checks=[]
for name,command in commands:
    result=subprocess.run(command,cwd=str(ROOT),capture_output=True,timeout=180)
    (FOLDER/(name+'.log')).write_bytes(result.stdout+result.stderr)
    checks.append(dict(name=name,passed=result.returncode==0,exitCode=result.returncode))
permission=json.loads((FOLDER.parent/'validation_p1_9_20261028/windows_symlink_permission/result.json').read_text(encoding='utf-8'))
checks.append(dict(name='original_windows_permission_case',passed=permission['passed'] is True and not permission['skipped'] and
    all(hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==sha for path,sha in permission['sourceSha256'].items())))
(FOLDER/'checks.json').write_text(json.dumps(dict(passed=all(v['passed'] for v in checks),checks=checks),indent=2),encoding='utf-8')
print(json.dumps(checks))
if not all(v['passed'] for v in checks):raise SystemExit(1)
