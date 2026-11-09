"""Run outside maintenance; preserve exact logs and permission-case provenance."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

INITIAL=Path(__file__).resolve().parent;ROOT=INITIAL.parents[2]
FOLDER=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else INITIAL
FOLDER.mkdir(parents=True,exist_ok=True)
assert not (ROOT/'research/mainline_20261020/runtime_data/maintenance.json').exists()
native='E:/anaconda/envs/airsim_drl/python.exe'
native_tests="import autms_runtime.executor_server; import unittest; suite=unittest.TestSuite(); loader=unittest.TestLoader(); [suite.addTests(loader.discover('tests',pattern=p)) for p in ('test_base_admission.py','test_vertical*.py','test_trial*.py','test_ground*.py','test_horizontal*.py','test_motion*.py','test_observation*.py','test_scene_retirement.py')]; result=unittest.TextTestRunner(verbosity=1).run(suite); raise SystemExit(not result.wasSuccessful())"
commands=[('python_regression',[sys.executable,'-m','unittest','discover','-s','tests','-p','test_*.py','-q']),
    ('native_vertical',[native,'-c',native_tests]),
    ('native_compile',[native,'-m','compileall','-q','autms_runtime','scripts/demo_launcher.py'])]
checks=[]
for name,command in commands:
    result=subprocess.run(command,cwd=str(ROOT),capture_output=True,timeout=210)
    (FOLDER/(name+'.log')).write_bytes(result.stdout+result.stderr)
    checks.append(dict(name=name,passed=result.returncode==0,exitCode=result.returncode))
permission=json.loads((INITIAL.parent/'validation_p1_9_20261028/windows_symlink_permission/result.json').read_text(encoding='utf-8'))
checks.append(dict(name='original_windows_permission_case',passed=permission['passed'] is True and not permission['skipped'] and
    all(hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==sha for path,sha in permission['sourceSha256'].items())))
(FOLDER/'checks.json').write_text(json.dumps(dict(passed=all(v['passed'] for v in checks),checks=checks),indent=2),encoding='utf-8')
print(json.dumps(checks))
if not all(v['passed'] for v in checks):raise SystemExit(1)
