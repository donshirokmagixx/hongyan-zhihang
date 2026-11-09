"""P1.1 fault checks with temporary stores and synthetic AirSim; never move a vehicle."""
import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace as NS
import tempfile
import time
import unittest
from unittest.mock import patch

from autms_runtime.capture_worker import capture
from autms_runtime.configuration import (bind_configuration, capture_context, digest,
    resolve_configuration, VERSION_KEYS)
from autms_runtime.engine import Runtime
from autms_runtime.foresight import ForecastLedger
from autms_runtime.policy import validate_proposal
from autms_runtime.store import Conflict

ROOT = Path(__file__).resolve().parents[1]


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.runtime = Runtime(ROOT, self.temp.name, capture=self.fake_capture)

    def tearDown(self):
        self.runtime.close()
        self.temp.cleanup()

    def draft(self):
        return self.runtime.create(dict(text='施工路口', parser='offline', budget={'maxObservations': 1}))

    def fake_capture(self, record):
        return dict(capture_context(record), observationId='synthetic-config-test',
                    receivedMonotonicNs=time.monotonic_ns(), clockSessionId=self.runtime.session)

    def finished(self, mid):
        self.runtime.threads[mid].join(timeout=3)
        self.assertFalse(self.runtime.threads[mid].is_alive())
        return self.runtime.store.get(mid)

    def test_default_does_not_claim_80m_clearance_or_registered_home(self):
        mission = self.draft()
        contract = mission['contract']
        self.assertEqual(contract['mapVersion'], 'city_unreviewed_v1')
        self.assertEqual(contract['homeVersion'], 'home_unregistered_v1')
        self.assertEqual(contract['runConfigDigest'], digest(contract['runConfiguration']))
        self.assertFalse(mission['capabilities']['flight'])
        self.assertFalse(any('city_z80' in str(v) for v in contract.values()))

    def test_invalid_config_rejected_before_llm(self):
        with patch('autms_runtime.engine.parse_online') as model:
            for value in ('../../other', 'missing', '', 1, {}):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    self.runtime.create(dict(text='施工路口', runConfigId=value))
            model.assert_not_called()
        self.assertEqual(self.runtime.store.list(), [])

    def test_frozen_configuration_not_rebound_when_registry_changes(self):
        mission = self.draft()
        different = copy.deepcopy(mission['contract']['runConfiguration'])
        different['planVersion'] = 2
        with patch('autms_runtime.engine.resolve_configuration', return_value=different):
            with self.assertRaises(Conflict):
                self.runtime.start(mission['id'])
        self.assertEqual(self.runtime.store.get(mission['id']), mission)
        self.assertIsNone(self.runtime.store.active())

    def test_tampered_snapshot_and_legacy_draft_do_not_capture(self):
        mission = self.draft()
        corrupted = copy.deepcopy(mission)
        corrupted['contract']['runConfiguration']['sensor']['width'] = 320
        with self.assertRaises(ValueError):
            capture_context(corrupted)
        legacy = copy.deepcopy(mission['contract'])
        legacy['missionId'] = 'mission-' + 'e' * 32
        legacy.pop('runConfiguration')
        saved = self.runtime.store.create(legacy, 'shadow')
        with self.assertRaises(Conflict):
            self.runtime.start(saved['id'])
        self.assertEqual(self.runtime.store.get(saved['id']), saved)

    def test_wrong_capture_versions_and_boolean_epoch_fail_without_observation(self):
        for field, value in [('planVersion', 2), ('sensorVersion', 'other'), ('homeVersion', 'other'),
                             ('runConfigDigest', 'other'), ('commandVersion', 1), ('taskIndex', 1),
                             ('commandVersion', False)]:
            with self.subTest(field=field, value=value):
                self.runtime.capture = lambda r, k=field, v=value: dict(self.fake_capture(r), **{k: v})
                mission = self.draft()
                self.runtime.start(mission['id'])
                result = self.finished(mission['id'])
                self.assertEqual(result['state'], 'failed')
                self.assertEqual(result['observationCount'], 0)
                self.assertIn(field + '_mismatch', result['error'])

    def test_valid_context_reaches_shadow_decision_and_never_success(self):
        mission = self.draft()
        self.runtime.start(mission['id'])
        result = self.finished(mission['id'])
        decision = result['latestDecision']
        self.assertTrue(decision['filter']['accepted'])
        self.assertFalse(decision['controlApplied'])
        for field in VERSION_KEYS:
            self.assertEqual(decision[field], result['contract'][field])
        self.assertEqual(result['result']['mission_success'], 'unknown')


def vector(x=0, y=0, z=0):
    return NS(x_val=x, y_val=y, z_val=z)


class FakeAirSim:
    def __init__(self, width=640, height=360, fov=90, fail_body=False):
        self.calls = []
        self.fov, self.fail_body = fov, fail_body
        rotation = NS(w_val=1, x_val=0, y_val=0, z_val=0)
        common = dict(width=width, height=height, time_stamp=200,
                      camera_position=vector(100, 200, -4), camera_orientation=rotation)
        self.frames = [NS(**common, image_data_uint8=b'synthetic-png-no-flight'),
                       NS(**common, image_data_float=[5.] * (width * height))]
        self.rotation = rotation

    def ping(self):
        self.calls.append('ping')
        return True

    def getMultirotorState(self, vehicle_name):
        self.calls.append('body')
        if self.fail_body:
            raise RuntimeError('synthetic missing pose')
        timestamp = 100 if self.calls.count('body') == 1 else 300
        return NS(timestamp=timestamp, landed_state=0, kinematics_estimated=NS(
            position=vector(1, 2, -3), orientation=self.rotation, linear_velocity=vector()))

    def simGetImages(self, requests, vehicle_name):
        self.calls.append('images')
        return self.frames

    def simGetCameraInfo(self, camera_name, vehicle_name):
        self.calls.append('camera_info')
        return NS(fov=self.fov)


class CaptureAndGateTests(unittest.TestCase):
    def setUp(self):
        profile = resolve_configuration(ROOT)
        contract = bind_configuration(dict(taskVersion=1), profile)
        self.record = dict(id='mission-test', runId='run-test', contract=contract, commandVersion=0, taskIndex=0)
        self.context = capture_context(self.record)
        self.fake_module = NS(ImageType=NS(Scene=0, DepthPlanar=1), ImageRequest=lambda *a: a)

    def collect(self, folder, client):
        with patch.dict('sys.modules', {'airsim': self.fake_module}):
            return capture(folder, 'mission-test', 'run-test', 'test-clock', self.context, client)

    def test_body_and_camera_stay_distinct_and_bracketing_times_are_recorded(self):
        with tempfile.TemporaryDirectory() as folder:
            client = FakeAirSim()
            packet = self.collect(folder, client)
            self.assertEqual(client.calls, ['ping', 'body', 'images', 'camera_info', 'body'])
            self.assertEqual(packet['pose']['x'], 100)
            self.assertEqual(packet['bodyEstimateAfter']['pose']['x'], 1)
            self.assertEqual(packet['bodyEstimateBefore']['timestampDeltaToRgbNs'], -100)
            self.assertEqual(packet['bodyEstimateAfter']['timestampDeltaToRgbNs'], 100)
            self.assertFalse(packet['bodyEstimateAfter']['synchronizedWithImage'])
            self.assertEqual(packet['cameraExtrinsics']['state'], 'unknown')
            self.assertEqual(packet['schemaVersion'], '3.0')
            self.assertEqual(packet['mapVersion'], 'city_unreviewed_v1')
            metadata = json.loads((Path(packet['imageRef']).parent / 'metadata.json').read_text(encoding='utf-8'))
            self.assertEqual(packet, metadata)
            self.assertEqual(packet['sha256'], hashlib.sha256(Path(packet['imageRef']).read_bytes()).hexdigest())

    def test_sensor_size_and_fov_mismatch_do_not_create_observation(self):
        for kwargs in ({'width': 256, 'height': 144}, {'fov': 80}):
            with self.subTest(kwargs=kwargs), tempfile.TemporaryDirectory() as folder:
                with self.assertRaises(RuntimeError):
                    self.collect(folder, FakeAirSim(**kwargs))
                self.assertEqual(list(Path(folder).iterdir()), [])

    def test_missing_body_state_is_explicit_unknown_not_camera_substitution(self):
        with tempfile.TemporaryDirectory() as folder:
            packet = self.collect(folder, FakeAirSim(fail_body=True))
        self.assertFalse(packet['bodyEstimateAfter']['available'])
        self.assertNotIn('pose', packet['bodyEstimateAfter'])
        self.assertIsNone(packet['landedState'])
        proposal = dict(packet, waypoint=dict(x=1,y=2,z=-3), validUntilMonotonicNs=time.monotonic_ns()+1_000_000_000)
        calls = []
        result = validate_proposal(proposal, packet, dict(self.record['contract'], missionId='mission-test'),
                                   time.monotonic_ns(), path_is_free=lambda a,b: calls.append(a) or True)
        self.assertIn('fresh_body_estimate_required', result['reasons'])
        self.assertFalse(result['accepted'])
        self.assertEqual(calls, [])

    def test_waypoint_checker_uses_fresh_body_estimate_and_rejects_stale_versions(self):
        with tempfile.TemporaryDirectory() as folder:
            packet = self.collect(folder, FakeAirSim())
        now = time.monotonic_ns()
        proposal = dict(packet, waypoint=dict(x=2,y=2,z=-3), validUntilMonotonicNs=now+1_000_000_000)
        expected = dict(self.record['contract'], missionId='mission-test', runId='run-test', commandVersion=0, taskIndex=0)
        calls = []
        result = validate_proposal(proposal, packet, expected, now,
                                   path_is_free=lambda a,b: calls.append(a) or True)
        self.assertTrue(result['accepted'])
        self.assertEqual(calls, [dict(x=1.,y=2.,z=-3.)])
        self.assertEqual(result['executionMode'], 'shadow')
        for field in ('runId','commandVersion','taskIndex','sensorVersion','homeVersion','planVersion','runConfigDigest'):
            change = {field: 9 if field in ('commandVersion','taskIndex','planVersion') else 'other'}
            self.assertFalse(validate_proposal(dict(proposal, **change), packet, expected, now)['accepted'])
        self.assertFalse(validate_proposal(proposal, packet, dict(expected, commandVersion=1), now)['accepted'])
        packet['bodyEstimateAfter']['receivedMonotonicNs'] = now - 2_000_000_000
        self.assertIn('fresh_body_estimate_required', validate_proposal(proposal, packet, expected, now)['reasons'])

    def test_forecast_cannot_settle_across_sensor_home_or_command_epochs(self):
        packet = dict(self.context, clockSessionId='clock', observationId='obs-1', sensorTimestampNs='100')
        ledger = ForecastLedger()
        ledger.issue(packet, [1.,0.], 200, 'synthetic')
        future = dict(packet, sensorTimestampNs='200', observationId='obs-2')
        for field in ('sensorVersion','homeVersion','runConfigDigest','commandVersion','taskIndex'):
            changed = dict(future, **{field: 'other'})
            self.assertEqual(ledger.settle(changed, [1.,0.], 'synthetic'), [])
        self.assertEqual(len(ledger.settle(future, [1.,0.], 'synthetic')), 1)


if __name__ == '__main__':
    unittest.main()
