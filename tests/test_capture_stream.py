"""Temporary synthetic stream and budget checks; not throughput or flight evidence."""
import contextlib
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
import numpy as np  # Keep NumPy outside temporary sys.modules patches.

from autms_runtime.budgets import normalize_budget, reserve, initial_usage, BudgetExceeded, StorageBudgetExceeded
from autms_runtime.capture_session import CaptureSession
from autms_runtime.capture_worker import capture, serve
from autms_runtime.configuration import capture_context
from autms_runtime.engine import Runtime
from test_run_configuration import FakeAirSim

ROOT = Path(__file__).resolve().parents[1]


class StreamTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.runtime = Runtime(ROOT,self.temp.name)
        self.record = self.runtime.create(dict(text='施工路口',parser='offline'))
        self.record,_ = self.runtime.store.start(self.record['id'])
        self.context = capture_context(self.record)
        self.session = None

    def tearDown(self):
        if self.session:
            self.session.close()
        self.runtime.close()
        self.temp.cleanup()

    def peer(self,mode='echo',timeout=5):
        self.session = CaptureSession(ROOT,self.temp.name,self.record['id'],self.record['runId'],'clock',
            command=[sys.executable,'-u',str(ROOT/'tests/capture_protocol_fixture.py'),mode],timeout=timeout)
        return self.session

    def test_two_reads_reuse_one_process_and_exit_is_confirmed(self):
        session = self.peer()
        one = session.capture(self.record)
        pid = session.process.pid
        two = session.capture(self.record)
        self.assertEqual(one['runId'],two['runId'])
        self.assertEqual(pid,session.process.pid)
        stats = session.close()
        self.assertEqual(stats['processStarts'],1)
        self.assertEqual(stats['requests'],2)
        self.assertEqual(stats['queueCapacity'],1)
        self.assertTrue(stats['exitConfirmed'])
        self.assertFalse(session.reader.is_alive())

    def test_wrong_reply_and_timeout_do_not_spawn_retry(self):
        for mode,exception in (('wrong',ValueError),('timeout',TimeoutError)):
            with self.subTest(mode=mode):
                session = self.peer(mode,.3 if mode=='timeout' else 5)
                try:
                    with self.assertRaises(exception):
                        session.capture(self.record)
                finally:
                    self.assertTrue(session.close()['exitConfirmed'])
                self.assertEqual(session.stats['processStarts'],1)

    def test_no_second_request_backlog_or_cross_run_switch(self):
        session = self.peer('timeout',.3)
        errors = []
        def first():
            try:
                session.capture(self.record)
            except Exception as exc:
                errors.append(type(exc).__name__)
        thread = threading.Thread(target=first)
        thread.start()
        deadline = time.monotonic()+2
        while session.stats['requests']==0 and time.monotonic()<deadline:
            time.sleep(.01)
        with self.assertRaises(ValueError):
            session.capture(self.record)
        with self.assertRaises(ValueError):
            session.capture(dict(self.record,runId='other'))
        thread.join(timeout=2)
        self.assertEqual(errors,['TimeoutError'])
        self.assertEqual(session.stats['requests'],1)

    def test_unexpected_extra_responses_are_bounded_and_reported(self):
        session = self.peer('duplicate')
        try:
            session.capture(self.record)
        except RuntimeError:
            pass
        deadline = time.monotonic()+1
        while not session.protocol_fault and time.monotonic()<deadline:
            time.sleep(.01)
        self.assertIsNotNone(session.protocol_fault)
        self.assertEqual(session.stats['queueOverflows'],1)
        self.assertLessEqual(session.responses.qsize(),1)

    def test_real_worker_protocol_reuses_client_and_waits_for_explicit_requests(self):
        client = FakeAirSim()
        clients = []
        module = NS(ImageType=NS(Scene=0,DepthPlanar=1),ImageRequest=lambda *a:a,
                    MultirotorClient=lambda **kw:clients.append(client) or client)
        requests = ''.join(json.dumps(dict(requestId=str(i),context=self.context,maxArtifactBytes=8_000_000))+'\n' for i in range(2))
        output = io.StringIO()
        with patch.dict('sys.modules',{'airsim':module}),patch('sys.stdin',io.StringIO(requests)),contextlib.redirect_stdout(output):
            serve(self.temp.name,self.record['id'],self.record['runId'],'clock')
        replies = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(len(clients),1)
        self.assertEqual([r['requestId'] for r in replies],['0','1'])
        self.assertTrue(all('packet' in r for r in replies))
        self.assertEqual(client.calls.count('images'),2)

    def test_storage_budget_checks_exact_bytes_before_any_files_written(self):
        module = NS(ImageType=NS(Scene=0,DepthPlanar=1),ImageRequest=lambda *a:a)
        target = Path(self.temp.name)/'storage-test'
        with patch.dict('sys.modules',{'airsim':module}):
            with self.assertRaises(StorageBudgetExceeded):
                capture(target,self.record['id'],self.record['runId'],'clock',self.context,FakeAirSim(),max_artifact_bytes=1)
            self.assertFalse(target.exists())
            packet = capture(target,self.record['id'],self.record['runId'],'clock',self.context,FakeAirSim(),max_artifact_bytes=8_000_000)
        self.assertEqual(packet['artifactBytes'],sum(p.stat().st_size for p in Path(packet['imageRef']).parent.iterdir()))


class BudgetTests(unittest.TestCase):
    def test_legacy_sensor_alias_and_explicit_disagreement(self):
        self.assertEqual(normalize_budget({'maxObservations':3})['maxSensorFrames'],3)
        self.assertEqual(normalize_budget({'maxSensorFrames':3})['maxObservations'],3)
        for value in ({'maxObservations':1,'maxSensorFrames':2},{'maxArtifactBytes':True},{'maxFeatureEncodes':-1}):
            with self.assertRaises(ValueError):
                normalize_budget(value)

    def test_failed_and_discarded_work_cannot_refund_request_caps(self):
        budget = normalize_budget({'maxSensorFrames':1,'maxFeatureEncodes':1,'maxModelCalls':1})
        usage = reserve(initial_usage(),budget,'sensor')
        usage['discardedObservations'] = 1
        with self.assertRaises(BudgetExceeded):
            reserve(usage,budget,'sensor')
        usage = reserve(usage,budget,'openclip')
        usage['perceptionFailures'] += 1
        with self.assertRaises(BudgetExceeded):
            reserve(usage,budget,'grounding_dino')
        self.assertEqual(usage['featureEncodeRequests'],1)

    def test_runtime_counts_failed_perception_attempts_and_stops_at_cap(self):
        with tempfile.TemporaryDirectory() as folder:
            runtime = Runtime(ROOT,folder)
            try:
                mission = runtime.create(dict(text='施工路口',parser='offline',budget={'maxFeatureEncodes':1}))
                with self.assertRaises(ValueError):
                    runtime.analyze(mission['id'],{'backend':'openclip'})
                with self.assertRaises(BudgetExceeded):
                    runtime.analyze(mission['id'],{'backend':'openclip'})
                usage = runtime.store.get(mission['id'])['usage']
                self.assertEqual(usage['featureEncodeRequests'],1)
                self.assertEqual(usage['perceptionFailures'],1)
            finally:
                runtime.close()

    def test_zero_llm_budget_rejects_before_model_or_database_write(self):
        with tempfile.TemporaryDirectory() as folder:
            runtime = Runtime(ROOT,folder)
            try:
                with patch('autms_runtime.engine.parse_online') as model:
                    with self.assertRaises(ValueError):
                        runtime.create(dict(text='施工路口',budget={'maxLlmCalls':0}))
                    model.assert_not_called()
                self.assertEqual(runtime.store.list(),[])
            finally:
                runtime.close()

    def test_concurrent_requests_cannot_oversubscribe_model_budget(self):
        with tempfile.TemporaryDirectory() as folder:
            runtime = Runtime(ROOT,folder)
            try:
                mission = runtime.create(dict(text='施工路口',parser='offline',budget={'maxFeatureEncodes':1}))
                def submit(_):
                    try:
                        runtime.analyze(mission['id'],{'backend':'openclip'})
                    except BudgetExceeded:
                        return 'budget_rejected'
                    except ValueError:
                        return 'no_observation'
                with ThreadPoolExecutor(max_workers=4) as pool:
                    results = list(pool.map(submit,range(4)))
                self.assertEqual(results.count('no_observation'),1)
                self.assertEqual(results.count('budget_rejected'),3)
                self.assertEqual(runtime.store.get(mission['id'])['usage']['featureEncodeRequests'],1)
            finally:
                runtime.close()


if __name__=='__main__':
    unittest.main()
