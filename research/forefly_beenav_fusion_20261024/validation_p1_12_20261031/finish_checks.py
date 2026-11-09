"""Use the completed ordinary suite once, then run native checks serially."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2]
ordinary=json.loads((FOLDER/'diagnostic_full_result.json').read_text(encoding='utf-8'))
assert ordinary['passed'] is True
files=sorted((ROOT/'autms_runtime').glob('*.py'))+sorted((ROOT/'tests').glob('test_*.py'))
before={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
(FOLDER/'implementation_manifest.json').write_text(json.dumps(before,indent=2),encoding='utf-8')
checks=[dict(name='python_regression',passed=True,testsRun=ordinary['testsRun'],skipped=ordinary['skipped'],log='diagnostic_full.log')]
native='E:/anaconda/envs/airsim_drl/python.exe'
for name,command in [('native_selected',[native,'-u',str(FOLDER/'native_suite.py')]),
                     ('native_compile',[native,'-m','compileall','-q','autms_runtime','scripts/demo_launcher.py'])]:
    with (FOLDER/(name+'_final.log')).open('wb') as stream:
        try:
            result=subprocess.run(command,cwd=str(ROOT),stdout=stream,stderr=subprocess.STDOUT,timeout=600)
            item=dict(name=name,passed=result.returncode==0,exitCode=result.returncode)
        except subprocess.TimeoutExpired:item=dict(name=name,passed=False,timedOut=True)
    checks.append(item)
    (FOLDER/'final_checks.json').write_text(json.dumps(dict(passed=all(c['passed'] for c in checks),checks=checks),indent=2),encoding='utf-8')
    print(json.dumps(item),flush=True)
    if not item['passed']:raise SystemExit(1)
permission=json.loads((FOLDER.parent/'validation_p1_9_20261028/windows_symlink_permission/result.json').read_text(encoding='utf-8'))
checks.append(dict(name='original_windows_permission_case',passed=permission['passed'] is True and not permission['skipped'] and
    all(hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==sha for path,sha in permission['sourceSha256'].items())))
checks.append(dict(name='implementation_unchanged_during_native_checks',passed=all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==sha for p,sha in before.items())))
(FOLDER/'final_checks.json').write_text(json.dumps(dict(passed=all(c['passed'] for c in checks),checks=checks),indent=2),encoding='utf-8')
raise SystemExit(not all(c['passed'] for c in checks))
