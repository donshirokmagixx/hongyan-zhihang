"""P2.0 verification API checks with temporary stores and a real local HTTP server.

The fixtures have no simulator, capture worker or model.  Synthetic stored
conclusions are deliberately insufficient to become semantic completion proof.
"""
import copy
import hashlib
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest.mock import Mock, patch

if sys.version_info[:2] == (3, 8):
    import autms_runtime.executor_server

from autms_runtime.configuration import capture_context
from autms_runtime.engine import Runtime
from autms_runtime.server import handler


ROOT = Path(__file__).resolve().parents[1]
UNKNOWN = 'verification-' + 'f' * 32


class TaskVerificationHttpTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.capture = Mock(side_effect=AssertionError('Verification must not capture'))
        self.runtime = Runtime(ROOT, self.temporary.name, capture=self.capture)
        self.addCleanup(self.runtime.close)
        self.executor = patch.object(self.runtime, 'executor_request',
            side_effect=AssertionError('Verification must not call executor RPC')).start()
        self.parser = patch('autms_runtime.engine.parse_online',
            side_effect=AssertionError('Verification must not call an online model')).start()
        self.maintenance = patch('autms_runtime.engine.maintenance_active', return_value=False)
        self.maintenance.start()
        self.addCleanup(patch.stopall)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), handler(self.runtime))
        self.thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=.01), daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.url = 'http://127.0.0.1:%d/api/runtime/' % self.server.server_port

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def request(self, route, payload=None, raw=None, content_type='application/json'):
        body = raw if raw is not None else None if payload is None else json.dumps(payload).encode('utf-8')
        req = urllib.request.Request(self.url + route, data=body,
                                     headers={'Content-Type': content_type})
        try:
            with self.http.open(req, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def mission(self, text='检查施工路口，不要降落'):
        return self.runtime.create(dict(text=text, parser='offline', mode='shadow'))

    def observation_task(self):
        return self.runtime.observation_tasks.create(dict(template='checkpoint_rgbd_return_v1',
            profileReference=dict(profileId='horizontal-' + '2' * 32,
                artifactSha256='b' * 64, expectedExecutorInstance='executor-fixture'),
            landingPolicy='return_and_land'))

    @staticmethod
    def source(record, kind='mission'):
        return dict(kind=kind, id=record['id'], runId=record['runId'])

    def create_snapshot(self, source, request_id='verification-request-1', previous=None):
        payload = dict(requestId=request_id, source=source)
        if previous is not None:
            payload['previousVerificationId'] = previous
        code, result = self.request('task-verifications', payload)
        self.assertEqual(code, 201, result)
        return result

    def list_route(self, source):
        return 'task-verifications?' + urllib.parse.urlencode(dict(
            kind=source['kind'], sourceId=source['id'], runId=source['runId'] or ''))

    def files(self, folder=None):
        root = Path(folder or self.runtime.store.root)
        # Windows byte-range ownership locks deny a second handle's read.  Their
        # existence/size remains checked; business/audit files use exact bytes.
        return {p.relative_to(root).as_posix(): ('ownership-lock:' + str(p.stat().st_size)
                if p.name == 'runtime.lock' else hashlib.sha256(p.read_bytes()).hexdigest())
                for p in root.rglob('*') if p.is_file()}

    def snapshot_path(self, identifier):
        matches = []
        for path in self.runtime.store.root.rglob('*.json'):
            try:
                record = json.loads(path.read_text(encoding='utf-8'))
            except (ValueError, OSError):
                continue
            if isinstance(record, dict) and (record.get('verificationId') == identifier or
                    isinstance(record.get('report'), dict) and record['report'].get('verificationId') == identifier):
                matches.append(path)
        self.assertEqual(len(matches), 1, matches)
        return matches[0]

    def assert_no_execution(self):
        self.executor.assert_not_called()
        self.capture.assert_not_called()
        self.parser.assert_not_called()

    def test_health_advertises_verification_without_enabling_flight_or_visual_completion(self):
        code, health = self.request('health')
        self.assertEqual(code, 200)
        self.assertTrue(health['capabilities']['taskEvidenceVerification'])
        self.assertFalse(health['capabilities']['flight'])
        self.assertFalse(health['capabilities']['visualCompletion'])
        self.assert_no_execution()

    def test_draft_mission_snapshot_has_exact_identity_and_remains_unknown(self):
        mission = self.mission()
        source = self.source(mission)
        report = self.create_snapshot(source)
        self.assertRegex(report['verificationId'], r'^verification-[a-f0-9]{32}$')
        self.assertEqual(report['schemaVersion'], '1.0')
        self.assertEqual(report['source'], source)
        self.assertEqual(report['graph']['source'], source)
        self.assertEqual(report['subject'], 'semantic_requirements')
        self.assertEqual(report['evaluation']['overallState'], 'unknown')
        self.assertFalse(report['evaluation']['executionEligible'])
        self.assertFalse(report['evaluation']['acceptedAsCompletionEvidence'])
        self.assertEqual(report['semanticSummary']['state'], 'unknown')
        self.assertTrue(report['graph']['nodes'])
        self.assert_no_execution()

    def test_draft_fixed_observation_uses_separate_namespace_without_fake_mission(self):
        task = self.observation_task()
        source = self.source(task, 'observation_task')
        before = self.runtime.observation_tasks.get(task['id'])
        report = self.create_snapshot(source)
        self.assertEqual(report['subject'], 'operational_flow')
        self.assertEqual(report['source'], source)
        self.assertEqual(report['evaluation']['overallState'], 'unknown')
        self.assertEqual(report['semanticSummary']['state'], 'unknown')
        self.assertEqual(self.runtime.store.list(), [])
        self.assertEqual(self.runtime.observation_tasks.get(task['id']), before)
        self.assert_no_execution()

    def test_get_list_and_frozen_snapshot_never_modify_store_or_audit_bytes(self):
        mission = self.mission()
        source = self.source(mission)
        report = self.create_snapshot(source)
        before_files = self.files()
        before_mission = self.runtime.store.get(mission['id'])
        before_events = self.runtime.store.events(mission['id'])
        code, listing = self.request(self.list_route(source))
        self.assertEqual(code, 200, listing)
        self.assertEqual(listing['verifications'][0]['id'], report['verificationId'])
        self.assertEqual(listing['verifications'][0]['source'], source)
        for _ in range(2):
            self.assertEqual(self.request('task-verifications/' + report['verificationId']), (200, report))
        self.assertEqual(self.runtime.store.get(mission['id']), before_mission)
        self.assertEqual(self.runtime.store.events(mission['id']), before_events)
        self.assertEqual(self.files(), before_files)
        self.assert_no_execution()

    def test_empty_list_does_not_implicitly_create_a_snapshot(self):
        source = self.source(self.mission())
        before = self.files()
        code, listing = self.request(self.list_route(source))
        self.assertEqual((code, listing), (200, {'verifications': []}))
        self.assertEqual(self.files(), before)

    def test_saved_snapshot_changes_no_old_task_contract_result_usage_or_events(self):
        mission = self.mission()
        before_record = self.runtime.store.get(mission['id'])
        before_events = self.runtime.store.events(mission['id'])
        before_files = self.files(self.runtime.store.root / 'missions' / mission['id'])
        self.create_snapshot(self.source(mission))
        self.assertEqual(self.runtime.store.get(mission['id']), before_record)
        self.assertEqual(self.runtime.store.events(mission['id']), before_events)
        self.assertEqual(self.files(self.runtime.store.root / 'missions' / mission['id']), before_files)
        self.assertEqual(self.runtime.store.active(), None)
        self.assert_no_execution()

    def test_duplicate_request_is_byte_idempotent_and_does_not_create_a_second_snapshot(self):
        source = self.source(self.mission())
        first = self.create_snapshot(source)
        first_bytes = self.snapshot_path(first['verificationId']).read_bytes()
        second = self.create_snapshot(copy.deepcopy(source))
        self.assertEqual(first, second)
        self.assertEqual(self.snapshot_path(first['verificationId']).read_bytes(), first_bytes)
        self.assertEqual(len(self.request(self.list_route(source))[1]['verifications']), 1)
        self.assert_no_execution()

    def test_same_request_identity_cannot_be_rebound_to_another_source(self):
        source_a = self.source(self.mission())
        source_b = self.source(self.mission('检查学校广场'))
        first = self.create_snapshot(source_a)
        before = self.files()
        code, value = self.request('task-verifications', dict(requestId='verification-request-1', source=source_b))
        self.assertEqual(code, 409, value)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.request('task-verifications/' + first['verificationId']), (200, first))

    def test_client_cannot_upload_graph_evidence_verdict_or_execution_overrides(self):
        source = self.source(self.mission())
        base = dict(requestId='verification-request-1', source=source)
        for extra in (dict(graph={}), dict(evidence=[{'verdict': 'satisfied'}]), dict(state='satisfied'),
                      dict(asOf='2099-01-01T00:00:00+00:00'), dict(executionEligible=True),
                      dict(acceptedAsCompletionEvidence=True)):
            with self.subTest(extra=extra):
                code, value = self.request('task-verifications', dict(base, **extra))
                self.assertEqual(code, 400, value)
        self.assertEqual(self.request(self.list_route(source))[1]['verifications'], [])
        self.assert_no_execution()

    def test_source_object_is_strict_and_cross_namespace_identifiers_are_rejected(self):
        source = self.source(self.mission())
        for broken in (dict(source, state='satisfied'), dict(source, kind='diagnostic'),
                       dict(source, kind='observation_task'), dict(source, id='../escape'),
                       dict(source, runId=True), {'kind': 'mission', 'id': source['id']}):
            with self.subTest(source=broken):
                code, value = self.request('task-verifications', dict(requestId='bad-source', source=broken))
                self.assertEqual(code, 400, value)
        self.assert_no_execution()

    def test_wrong_current_run_cannot_read_evidence_from_a_different_epoch(self):
        source = self.source(self.mission())
        source['runId'] = 'run-' + 'a' * 32
        code, value = self.request('task-verifications', dict(requestId='wrong-run', source=source))
        self.assertIn(code, (400, 409), value)
        self.assert_no_execution()

    def test_list_query_rejects_missing_duplicate_unknown_and_invalid_fields(self):
        source = self.source(self.mission())
        good = self.list_route(source)
        queries = [good + '&kind=mission', good + '&sourceId=' + source['id'], good + '&runId=',
                   good + '&limit=10', good.replace('runId=', 'wrong='),
                   good.replace('kind=mission', 'kind='), good.replace('sourceId=' + source['id'], 'sourceId='),
                   good.replace('runId=', 'runId=not-a-run')]
        for route in queries:
            with self.subTest(route=route):
                code, value = self.request(route)
                self.assertEqual(code, 400, value)
        self.assertEqual(self.request(good), (200, {'verifications': []}))

    def test_http_rejects_nonobject_or_invalid_json_and_empty_request_identity(self):
        for raw, content_type in ((b'[]', 'application/json'), (b'{invalid', 'application/json'),
                                  (b'', 'text/plain')):
            with self.subTest(raw=raw):
                self.assertEqual(self.request('task-verifications', raw=raw, content_type=content_type)[0], 400)
        source = self.source(self.mission())
        for request_id in ('', True, 'x' * 129, '../bad'):
            with self.subTest(request_id=request_id):
                self.assertEqual(self.request('task-verifications', dict(requestId=request_id, source=source))[0], 400)

    def test_unknown_snapshot_is_404_and_does_not_create_any_file(self):
        before = self.files()
        self.assertEqual(self.request('task-verifications/' + UNKNOWN)[0], 404)
        self.assertEqual(self.files(), before)

    def test_tampered_frozen_snapshot_is_rejected_instead_of_claiming_success(self):
        report = self.create_snapshot(self.source(self.mission()))
        path = self.snapshot_path(report['verificationId'])
        saved = json.loads(path.read_text(encoding='utf-8'))
        changed = saved.get('report', saved)
        changed['evaluation']['overallState'] = 'satisfied'
        path.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf-8')
        code, value = self.request('task-verifications/' + report['verificationId'])
        self.assertIn(code, (400, 409), value)
        self.assertNotIn('evaluation', value)
        self.assert_no_execution()

    def test_comparison_must_belong_to_same_source(self):
        source_a = self.source(self.mission())
        first = self.create_snapshot(source_a)
        source_b = self.source(self.mission('检查学校广场'))
        before = self.files()
        code, value = self.request('task-verifications', dict(requestId='comparison-other-source',
            source=source_b, previousVerificationId=first['verificationId']))
        self.assertIn(code, (400, 409), value)
        self.assertEqual(self.files(), before)
        self.assert_no_execution()

    def test_unchanged_source_comparison_is_explicit_and_selects_no_actions(self):
        source = self.source(self.mission())
        first = self.create_snapshot(source)
        second = self.create_snapshot(source, request_id='second-snapshot', previous=first['verificationId'])
        self.assertNotEqual(first['verificationId'], second['verificationId'])
        self.assertEqual(second['comparison']['previousVerificationId'], first['verificationId'])
        self.assertEqual(second['comparison']['changedNodeIds'], [])
        self.assertEqual(second['comparison']['impact']['evidenceAffectedNodeIds'], [])
        self.assertEqual(second['comparison']['impact']['orderRecheckNodeIds'], [])
        self.assertFalse(second['evaluation']['executionEligible'])
        self.assertEqual(second['semanticSummary']['state'], 'unknown')
        self.assert_no_execution()

    def test_synthetic_old_success_fields_do_not_supply_semantic_verification(self):
        mission = self.mission()
        record = self.runtime.store.change(mission['id'], 'fixture_only_finished',
            state='unconfirmed', runId='run-' + 'a' * 32,
            result=dict(mission_success='satisfied', visual_goal_verified='satisfied', inspection_complete='satisfied'),
            latestPerception=dict(backend='grounding_dino', score=1., controlEligible=False,
                                  visualGoalVerified='unknown'))
        before = self.runtime.store.get(mission['id'])
        report = self.create_snapshot(self.source(record))
        self.assertEqual(report['evaluation']['overallState'], 'unknown')
        self.assertEqual(report['semanticSummary']['state'], 'unknown')
        self.assertFalse(report['evaluation']['acceptedAsCompletionEvidence'])
        self.assertEqual(self.runtime.store.get(mission['id']), before)
        self.assert_no_execution()

    def test_finished_mission_rgbd_hashes_only_prove_recorded_capture_and_reject_later_corruption(self):
        mission = self.mission()
        mission = self.runtime.store.change(mission['id'], 'fixture_only_finished',
            state='unconfirmed', runId='run-' + 'c' * 32)
        folder = self.runtime.store.root / 'missions' / mission['id'] / 'observations' / 'obs-fixture'
        folder.mkdir(parents=True)
        image, depth = folder / 'rgb.png', folder / 'depth_planar.npy'
        # Integrity-only synthetic bytes are not simulator observations or image truth.
        image.write_bytes(b'synthetic-rgb-integrity-fixture')
        depth.write_bytes(b'synthetic-depth-integrity-fixture')
        packet = dict(capture_context(mission), observationId=folder.name,
            clockSessionId='clock-fixture', imageRef=str(image), depthRef=str(depth),
            sha256=hashlib.sha256(image.read_bytes()).hexdigest(),
            depthSha256=hashlib.sha256(depth.read_bytes()).hexdigest())
        self.runtime.store.change(mission['id'], 'observation_captured', packet,
                                  observationCount=1, latestObservation=packet)
        before = self.runtime.store.get(mission['id'])
        events = self.runtime.store.events(mission['id'])
        report = self.create_snapshot(self.source(mission))
        nodes = {node['nodeId']: node for node in report['evaluation']['nodes']}
        self.assertEqual(nodes['capture']['state'], 'satisfied')
        self.assertEqual(report['evaluation']['overallState'], 'unknown')
        self.assertEqual(report['semanticSummary']['state'], 'unknown')
        self.assertFalse(report['evaluation']['acceptedAsCompletionEvidence'])
        self.assertEqual(self.runtime.store.get(mission['id']), before)
        self.assertEqual(self.runtime.store.events(mission['id']), events)

        depth.write_bytes(b'corrupted-after-snapshot')
        rejected = self.create_snapshot(self.source(mission), request_id='rgbd-after-corruption')
        nodes = {node['nodeId']: node for node in rejected['evaluation']['nodes']}
        self.assertEqual(nodes['capture']['state'], 'unknown')
        self.assertIn('observation_artifact_unavailable', [issue['code'] for issue in rejected['sourceIssues']])
        # Frozen earlier snapshots are not recomputed from later source changes.
        self.assertEqual(self.request('task-verifications/' + report['verificationId']), (200, report))
        self.assert_no_execution()


if __name__ == '__main__':
    unittest.main()
