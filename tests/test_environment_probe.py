"""Guard checks: disposable marker files, fake HTTP; no simulator calls."""
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autms_runtime import __version__
from autms_runtime.environment_probe import reconcile_interrupted,service_health
from autms_runtime.maintenance import marker_path,write_marker

class EnvironmentProbeGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()
        self.health={
            'runtime':dict(service='autms-research-runtime',workspace=str(self.root),version=__version__,maintenance=True),
            'executor':dict(service='autms-executor',workspace=str(self.root),version=__version__,connected=True,phase='idle',
                telemetry=dict(landed=True,apiControl=False,speed=0.))}

    def read(self,url,timeout):
        return io.BytesIO(json.dumps(self.health['runtime' if ':5180/' in url else 'executor']).encode())

    def test_only_identified_idle_ground_services_are_accepted(self):
        with patch('autms_runtime.environment_probe.HTTP.open',side_effect=self.read):
            self.assertEqual(service_health(self.root),self.health)
            original=copy.deepcopy(self.health)
            for target,field,value in [('runtime','activeMissionId','busy'),('runtime','activeCameraJobId','busy'),
                    ('executor','cameraQuarantined',True),('executor','phase','ascending'),
                    ('executor','workspace',str(self.root/'foreign')),('runtime','version','unknown')]:
                self.health=copy.deepcopy(original);self.health[target][field]=value
                with self.subTest(field=field),self.assertRaises(ValueError): service_health(self.root)

    def marker(self,**updates):
        data=dict(jobId='test',kind='readonly_environment_probe',workspace=str(self.root),ownerIdentity=dict(pid=123))
        data.update(updates);write_marker(self.root,data)

    def test_live_owner_or_foreign_maintenance_is_never_cleared(self):
        self.marker()
        with patch('autms_runtime.environment_probe.generation_alive',return_value=True),self.assertRaises(ValueError):
            reconcile_interrupted(self.root)
        self.assertTrue(marker_path(self.root).exists())
        self.marker(kind='flight_recovery')
        with patch('autms_runtime.environment_probe.generation_alive',return_value=False),self.assertRaises(ValueError):
            reconcile_interrupted(self.root)
        self.assertTrue(marker_path(self.root).exists())

    def test_dead_readonly_probe_owner_can_be_reconciled_without_replay(self):
        self.marker()
        with patch('autms_runtime.environment_probe.generation_alive',return_value=False):
            self.assertTrue(reconcile_interrupted(self.root)['cleared'])
            self.assertFalse(reconcile_interrupted(self.root)['cleared'])
        self.assertFalse(marker_path(self.root).exists())

if __name__=='__main__': unittest.main()
