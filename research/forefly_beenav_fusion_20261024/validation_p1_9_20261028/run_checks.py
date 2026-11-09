"""Repeatable final checks, excluding the live scene from unit test inputs."""
import json
from pathlib import Path
import subprocess
import sys

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2]
NATIVE='E:/anaconda/envs/airsim_drl/python.exe'
commands=[('python_regression',[sys.executable,'-m','unittest','discover','-s','tests','-p','test_*.py','-q'],0),
    ('native_compile',[NATIVE,'-m','compileall','-q','autms_runtime','scripts/demo_launcher.py'],0),
    ('launcher_reject_nonresearch',[NATIVE,'scripts/demo_launcher.py','--vehicle-envelope'],2),
    ('launcher_reject_check_only',[NATIVE,'scripts/demo_launcher.py','--research','--check-only','--vehicle-envelope'],2)]
results=[]
for name,command,expected in commands:
    result=subprocess.run(command,cwd=str(ROOT),capture_output=True,timeout=180)
    (FOLDER/(name+'.log')).write_bytes(result.stdout+result.stderr)
    results.append(dict(name=name,exitCode=result.returncode,expectedExitCode=expected,passed=result.returncode==expected))
(FOLDER/'checks.json').write_text(json.dumps(dict(passed=all(v['passed'] for v in results),results=results),indent=2),encoding='utf-8')
print(json.dumps(results))
if not all(v['passed'] for v in results):raise SystemExit(1)
