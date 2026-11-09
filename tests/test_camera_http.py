"""Ground-camera HTTP/ownership checks; disposable data, no AirSim or flight."""
import copy
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import Mock, patch

from autms_runtime.camera_collection import PLAN
from autms_runtime.control_lock import workspace_lock, ControlBusy
from autms_runtime.engine import Runtime
from autms_runtime.idle_upgrade import validate_health
from autms_runtime.process_identity import identity
from autms_runtime.server import handler


ROOT = Path(__file__).resolve().parents[1]


class CameraHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.runtime = Runtime(ROOT, self.temp.name, capture=lambda record: None)
        self.runtime.executor_request = Mock(return_value={'requested': True})
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), handler(self.runtime))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = 'http://127.0.0.1:%s/api/runtime/' % self.server.server_port
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.runtime.threads.clear()
        self.runtime.close()
        self.temp.cleanup()

    def request(self, route, payload=None):
        req = urllib.request.Request(self.url + route,
            data=None if payload is None else json.dumps(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json'})
        try:
            with self.http.open(req, timeout=3) as reply:
                return reply.status, json.load(reply)
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def draft(self):
        return self.runtime.create(dict(text='前往施工路口', parser='offline'))

    def camera_job(self):
        mission = self.draft()
        job = self.runtime.store.reserve_camera(self.runtime.session, mission['id'], copy.deepcopy(list(PLAN)))
        self.runtime.store.change(mission['id'], 'camera_collection_reserved', cameraJobId=job['id'], state='failed')
        return mission, job

    def test_health_declares_camera_capability_and_active_reservation(self):
        status, empty = self.request('health')
        self.assertEqual(status, 200)
        self.assertTrue(empty['capabilities']['groundCameraCollection'])
        self.assertIsNone(empty['activeCameraJobId'])
        _, job = self.camera_job()
        status, occupied = self.request('health')
        self.assertEqual(status, 200)
        self.assertEqual(occupied['activeCameraJobId'], job['id'])

    def test_camera_job_reads_only_bound_mission_and_absence_is_null(self):
        mission, job = self.camera_job()
        status, payload = self.request('missions/%s/camera-job' % mission['id'])
        self.assertEqual(status, 200)
        self.assertEqual(payload['cameraJob']['id'], job['id'])
        other = self.draft()
        status, payload = self.request('missions/%s/camera-job' % other['id'])
        self.assertEqual((status, payload), (200, {'cameraJob': None}))
        self.runtime.store.change(other['id'], 'synthetic_bad_binding', cameraJobId=job['id'])
        status, _ = self.request('missions/%s/camera-job' % other['id'])
        self.assertEqual(status, 409)

    def test_fixed_collection_rejects_arbitrary_pose_or_budget_without_executor_call(self):
        for override in ({'yawDegrees': 90}, {'budget': {'maxSensorFrames': 99}}, {'missionId': 'old'}):
            with self.subTest(override=override):
                status, _ = self.request('camera-collections', override)
                self.assertEqual(status, 400)
        self.runtime.executor_request.assert_not_called()
        self.assertEqual(self.runtime.store.list(), [])

    def test_collection_endpoint_forwards_fixed_empty_payload(self):
        result = {'mission': {'id': 'synthetic'}, 'cameraJob': {'id': 'synthetic-camera'}}
        with patch.object(self.runtime.camera_collections, 'start', return_value=result) as start:
            status, payload = self.request('camera-collections', {})
        self.assertEqual((status, payload), (201, result))
        start.assert_called_once_with({})

    def test_recovery_without_job_and_pose_override_are_rejected(self):
        self.assertEqual(self.request('camera-recover', {})[0], 409)
        self.assertEqual(self.request('camera-recover', {'pose': {}})[0], 400)
        self.runtime.executor_request.assert_not_called()

    def test_recovery_rejects_live_capture_thread(self):
        mission, _ = self.camera_job()
        self.runtime.threads[mission['id']] = Mock(is_alive=Mock(return_value=True))
        status, payload = self.request('camera-recover', {})
        self.assertEqual(status, 409)
        self.assertIn('采集线程', payload['error'])
        self.runtime.executor_request.assert_not_called()

    def test_recovery_rejects_live_worker_generation(self):
        mission, _ = self.camera_job()
        self.runtime.store.change(mission['id'], 'synthetic_worker', captureLifecycle=dict(
            protocolVersion='1.0', state='ready', processIdentity=identity(os.getpid())))
        status, payload = self.request('camera-recover', {})
        self.assertEqual(status, 409)
        self.assertIn('capture_worker_alive', payload['error'])
        self.runtime.executor_request.assert_not_called()

    def test_recovery_only_queues_original_pose_restore(self):
        self.camera_job()
        self.assertEqual(self.request('camera-recover', {}), (200, {'requested': True}))
        self.runtime.executor_request.assert_called_once_with('camera/recover', {})


class CameraUpgradeOwnershipTests(unittest.TestCase):
    def test_active_camera_blocks_both_service_upgrade_guards(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, service in (('runtime', 'autms-research-runtime'), ('executor', 'autms-executor')):
                with self.subTest(service=name):
                    health = dict(service=service, workspace=folder, pid=123,
                        instanceId='synthetic', version='0.4.6', activeCameraJobId='camera-active',
                        connected=True, phase='idle', telemetry=dict(landed=True, apiControl=False, speed=0))
                    with self.assertRaises(ValueError):
                        validate_health(folder, name, health)

    def test_unresolved_camera_blocks_supported_legacy_writer_but_not_executor_recovery(self):
        with tempfile.TemporaryDirectory() as folder:
            marker = Path(folder) / 'research/mainline_20261020/runtime_data/camera_unresolved.json'
            marker.parent.mkdir(parents=True)
            marker.write_text('{}', encoding='utf-8')
            with self.assertRaises(ControlBusy):
                with workspace_lock(folder):
                    self.fail('Unresolved camera must block the legacy writer')
            with workspace_lock(folder, allow_unresolved=True):
                self.assertTrue(marker.exists())


if __name__ == '__main__':
    unittest.main()
