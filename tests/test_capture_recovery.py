"""Temporary artifacts and disposable process death; no AirSim/model calls."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from autms_runtime.configuration import capture_context
from autms_runtime.data_lock import DataLock,DataBusy
from autms_runtime.engine import Runtime
from autms_runtime.store import Conflict

ROOT=Path(__file__).resolve().parents[1]
PROCESS_PYTHON=str(Path(sys.base_prefix)/'python.exe') if sys.platform=='win32' else sys.executable


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.runtime=Runtime(ROOT,self.temp.name)
        self.mission=self.runtime.create(dict(text='施工路口',parser='offline'))
        self.mission,_=self.runtime.store.start(self.mission['id'])

    def tearDown(self):
        self.runtime.close()
        self.temp.cleanup()

    def reserve(self):
        rid='capture-'+'a'*32
        usage=dict(self.mission['usage'],sensorFrameRequests=1)
        self.mission=self.runtime.store.change(self.mission['id'],'capture_requested',{'requestId':rid},usage=usage)
        return rid

    def artifact(self,request_id):
        folder=Path(self.temp.name)/'missions'/self.mission['id']/'observations'/'obs-synthetic'
        folder.mkdir(parents=True)
        image=folder/'rgb.png'
        image.write_bytes(b'synthetic-rgb-hash-only')
        packet=dict(capture_context(self.mission),observationId=folder.name,captureRequestId=request_id,
            imageRef=str(image),sha256=hashlib.sha256(image.read_bytes()).hexdigest(),intrinsics={'width':640,'height':360})
        (folder/'metadata.json').write_text(json.dumps(packet),encoding='utf-8')
        return folder

    def test_root_lock_blocks_a_second_runtime_without_changing_mission(self):
        before=self.runtime.store.get(self.mission['id'])
        with self.assertRaises(DataBusy): Runtime(ROOT,self.temp.name)
        self.assertEqual(self.runtime.store.get(self.mission['id']),before)

    def test_duplicate_server_different_port_does_not_recover_live_root(self):
        child=subprocess.Popen([PROCESS_PYTHON,'-m','autms_runtime.server','--workspace',str(ROOT),
            '--data-root',self.temp.name,'--port','0'],cwd=str(ROOT),stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            child.communicate(timeout=10)
            self.assertNotEqual(child.returncode,0)
            self.assertEqual(self.runtime.store.get(self.mission['id'])['state'],'running')
        finally:
            if child.poll() is None: child.kill(); child.wait(timeout=3)

    def test_held_capture_lock_preserves_slot_and_repeat_is_idempotent(self):
        mid=self.mission['id']
        with DataLock(Path(self.temp.name)/'missions'/mid/'capture.lock'):
            one=self.runtime.reconcile_capture(mid)
            events=self.runtime.store.events(mid)
            self.assertEqual(one,self.runtime.reconcile_capture(mid))
            self.assertEqual(events,self.runtime.store.events(mid))
            self.assertEqual(one['usageRecovery']['state'],'blocked')
            self.assertEqual(self.runtime.store.active(),mid)
            another=self.runtime.create(dict(text='施工路口',parser='offline'))
            with self.assertRaises(Conflict): self.runtime.start(another['id'])
        done=self.runtime.reconcile_capture(mid)
        self.assertEqual(done['usageRecovery']['state'],'reconciled')
        self.assertIsNone(self.runtime.store.active())

    def test_full_and_partial_artifacts_charge_once_without_adopting_evidence(self):
        folder=self.artifact(self.reserve())
        partial=folder.parent/'obs-partial'
        partial.mkdir()
        (partial/'rgb.png').write_bytes(b'half')
        (partial/'metadata.json').write_text('{')
        total=sum(f.stat().st_size for d in (folder,partial) for f in d.iterdir())
        result=self.runtime.reconcile_capture(self.mission['id'])
        self.assertEqual(result['usage']['artifactBytes'],total)
        self.assertEqual(result['usage']['sensorFrameRequests'],1)
        self.assertEqual(result['usage']['sensorFramesPersisted'],1)
        self.assertEqual(result['usage']['acceptedObservations'],0)
        self.assertEqual(result['usage']['discardedObservations'],1)
        self.assertEqual(result['observationCount'],0)
        self.assertEqual(result['result']['mission_success'],'unknown')
        self.assertFalse(result['usageRecovery']['evidenceAdopted'])
        events=self.runtime.store.events(result['id'])
        self.assertEqual(self.runtime.reconcile_capture(result['id']),result)
        self.assertEqual(self.runtime.store.events(result['id']),events)

    def test_foreign_metadata_keeps_blocking_and_previous_cost_is_not_refunded(self):
        folder=self.artifact(self.reserve())
        file=folder/'metadata.json'
        packet=json.loads(file.read_text())
        packet['runId']='other'
        file.write_text(json.dumps(packet))
        current=self.runtime.store.get(self.mission['id'])
        self.runtime.store.change(current['id'],'test_cost',usage=dict(current['usage'],artifactBytes=100000))
        blocked=self.runtime.reconcile_capture(current['id'])
        self.assertEqual(blocked['usageRecovery']['state'],'blocked')
        self.assertEqual(blocked['usage']['artifactBytes'],100000)
        packet['runId']=self.mission['runId']
        file.write_text(json.dumps(packet))
        self.assertEqual(self.runtime.reconcile_capture(current['id'])['usage']['artifactBytes'],100000)

    def test_completed_legacy_record_is_not_backfilled(self):
        contract=copy.deepcopy(self.mission['contract'])
        contract['missionId']='mission-'+'e'*32
        legacy=self.runtime.store.create(contract,'shadow')
        legacy=self.runtime.store.change(legacy['id'],'test_terminal',state='unconfirmed')
        events=self.runtime.store.events(legacy['id'])
        self.assertEqual(self.runtime.reconcile_capture(legacy['id']),legacy)
        self.assertEqual(self.runtime.store.events(legacy['id']),events)


class ProcessDeathTests(unittest.TestCase):
    def test_orphan_worker_blocks_then_reconciles_after_exit_without_replay(self):
        with tempfile.TemporaryDirectory() as root:
            child=subprocess.Popen([PROCESS_PYTHON,'-u',str(ROOT/'tests/recovery_runtime_fixture.py'),root],
                cwd=str(ROOT),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            runtime=None
            folder=None
            try:
                deadline=time.monotonic()+12
                folders=[]
                while time.monotonic()<deadline:
                    folders=list(Path(root).glob('missions/*/worker-active.json'))
                    if folders: break
                    if child.poll() is not None: self.fail(child.stderr.read())
                    time.sleep(.05)
                self.assertTrue(folders,'Synthetic worker never reached its locked write')
                folder=folders[0].parent
                mid=folder.name
                partial=folder/'observations/obs-partial/rgb.png'
                original=partial.read_bytes()
                child.terminate(); child.wait(timeout=4)
                runtime=Runtime(ROOT,root,capture=lambda _:self.fail('Recovery replayed capture'))
                blocked=runtime.store.get(mid)
                self.assertEqual(blocked['state'],'interrupted')
                self.assertEqual(blocked['usageRecovery']['state'],'blocked')
                self.assertEqual(runtime.store.active(),mid)
                self.assertIn('capture_worker_alive',blocked['usageRecovery']['reasons'])
                (folder/'release-worker').touch()
                deadline=time.monotonic()+5
                while time.monotonic()<deadline:
                    result=runtime.reconcile_capture(mid)
                    if result['usageRecovery']['state']=='reconciled': break
                    time.sleep(.05)
                self.assertEqual(result['usageRecovery']['state'],'reconciled')
                self.assertEqual(result['usage']['sensorFrameRequests'],1)
                self.assertEqual(result['usage']['artifactBytes'],len(original))
                self.assertEqual(result['observationCount'],0)
                self.assertTrue(result['captureLifecycle']['exitConfirmed'])
                self.assertEqual(partial.read_bytes(),original)
                self.assertIsNone(runtime.store.active())
                events=runtime.store.events(mid)
                self.assertEqual(runtime.reconcile_capture(mid),result)
                self.assertEqual(runtime.store.events(mid),events)
                evidence=os.environ.get('AUTMS_RECOVERY_EVIDENCE_DIR')
                if evidence:
                    target=Path(evidence)
                    target.mkdir(parents=True,exist_ok=True)
                    (target/'process_death_recovery.json').write_text(json.dumps(dict(
                        passed=True,scope='synthetic disposable coordinator/worker; no simulator or model calls',
                        blocked=blocked,reconciled=result,events=events,leaseReleased=runtime.store.active() is None,
                        partialBytesHex=original.hex(),partialSha256=hashlib.sha256(original).hexdigest()),
                        ensure_ascii=False,indent=2),encoding='utf-8')
            finally:
                if folder: (folder/'release-worker').touch()
                if child.poll() is None: child.terminate(); child.wait(timeout=4)
                child.stdout.close(); child.stderr.close()
                if runtime: runtime.close()


if __name__=='__main__': unittest.main()
