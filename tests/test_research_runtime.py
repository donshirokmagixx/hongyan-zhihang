"""Temporary synthetic fixtures only; these tests are not navigation/recognition results."""
from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
import urllib.request
import urllib.error
from unittest.mock import patch

from autms_runtime.engine import Runtime
from autms_runtime.configuration import capture_context
from autms_runtime.foresight import ForecastLedger
from autms_runtime.policy import completion, validate_proposal, world_relation
from autms_runtime.replay import audit
from autms_runtime.semantics import Knowledge, parse_contract
from autms_runtime.server import handler
from autms_runtime.store import Store, Conflict

ROOT = Path(__file__).resolve().parents[1]


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runtime = Runtime(ROOT, self.tmp.name, capture=self.fake_capture)

    def tearDown(self):
        self.runtime.close()
        self.tmp.cleanup()

    def draft(self, text='前往施工路口', **kwargs):
        return self.runtime.create(dict(text=text, parser='offline', budget={'maxObservations': 1}, **kwargs))

    def fake_capture(self, record):
        return dict(capture_context(record), observationId='synthetic-test',
                    receivedMonotonicNs=time.monotonic_ns(), clockSessionId=self.runtime.session,
                    sourceMode='synthetic_test')

    def finished(self, mid):
        limit = time.monotonic() + 5
        while time.monotonic() < limit:
            r = self.runtime.store.get(mid)
            if r['state'] not in ('running', 'paused') and self.runtime.store.active() is None:
                # Slot release precedes the final recoverable JSONL export. Wait for
                # the worker too, so the assertion compares two settled snapshots.
                worker=self.runtime.threads.get(mid)
                if worker is not None:
                    worker.join(timeout=.1)
                    if worker.is_alive(): continue
                return self.runtime.store.get(mid)
            time.sleep(.01)
        self.fail('Runtime did not finish')

    def test_collection_never_becomes_inspection_success(self):
        m = self.draft()
        self.runtime.start(m['id'])
        result = self.finished(m['id'])
        self.assertEqual(result['state'], 'unconfirmed')
        self.assertEqual(result['observationCount'], 1)
        self.assertEqual(result['result']['mission_success'], 'unknown')
        events = self.runtime.store.events(m['id'])
        exported = [json.loads(line) for line in (Path(self.tmp.name)/'missions'/m['id']/'events.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertEqual(events, exported)

    def test_idempotent_start_and_single_slot(self):
        gate = threading.Event()
        entered = threading.Event()
        def capture(record):
            entered.set()
            gate.wait(3)
            return self.fake_capture(record)
        self.runtime.capture = capture
        a, b = self.draft(), self.draft()
        try:
            one = self.runtime.start(a['id'])
            self.assertTrue(entered.wait(2))
            self.assertEqual(one['runId'], self.runtime.start(a['id'])['runId'])
            with self.assertRaises(Conflict):
                self.runtime.start(b['id'])
        finally:
            gate.set()
        self.finished(a['id'])
        self.assertEqual(sum(e['eventType']=='mission_started' for e in self.runtime.store.events(a['id'])), 1)

    def test_abort_does_not_release_slot_during_capture(self):
        gate, entered = threading.Event(), threading.Event()
        def capture(record):
            entered.set()
            gate.wait(3)
            return self.fake_capture(record)
        self.runtime.capture = capture
        a = self.draft()
        try:
            self.runtime.start(a['id'])
            self.assertTrue(entered.wait(2))
            self.runtime.command(a['id'], {'command': 'abort'})
            self.assertEqual(self.runtime.store.active(), a['id'])
        finally:
            gate.set()
        self.assertEqual(self.finished(a['id'])['observationCount'], 0)

    def test_pause_discards_inflight_frame(self):
        gate, entered = threading.Event(), threading.Event()
        def capture(record):
            entered.set()
            gate.wait(3)
            return self.fake_capture(record)
        self.runtime.capture = capture
        m = self.runtime.create(dict(text='施工路口',parser='offline',budget={'maxSensorFrames':2}))
        try:
            self.runtime.start(m['id'])
            self.assertTrue(entered.wait(2))
            self.runtime.command(m['id'], {'command': 'pause'})
            gate.set()
            time.sleep(.08)
            self.assertEqual(self.runtime.store.get(m['id'])['observationCount'], 0)
            self.runtime.command(m['id'], {'command': 'resume'})
            finished = self.finished(m['id'])
            self.assertEqual(finished['observationCount'], 1)
            self.assertEqual(finished['usage']['sensorFrameRequests'],2)
            self.assertEqual(finished['usage']['discardedObservations'],1)
        finally:
            gate.set()

    def test_late_capture_is_not_accepted(self):
        def late(record):
            time.sleep(1.05)
            return self.fake_capture(record)
        self.runtime.capture = late
        m = self.runtime.create(dict(text='施工路口', parser='offline', budget={'maxSeconds': 1}))
        self.runtime.start(m['id'])
        result = self.finished(m['id'])
        self.assertEqual(result['observationCount'], 0)
        self.assertEqual(result['state'], 'unconfirmed')

    def test_pause_resume_invalidates_previous_inflight_capture(self):
        gate, entered = threading.Event(), threading.Event()
        calls = []
        def capture(record):
            calls.append(1)
            if len(calls) == 1:
                entered.set()
                gate.wait(3)
            return self.fake_capture(record)
        self.runtime.capture = capture
        m = self.runtime.create(dict(text='施工路口',parser='offline',budget={'maxSensorFrames':2}))
        try:
            self.runtime.start(m['id'])
            self.assertTrue(entered.wait(2))
            self.runtime.command(m['id'], {'command': 'pause'})
            self.runtime.command(m['id'], {'command': 'resume'})
            gate.set()
            result = self.finished(m['id'])
            self.assertEqual(result['observationCount'], 1)
            self.assertEqual(len(calls), 2)
        finally:
            gate.set()

    def test_wrong_run_and_stale_frame_rejected(self):
        for change in ({'runId': 'wrong'}, {'receivedMonotonicNs': 1}, {'taskVersion': 4}):
            self.runtime.capture = lambda r, c=change: dict(self.fake_capture(r), **c)
            m = self.draft()
            self.runtime.start(m['id'])
            self.assertEqual(self.finished(m['id'])['state'], 'failed')

    def test_restart_does_not_replay_old_task(self):
        m = self.draft()
        self.runtime.store.start(m['id'])  # Simulate a crash before a worker is launched.
        self.runtime.close()  # A live owner cannot be replaced; crash behavior has subprocess coverage.
        other = Runtime(ROOT, self.tmp.name, capture=lambda _: self.fail('Recovery replayed capture'))
        try:
            self.assertEqual(other.store.get(m['id'])['state'], 'interrupted')
            self.assertIsNone(other.store.active())
            with self.assertRaises(Conflict):
                other.start(m['id'])
        finally:
            other.close()

    def test_flight_and_ambiguous_task_blocked(self):
        for kwargs in ({'mode': 'flight'}, {'text': '检查施工路口左边的楼'}):
            text = kwargs.pop('text', '施工路口')
            m = self.draft(text, **kwargs)
            with self.assertRaises(Conflict):
                self.runtime.start(m['id'])

    def test_invalid_budget_precedes_model_request(self):
        with patch('autms_runtime.engine.parse_online') as model:
            for value in (True, 0, 121, '6'):
                with self.assertRaises(ValueError):
                    self.runtime.create(dict(text='施工路口', budget={'maxObservations': value}))
            model.assert_not_called()

    def test_concurrent_event_export_matches_database(self):
        m = self.draft()
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda n: self.runtime.store.change(m['id'], 'test_event', {'n': n}), range(30)))
        events = self.runtime.store.events(m['id'])
        lines = (Path(self.tmp.name)/'missions'/m['id']/'events.jsonl').read_text(encoding='utf-8').splitlines()
        self.assertEqual([json.loads(s) for s in lines], events)
        self.assertEqual(len(events), 31)


class SemanticTests(unittest.TestCase):
    def setUp(self):
        self.knowledge = Knowledge(ROOT)

    def test_preserves_negation_dwell_order(self):
        contract = parse_contract('先检查施工路口，再去新城社区，悬停10秒，不允许降落', self.knowledge)
        kinds = {c['kind'] for c in contract['constraints']}
        self.assertTrue({'no_landing', 'dwell', 'order'} <= kinds)
        self.assertEqual(len(contract['targets']), 2)
        self.assertTrue(contract['semanticReviewRequired'])

    def test_offline_description_does_not_invent_poi(self):
        contract = parse_contract('寻找紫色的三角形雕塑', self.knowledge)
        self.assertEqual(contract['targets'][0]['candidatePoiIds'], [])

    def test_llm_cannot_erase_explicit_constraint(self):
        semantic = dict(targets=[{'description': '施工路口', 'candidatePoiIds': []}], constraints=[])
        contract = parse_contract('施工路口，不要降落', self.knowledge, semantic)
        self.assertIn('no_landing', [c['kind'] for c in contract['constraints']])

    def test_llm_cannot_truncate_or_malformed_relations(self):
        for semantic in (dict(targets=[{'description': '目标'}]*6),
                         dict(targets=[{'description': '目标', 'relations': 'left'}]),
                         dict(targets=[{'description': '目标'}], clarificationReasons='?')):
            with self.assertRaises(ValueError):
                parse_contract('寻找目标', self.knowledge, semantic)

    def test_remaining_negative_constraint_is_not_lost(self):
        contract = parse_contract('去施工路口，不要降落，不要靠近建筑', self.knowledge)
        self.assertIn('unresolved_negative_constraint', contract['issues'])

    def test_explicit_camera_frame_does_not_require_world_frame(self):
        c = parse_contract('以当前相机画面为准，观察施工路口左侧', self.knowledge)
        self.assertNotIn('reference_frame_needs_clarification', c['issues'])

    def test_24_development_smoke_instructions(self):
        file = ROOT / 'research/mainline_20261020/assets/semantic_smoke.json'
        cases = json.loads(file.read_text(encoding='utf-8'))['cases']
        self.assertEqual(len(cases), 24)
        for case in cases:
            with self.subTest(case=case['id']):
                c = parse_contract(case['text'], self.knowledge)
                self.assertTrue(set(case['kinds']) <= {v['kind'] for v in c['constraints']})
                if case.get('issue'):
                    self.assertIn(case['issue'], c['issues'])
                if case.get('openQuery'):
                    self.assertTrue(all(not q['candidatePoiIds'] for q in c['targets']))


class PolicyTests(unittest.TestCase):
    def test_missing_versions_and_expiry_cannot_pass(self):
        self.assertFalse(validate_proposal({}, {}, {}, 100)['accepted'])

    def test_all_path_must_be_validated(self):
        c = dict(missionId='m', taskVersion=1, sceneVersion='s', mapVersion='v')
        o = dict(c, observationId='o', receivedMonotonicNs=100, clockSessionId='boot')
        o['bodyEstimateAfter'] = dict(available=True, pose=dict(x=0,y=0,z=-80),
            source='getMultirotorState.kinematics_estimated',frame='airsim_ned',receivedMonotonicNs=100)
        p = dict(o, frame='airsim_ned', validUntilMonotonicNs=1000, waypoint=dict(x=1,y=2,z=-80))
        self.assertFalse(validate_proposal(p,o,c,200)['accepted'])
        self.assertTrue(validate_proposal(p,o,c,200,path_is_free=lambda a,b: True)['accepted'])
        p['validUntilMonotonicNs'] = float('nan')
        self.assertFalse(validate_proposal(p,o,c,200,path_is_free=lambda a,b: True)['accepted'])

    def test_violation_is_not_hidden_by_missing_evidence(self):
        self.assertEqual(completion({}, [{'state': 'violated'}]), 'violated')
        self.assertEqual(completion({'forecast': 'satisfied'}, []), 'unknown')

    def test_ned_direction(self):
        self.assertEqual(world_relation(dict(x=10,y=0),dict(x=0,y=0),'north_of'),'satisfied')
        self.assertEqual(world_relation(None,dict(x=0,y=0),'north_of'),'unknown')


class ForecastTests(unittest.TestCase):
    def observation(self, **changes):
        return dict(dict(missionId='m', runId='r', taskVersion=1, planVersion=1,
            sceneVersion='s', mapVersion='v', clockSessionId='boot', observationId='o', sensorTimestampNs='100'), **changes)

    def test_future_only_and_no_early_error(self):
        ledger = ForecastLedger()
        with self.assertRaises(ValueError):
            ledger.issue(self.observation(), [1.,0.],100,'enc')
        ledger.issue(self.observation(),[1.,0.],200,'enc')
        self.assertEqual(ledger.settle(self.observation(sensorTimestampNs='150'),[1.,0.],'enc'),[])
        self.assertEqual(ledger.reliability()['state'],'unknown')
        self.assertEqual(len(ledger.settle(self.observation(sensorTimestampNs='200'),[1.,0.],'enc')),1)

    def test_wrong_plan_or_event_cannot_settle(self):
        ledger = ForecastLedger()
        ledger.issue(self.observation(),[1.,0.],200,'enc','inspection','event-1')
        self.assertEqual(ledger.settle(self.observation(sensorTimestampNs='200',planVersion=2),[1.,0.],'enc','inspection','event-1'),[])
        self.assertEqual(ledger.settle(self.observation(sensorTimestampNs='200'),[1.,0.],'enc','inspection','event-2'),[])

    def test_forecast_cannot_be_modified_by_caller(self):
        ledger = ForecastLedger()
        item = ledger.issue(self.observation(),[1.,0.],200,'enc')
        item['predictedFeature'][0] = 9.
        result = ledger.settle(self.observation(sensorTimestampNs='200'),[1.,0.],'enc')[0]
        self.assertEqual(result['error'],0)


class HttpTests(unittest.TestCase):
    def test_http_schema_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = Runtime(ROOT, tmp)
            server = ThreadingHTTPServer(('127.0.0.1',0), handler(rt))
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            base = 'http://127.0.0.1:' + str(server.server_port)
            http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            try:
                with http.open(base+'/api/runtime/health') as r:
                    self.assertFalse(json.load(r)['capabilities']['flight'])
                req = urllib.request.Request(base+'/api/runtime/missions',data=json.dumps(dict(text='施工路口',parser='offline')).encode(),headers={'Content-Type':'application/json'})
                with http.open(req) as r:
                    m = json.load(r)
                with http.open(base+'/api/runtime/missions/'+m['id']+'/events') as r:
                    self.assertEqual(json.load(r)['events'][0]['eventType'],'mission_created')
                bad = urllib.request.Request(base+'/api/runtime/missions',data=b'[]',headers={'Content-Type':'application/json'})
                with self.assertRaises(urllib.error.HTTPError) as error:
                    http.open(bad)
                self.assertEqual(error.exception.code,400)
            finally:
                server.shutdown()
                server.server_close()
                t.join()
                rt.close()


class ReplayTests(unittest.TestCase):
    def test_decision_cannot_reference_a_later_observation(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = Runtime(ROOT, tmp)
            try:
                m = rt.create(dict(text='施工路口', parser='offline'))
                started, _ = rt.store.start(m['id'])
                folder = Path(tmp)/'missions'/m['id']/'observations'/'test'
                folder.mkdir(parents=True)
                image = folder/'rgb.png'
                image.write_bytes(b'synthetic-fixture-not-a-real-image')
                packet = dict(missionId=m['id'], runId=started['runId'], observationId='later',
                              imageRef=str(image), sha256=hashlib.sha256(image.read_bytes()).hexdigest(),
                              sensorTimestampNs='100')
                rt.store.change(m['id'], 'shadow_decision', dict(observationId='later', action='observe', controlApplied=False))
                rt.store.change(m['id'], 'observation_captured', packet)
                result = audit(rt.store, m['id'])
                self.assertFalse(result['passed'])
                self.assertTrue(any('without_observed_prefix' in error for error in result['errors']))
            finally:
                rt.close()

    def test_replay_detects_image_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = Runtime(ROOT, tmp)
            try:
                m = rt.create(dict(text='施工路口', parser='offline'))
                started, _ = rt.store.start(m['id'])
                folder = Path(tmp)/'missions'/m['id']/'observations'/'test'
                folder.mkdir(parents=True)
                image = folder/'rgb.png'
                image.write_bytes(b'synthetic-fixture')
                packet = dict(capture_context(started), observationId='one',
                              imageRef=str(image), sha256=hashlib.sha256(image.read_bytes()).hexdigest(),
                              sensorTimestampNs='100')
                rt.store.change(m['id'], 'observation_captured', packet)
                rt.store.change(m['id'], 'shadow_decision', dict(capture_context(started), observationId='one', action='observe', controlApplied=False))
                self.assertTrue(audit(rt.store, m['id'])['passed'])
                image.write_bytes(b'changed')
                self.assertFalse(audit(rt.store, m['id'])['passed'])
            finally:
                rt.close()


if __name__ == '__main__':
    unittest.main()
