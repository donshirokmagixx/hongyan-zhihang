"""One-shot check of the exact previously skipped test; no service or RPC calls.

Run once with Windows administrator consent. The original test creates and
cleans a disposable miniature deployment and an actual file symbolic link.
No Windows settings or permission policies are modified. A skip is NOT a pass.
"""
from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
OUTPUT=ROOT/'research/forefly_beenav_fusion_20261024/validation_p1_9_20261028/windows_symlink_permission'


def main():
    OUTPUT.mkdir(parents=True,exist_ok=True)
    test_path=ROOT/'tests/test_deployment_fingerprint.py'
    spec=importlib.util.spec_from_file_location('deployment_permission_test',test_path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    name='test_symlink_escape_never_hashes_outside_file'
    stream=io.StringIO()
    result=unittest.TextTestRunner(stream=stream,verbosity=2).run(
        unittest.TestSuite([module.DeploymentFingerprintTests(name)]))
    passed=result.wasSuccessful() and result.testsRun==1 and not result.skipped
    record=dict(recordedAt=datetime.now(timezone.utc).isoformat(),
        test='DeploymentFingerprintTests.'+name,testsRun=result.testsRun,
        passed=passed,skipped=[reason for _,reason in result.skipped],
        failures=len(result.failures),errors=len(result.errors),
        python=sys.version,log=stream.getvalue(),
        sourceSha256={str(path.relative_to(ROOT)):hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (test_path,ROOT/'autms_runtime/deployment_fingerprint.py',Path(__file__))},
        scope='exact original test with a real file symlink in a temporary directory',
        windowsSettingsChanged=False,flightOrModelRequests=0)
    raw=json.dumps(record,ensure_ascii=False,indent=2,allow_nan=False)
    (OUTPUT/'result.json').write_text(raw,encoding='utf-8')
    (OUTPUT/'test.log').write_text(stream.getvalue(),encoding='utf-8')
    print(json.dumps(dict(passed=passed,skipped=record['skipped'],result=str(OUTPUT/'result.json'))))
    return 0 if passed else 1


if __name__=='__main__':raise SystemExit(main())
