"""Targeted final hotfix regression in each interpreter; no main service or SDK."""
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
import autms_runtime.executor_server
suite=unittest.TestSuite();loader=unittest.TestLoader()
for pattern in ('test_observation_tasks.py','test_observation_task_*.py','test_motion_observation.py',
                'test_vertical_trial_http.py','test_horizontal_trial_http.py','test_observation_window_control.py'):
    suite.addTests(loader.discover(str(ROOT/'tests'),pattern=pattern))
result=unittest.TextTestRunner(verbosity=1).run(suite)
raise SystemExit(not result.wasSuccessful())
