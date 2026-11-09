"""Upgrade guard tests: fake services for rejection; disposable native process for identity."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from autms_runtime.idle_upgrade import IdleUpgrade
from autms_runtime.maintenance import marker_path
from autms_runtime.process_identity import ProcessHandle


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.terminated=[]
        self.exe=str(Path(sys.executable).resolve())
        self.health={name:dict(service=service,workspace=str(self.root),pid=pid,instanceId=name+'-instance',version='0.4.1')
            for name,service,pid in [('runtime','autms-research-runtime',101),('executor','autms-executor',102)]}
        self.health['runtime']['activeMissionId']=None
        self.health['executor'].update(connected=True,diagnosticId=None,phase='idle',quarantined=False,
            telemetry=dict(landed=True,apiControl=False,speed=0))
        owner=self
        class Handle:
            def __init__(self,pid,terminate=False): self.pid=pid
            def identity(self): return dict(pid=self.pid,creationTicks=str(self.pid),executable=owner.exe)
            def terminate(self,expected):
                if self.identity()!=expected: raise ValueError('different process')
                owner.terminated.append(self.pid)
                for name,health in list(owner.health.items()):
                    if health and health['pid']==self.pid: owner.health[name]=None
            def close(self): pass
        self.upgrade=IdleUpgrade(self.root,'0.4.3',dict(runtime=self.exe,executor=self.exe),self.root/'upgrade.json',
            read=self.read,handles=Handle,barrier=lambda:marker_path(self.root).exists())

    def read(self,name,route='health'):
        if route=='executor': return {'activeDiagnosticId':None}
        if self.health[name] is None: raise OSError('offline')
        return copy.deepcopy(self.health[name])

    def tearDown(self): self.temp.cleanup()

    def test_only_verified_idle_services_stop_then_marker_clears_after_new_health(self):
        before=copy.deepcopy(self.health)
        self.upgrade.prepare()
        self.assertEqual(self.terminated,[101,102])
        self.assertTrue(marker_path(self.root).exists())
        for name,health in before.items():
            health.update(version='0.4.3',pid=health['pid']+100,instanceId='new-'+name)
            self.health[name]=health
        self.upgrade.finish()
        self.assertFalse(marker_path(self.root).exists())

    def test_busy_airborne_foreign_and_unresolved_reject_without_termination(self):
        changes=[('runtime',{'activeMissionId':'mission-active'}),('runtime',{'captureRecoveryPending':[{}]}),
            ('executor',{'diagnosticId':'active'}),('executor',{'telemetry':dict(landed=False,apiControl=True,speed=0)}),
            ('executor',{'workspace':str(self.root/'foreign')})]
        original=copy.deepcopy(self.health)
        for name,change in changes:
            with self.subTest(change=change):
                self.health=copy.deepcopy(original)
                self.health[name].update(change)
                with self.assertRaises(ValueError): self.upgrade.prepare()
                self.assertEqual(self.terminated,[])
                self.assertFalse(marker_path(self.root).exists())
        self.health=original
        unresolved=marker_path(self.root).parent/'execution_unresolved.json'
        unresolved.write_text('{}')
        with self.assertRaises(ValueError): self.upgrade.prepare()
        self.assertEqual(self.terminated,[])
        self.assertTrue(unresolved.exists())

    def test_barrier_and_executable_mismatch_reject_before_stop(self):
        self.upgrade.barrier=lambda:False
        with self.assertRaises(ValueError): self.upgrade.prepare()
        self.upgrade.barrier=lambda:True
        self.upgrade.executables['runtime']=str(self.root/'wrong.exe')
        with self.assertRaises(ValueError): self.upgrade.prepare()
        self.assertEqual(self.terminated,[])

    def test_same_version_reload_uses_the_same_owned_process_guards(self):
        for value in self.health.values():value['version']='0.4.3'
        self.upgrade.reload_same_version=True
        self.upgrade.prepare()
        self.assertEqual(self.terminated,[101,102])
        self.assertTrue(self.upgrade.state['reloadSameVersion'])
        self.assertTrue(marker_path(self.root).exists())

    def test_same_version_reload_still_rejects_pending_preflight(self):
        for value in self.health.values():value['version']='0.4.3'
        self.upgrade.reload_same_version=True
        self.health['executor']['verticalPreflightPending']=True
        with self.assertRaisesRegex(ValueError,'preflight is still running'):self.upgrade.prepare()
        self.assertEqual(self.terminated,[])
        self.assertFalse(marker_path(self.root).exists())

    def test_changed_instance_rejects_and_incomplete_new_version_stays_in_maintenance(self):
        original=self.upgrade.read
        calls=0
        def changed(name,route='health'):
            nonlocal calls
            result=original(name,route)
            if name=='runtime' and route=='health':
                calls+=1
                if calls>1: result['instanceId']='replaced'
            return result
        self.upgrade.read=changed
        with self.assertRaises(ValueError): self.upgrade.prepare()
        self.assertEqual(self.terminated,[])
        self.upgrade.read=original
        before=copy.deepcopy(self.health)
        self.upgrade.prepare()
        self.health=before
        with self.assertRaises(ValueError): self.upgrade.finish()
        self.assertTrue(marker_path(self.root).exists())

    @unittest.skipUnless(os.name=='nt','Windows process handles')
    def test_creation_identity_mismatch_cannot_terminate_a_disposable_process(self):
        python=str(Path(sys.base_prefix)/'python.exe')
        child=subprocess.Popen([python,'-c','import sys; sys.stdin.read()'],stdin=subprocess.PIPE,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            with ProcessHandle(child.pid,terminate=True) as handle:
                wrong=dict(handle.identity(),creationTicks='0')
                with self.assertRaises(ValueError): handle.terminate(wrong)
                self.assertIsNone(child.poll())
        finally:
            child.stdin.close()
            if child.poll() is None: child.terminate()
            child.wait(timeout=4)


if __name__=='__main__': unittest.main()
