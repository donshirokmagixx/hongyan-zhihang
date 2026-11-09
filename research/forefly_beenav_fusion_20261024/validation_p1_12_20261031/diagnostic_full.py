"""Bounded traceback of the exact ordinary suite; no extra test cases."""
import faulthandler
import json
from pathlib import Path
import sys
import unittest

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2]
sys.path.insert(0,str(ROOT))
with (FOLDER/'diagnostic_full.log').open('w',encoding='utf-8',buffering=1) as stream:
    faulthandler.enable(file=stream)
    faulthandler.dump_traceback_later(45,repeat=True,file=stream)
    suite=unittest.TestLoader().discover(str(ROOT/'tests'),pattern='test_*.py')
    result=unittest.TextTestRunner(verbosity=2,stream=stream).run(suite)
    faulthandler.cancel_dump_traceback_later()
    value=dict(passed=result.wasSuccessful(),testsRun=result.testsRun,failures=len(result.failures),errors=len(result.errors),skipped=len(result.skipped))
    (FOLDER/'diagnostic_full_result.json').write_text(json.dumps(value,indent=2),encoding='utf-8')
    print(json.dumps(value),flush=True)
    raise SystemExit(not result.wasSuccessful())
