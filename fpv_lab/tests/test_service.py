"""Integration checks for persistence, process lifecycle and reproducible export."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile

from fpv_lab.server import Server
from fpv_lab.store import RunStore


class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.store = RunStore(Path(cls.temp.name))
        cls.server = Server(('127.0.0.1', 0), cls.store)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.server.server_port}/api/fpv'
        cls.client = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.store.close()
        cls.thread.join()
        cls.temp.cleanup()

    def request(self, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data,
            headers={'Content-Type': 'application/json', **(headers or {})})
        with self.client.open(request, timeout=15) as response:
            raw = response.read()
            return raw if response.headers.get_content_type() == 'application/zip' else json.loads(raw)

    def complete(self, run):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            result = self.request('/runs/' + run['id'])
            if result['state'] not in ('running', 'queued'):
                self.assertEqual(result['state'], 'completed', result.get('error'))
                return result
            time.sleep(.05)
        self.fail('worker did not finish')

    def test_01_real_worker_repeat_and_export_hashes(self):
        first = self.complete(self.request('/runs', {'durationS': 10, 'seed': 721}))
        repeat = self.complete(self.request('/runs/' + first['id'] + '/repeat', {}))
        alternative = self.complete(self.request('/runs', {'durationS': 10, 'seed': 721, 'algorithm': 'timestamp_replay'}))
        self.assertEqual(first['result']['samples'], repeat['result']['samples'])
        self.assertEqual(first['result']['observationDigest'], alternative['result']['observationDigest'])
        bundle = self.request('/runs/' + first['id'] + '/export')
        with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
            prefix = first['id'] + '/'
            manifest = json.loads(archive.read(prefix + 'manifest.json'))
            for name, checksum in manifest['files'].items():
                self.assertEqual(hashlib.sha256(archive.read(prefix + name)).hexdigest(), checksum)
            self.assertIn('sourceKind', manifest)
            self.assertIn('report.md', manifest['files'])
        (self.store.directory(first['id']) / 'metrics.json').write_text('{}')
        with self.assertRaises(urllib.error.HTTPError) as rejected:
            self.request('/runs/' + first['id'] + '/export')
        self.assertEqual(rejected.exception.code, 400)

    def test_02_invalid_requests_do_not_create_runs(self):
        before = len(self.store.list())
        for payload in ({'seed': True}, {'delayMs': float('nan')}, {'algorithm': 'oracle'}, {'durationS': 1}):
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                self.request('/runs', payload)
            self.assertEqual(rejected.exception.code, 400)
        with self.assertRaises(urllib.error.HTTPError) as rejected:
            self.request('/runs', {}, {'Origin': 'https://unrelated.example'})
        self.assertEqual(rejected.exception.code, 403)
        self.assertEqual(len(self.store.list()), before)

    def test_03_cancel_persists_terminal_state(self):
        run = self.request('/runs', {'durationS': 90, 'delayMs': 600, 'algorithm': 'timestamp_replay'})
        cancelled = self.request('/runs/' + run['id'] + '/cancel', {})
        self.assertEqual(cancelled['state'], 'cancelled')
        time.sleep(.2)
        self.assertEqual(self.request('/runs/' + run['id'])['state'], 'cancelled')
        with self.assertRaises(urllib.error.HTTPError) as rejected:
            self.request('/runs/' + run['id'] + '/export')
        self.assertEqual(rejected.exception.code, 409)

    def test_04_import_requires_both_trajectories(self):
        with self.assertRaises(urllib.error.HTTPError) as rejected:
            self.request('/import-evaluation', {'referenceText': '0 0 0 0\n1 1 0 0'})
        self.assertEqual(rejected.exception.code, 400)

    def test_05_import_evaluates_real_supplied_samples(self):
        reference = 't,x,y,z\n0,0,0,0\n0.1,1,0,0\n0.2,2,0,0\n0.3,3,0,0'
        estimate = 't,x,y,z\n0,0,1,0\n0.1,1,1,0\n0.2,2,1,0\n0.3,3,1,0'
        result = self.complete(self.request('/import-evaluation', {
            'name': 'analytic-offset-test', 'referenceText': reference, 'estimateText': estimate,
            'alignment': 'none', 'failureThresholdM': .5}))
        self.assertEqual(result['sourceKind'], 'imported_trajectory')
        self.assertAlmostEqual(result['result']['metrics']['rmseM'], 1.0)
        self.assertIsNone(result['result']['metrics']['p95ComputeMs'])

    def test_06_public_reference_is_not_an_estimate(self):
        listing = self.request('/datasets')['datasets']
        self.assertGreaterEqual(len(listing), 1)
        record = listing[0]
        preview = self.request('/datasets/' + record['id'])
        self.assertFalse(record['hasEstimate'])
        self.assertEqual(record['sourceKind'], 'public_reference_only')
        self.assertLessEqual(len(preview['points']), 800)
        self.assertNotIn('metrics', preview)


if __name__ == '__main__':
    unittest.main()
