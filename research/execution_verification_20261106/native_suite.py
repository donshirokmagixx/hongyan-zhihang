"""Native execution-related suites plus the new evidence/HTTP/source checks."""
import faulthandler
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
import autms_runtime.executor_server

faulthandler.enable();faulthandler.dump_traceback_later(180)
loader=unittest.TestLoader();suite=unittest.TestSuite()
for pattern in ('test_base_admission.py','test_vertical*.py','test_trial*.py','test_ground*.py',
                'test_horizontal*.py','test_motion*.py','test_observation*.py','test_scene_retirement.py','test_task_*.py'):
    suite.addTests(loader.discover(str(ROOT/'tests'),pattern=pattern))
result=unittest.TextTestRunner(verbosity=2).run(suite)
faulthandler.cancel_dump_traceback_later()
raise SystemExit(not result.wasSuccessful())
