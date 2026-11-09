"""Disposable survey-ledger/integrity fixtures, not recorded AirSim scene proof.

The sourceMode exercises the production recorded-source gate; all image, depth,
camera and body samples here are explicitly synthetic and never call AirSim.
"""
import copy
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
import uuid

import numpy as np
from PIL import Image

from autms_runtime.artifacts import sha256
from autms_runtime.configuration import capture_context, resolve_configuration
from autms_runtime.data_lock import lock_available
from autms_runtime.engine import Runtime
from autms_runtime.geometry import intrinsics
from autms_runtime.idle_upgrade import validate_health
from autms_runtime.server import handler
from autms_runtime.store import Conflict
from autms_runtime.survey_geometry import build_geometry
from autms_runtime.surveys import GeometrySurveys, MAX_ARTIFACT_BYTES, MAX_SURVEYS_PER_MISSION


ROOT = Path(__file__).resolve().parents[1]


class GeometrySurveyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.runtime = Runtime(ROOT, self.temp.name,
                               capture=Mock(side_effect=AssertionError('No capture is authorized in these tests')))
        if not hasattr(self.runtime, 'surveys'):
            self.runtime.surveys = GeometrySurveys(self.runtime)
        self.surveys = self.runtime.surveys
        self.runner_calls = []
        self.surveys.runner = self.geometry_runner
        self.mid, self.oid = self.finished_mission()

    def tearDown(self):
        self.runtime.close()
        self.temp.cleanup()

    def geometry_runner(self, data):
        self.runner_calls.append(copy.deepcopy(data))
        frames = []
        for packet in data['sources']:
            depth = np.load(packet['depthRef'], allow_pickle=False)
            geometry = build_geometry(packet, depth, dict(maxPoints=32, candidateVolumes=data['candidateVolumes']))
            frames.append(dict(observationId=packet['observationId'], geometry=geometry))
        return dict(frames=frames)

    def finished_mission(self):
        # Freeze the genuine region/configuration schema with a small sensor so
        # the fixture and capture_context describe the exact saved PNG and NPY.
        profile = resolve_configuration(ROOT, 'city_local_geometry_shadow_v1')
        profile['sensor'].update(width=21, height=21)
        with patch('autms_runtime.engine.resolve_configuration', return_value=profile):
            created = self.runtime.create(dict(text='施工路口', parser='offline',
                runConfigId=profile['id'], budget=dict(maxObservations=2)))
        record, started = self.runtime.store.start(created['id'])
        self.assertTrue(started)
        oid = self.add_observation(record['id'])
        self.runtime.store.change(record['id'], 'synthetic_collection_finished', state='unconfirmed',
            captureLifecycle=dict(state='exited', exitConfirmed=True))
        self.runtime.store.release(record['id'])
        return record['id'], oid

    def add_observation(self, mid):
        record = self.runtime.store.get(mid)
        context = capture_context(record)
        oid = 'obs-' + uuid.uuid4().hex
        folder = self.runtime.store.root/'missions'/mid/'observations'/oid
        folder.mkdir(parents=True)
        width, height = context['sensor']['width'], context['sensor']['height']
        image, depth = folder/'rgb.png', folder/'depth_planar.npy'
        Image.new('RGB', (width, height), color=(35, 50, 75)).save(image)
        np.save(depth, np.full((height, width), 10., dtype=np.float32), allow_pickle=False)
        received = time.monotonic_ns()
        body = dict(available=True, source='getMultirotorState.kinematics_estimated', frame='airsim_ned',
            pose=dict(x=0., y=0., z=-.2), orientation=dict(w=1., x=0., y=0., z=0.),
            sensorTimestampNs='1000000000', receivedMonotonicNs=received,
            requestStartedMonotonicNs=received-1, timestampDeltaToRgbNs=0,
            linearVelocity=dict(x=0., y=0., z=0.), landedState=0, synchronizedWithImage=False)
        packet = dict(context, schemaVersion='3.0', observationId=oid, sourceMode='airsim_live',
            clockSessionId='synthetic-survey-fixture', clockDomain='airsim_sensor_ns+host_monotonic_ns',
            sensorTimestampNs='1000000000', depthTimestampNs='1000000000', sensorSkewNs=0,
            receivedMonotonicNs=received, requestStartedMonotonicNs=received-1, requestDurationNs=1,
            pose=dict(x=0., y=0., z=-1.5), orientation=dict(w=1., x=0., y=0., z=0.),
            depthPose=dict(x=0., y=0., z=-1.5), depthOrientation=dict(w=1., x=0., y=0., z=0.),
            poseSource='rgb_image_response', frame='airsim_ned',
            bodyEstimateBefore=copy.deepcopy(body), bodyEstimateAfter=copy.deepcopy(body),
            cameraExtrinsics=dict(state='unknown', reason='synthetic_not_calibrated'),
            captureTiming=dict(startedMonotonicNs=received-2, imagesReceivedMonotonicNs=received,
                               stateReadsSynchronizedWithImage=False),
            sensorProfileCheck=dict(matched=True, cameraName=context['sensor']['cameraName'],
                                    vehicleName=context['sensor']['vehicleName']),
            intrinsics=intrinsics(width, height, context['sensor']['horizontalFovDegrees']),
            depth=dict(available=True, type='DepthPlanar', width=width, height=height,
                       registeredShape=True, validFraction=1.),
            imageRef=str(image), depthRef=str(depth), sha256=sha256(image), depthSha256=sha256(depth),
            geometryInputCheck=dict(eligible=True, reasons=[]), calibration='not_calibrated',
            captureRequestId='synthetic-request-'+uuid.uuid4().hex, evidenceState='unknown', landedState=0)
        # Capture metadata is allowed to be a subset of the canonical event.
        metadata = folder/'metadata.json'
        metadata.write_text(json.dumps(packet, ensure_ascii=False, allow_nan=False), encoding='utf-8')
        packet['artifactBytes'] = image.stat().st_size+depth.stat().st_size+metadata.stat().st_size
        usage = dict(record['usage'])
        for field in ('sensorFrameRequests', 'sensorFramesPersisted', 'acceptedObservations'):
            usage[field] += 1
        usage['artifactBytes'] += packet['artifactBytes']
        self.runtime.store.change(mid, 'observation_captured', packet,
            observationCount=record['observationCount']+1, latestObservation=packet, usage=usage)
        return oid

    def request(self, request_id='survey-request-0001', ids=None):
        return dict(clientRequestId=request_id, observationIds=ids or [self.oid])

    def create(self, request_id='survey-request-0001', ids=None):
        return self.surveys.create(self.mid, self.request(request_id, ids))

    def review_payload(self, record, **changes):
        return dict(dict(reviewer='Synthetic reviewer', verdict='needs_more_evidence',
                         comment='Need independent corridor and camera calibration evidence.',
                         evidenceSha256=record['artifactSha256']), **changes)

    def dossier_path(self, record):
        return self.runtime.store.root/'missions'/self.mid/'surveys'/record['id']/'dossier.json'

    def source_path(self, kind='depth'):
        packet = self.runtime.store.get(self.mid)['latestObservation']
        return Path(packet[{'depth': 'depthRef', 'image': 'imageRef'}[kind]])

    def event_count(self, kind):
        return sum(e['eventType'] == kind for e in self.runtime.store.events(self.mid))

    def test_dossier_has_independent_usage_provenance_and_no_mission_mutation(self):
        before = copy.deepcopy(self.runtime.store.get(self.mid))
        region = copy.deepcopy(before['contract']['runConfiguration']['regionSnapshot'])
        record = self.create()
        detail = self.surveys.detail(self.mid, record['id'])
        dossier = detail['dossier']
        self.assertEqual(record['state'], 'ready')
        self.assertEqual(record['usage']['buildRequests'], 1)
        self.assertEqual(record['usage']['sourceObservationsRequested'], 1)
        self.assertEqual(record['usage']['artifactBytes'], self.dossier_path(record).stat().st_size)
        self.assertLessEqual(record['usage']['artifactBytes'], 2*1024*1024)
        self.assertEqual(record['budget']['maxArtifactBytes'], MAX_ARTIFACT_BYTES)
        self.assertEqual(record['artifactSha256'], sha256(self.dossier_path(record)))
        for key in ('runConfigDigest', 'regionDigest', 'runId', 'inputDigest'):
            self.assertEqual(dossier[key], record[key])
        self.assertEqual(dossier['runConfigDigest'], before['contract']['runConfigDigest'])
        self.assertEqual(dossier['regionSnapshot'], region)
        refs = dossier['sourceArtifacts'][0]
        self.assertEqual(refs['observationId'], self.oid)
        for kind in ('image', 'depth', 'metadata'):
            self.assertEqual(refs[kind+'Sha256'], sha256(refs[kind+'Ref']))
        self.assertEqual(dossier['observations'][0]['bodyEstimateAfter']['pose']['z'], -.2)
        self.assertEqual(dossier['frames'][0]['geometry']['camera']['pose']['z'], -1.5)
        for item in (record, dossier, dossier['frames'][0]['geometry']):
            self.assertIs(item['executionEligible'], False)
            self.assertIs(item['controlApplied'], False)
        self.assertIs(record['acceptedAsCompletionEvidence'], False)
        self.surveys.review(self.mid, record['id'], self.review_payload(record))
        self.assertEqual(self.runtime.store.get(self.mid), before)
        self.runtime.capture.assert_not_called()

    @unittest.skipUnless((ROOT/'.venv-perception/Scripts/python.exe').is_file(), 'Independent numpy environment required')
    def test_actual_independent_worker_builds_integrity_checked_dossier(self):
        self.surveys.runner = self.surveys.run_worker
        record = self.create()
        dossier = self.surveys.detail(self.mid, record['id'])['dossier']
        self.assertEqual(record['state'], 'ready')
        self.assertEqual(dossier['frames'][0]['observationId'], self.oid)
        self.assertEqual(dossier['frames'][0]['geometry']['depthStatistics']['validPixelCount'], 441)
        self.assertLessEqual(len(dossier['frames'][0]['geometry']['surfacePoints']), 750)

    def test_same_request_is_idempotent_during_and_after_concurrent_build(self):
        entered, release = threading.Event(), threading.Event()
        def blocked(data):
            entered.set()
            if not release.wait(5):
                raise AssertionError('Test runner release timed out')
            return self.geometry_runner(data)
        self.surveys.runner = blocked
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.create)
            try:
                self.assertTrue(entered.wait(3))
                duplicate = pool.submit(self.create).result(timeout=2)
                self.assertEqual(duplicate['state'], 'building')
                self.assertEqual(len(self.surveys.pending()), 1)
                self.assertFalse(self.surveys.finished.is_set())
            finally:
                release.set()
            ready = first.result(timeout=5)
        self.assertEqual(duplicate['id'], ready['id'])
        self.assertEqual(self.create()['id'], ready['id'])
        self.assertEqual(len(self.runner_calls), 1)
        self.assertEqual(len(self.surveys.list(self.mid)), 1)
        self.assertEqual(self.event_count('geometry_survey_requested'), 1)
        self.assertEqual(self.surveys.pending(), [])
        self.assertTrue(self.surveys.finished.is_set())

    def test_reusing_request_id_for_different_source_selection_is_rejected(self):
        first = self.create()
        second_oid = self.add_observation(self.mid)
        with self.assertRaises(Conflict):
            self.create(ids=[second_oid])
        self.assertEqual(len(self.runner_calls), 1)
        self.assertEqual(self.surveys.get(self.mid, first['id'])['state'], 'ready')

    def test_semaphore_rejects_second_request_without_new_charge_or_queue(self):
        entered, release = threading.Event(), threading.Event()
        def blocked(data):
            entered.set()
            if not release.wait(5):
                raise AssertionError('Test runner release timed out')
            return self.geometry_runner(data)
        self.surveys.runner = blocked
        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(self.create)
            try:
                self.assertTrue(entered.wait(3))
                with self.assertRaises(Conflict):
                    self.create('survey-request-0002')
                self.assertEqual(len(self.surveys.list(self.mid)), 1)
                self.assertEqual(self.event_count('geometry_survey_requested'), 1)
            finally:
                release.set()
            first.result(timeout=5)
        self.assertEqual(len(self.runner_calls), 1)

    def test_building_job_is_exposed_in_health_and_prevents_upgrade(self):
        entered, release = threading.Event(), threading.Event()
        def blocked(data):
            entered.set()
            if not release.wait(5):
                raise AssertionError('Test runner release timed out')
            return self.geometry_runner(data)
        def health():
            response = {}
            request = object.__new__(handler(self.runtime))
            request.command, request.path = 'GET', '/api/runtime/health'
            request.reply = lambda status, data: response.update(status=status, data=data)
            request.dispatch()
            self.assertEqual(response['status'], 200)
            return response['data']
        self.surveys.runner = blocked
        with ThreadPoolExecutor(max_workers=1) as pool:
            build = pool.submit(self.create)
            try:
                self.assertTrue(entered.wait(3))
                busy = health()
                self.assertEqual(busy['surveyPending'], self.surveys.pending())
                self.assertEqual(len(busy['surveyPending']), 1)
                self.assertIs(busy['capabilities']['geometrySurvey'], True)
                with self.assertRaises(ValueError):
                    validate_health(ROOT, 'runtime', busy)
            finally:
                release.set()
            build.result(timeout=5)
        idle = health()
        self.assertEqual(idle['surveyPending'], [])
        validate_health(ROOT, 'runtime', idle)

    def test_close_retains_data_lock_until_active_build_has_finished(self):
        entered, release = threading.Event(), threading.Event()
        def blocked(data):
            entered.set()
            if not release.wait(5):
                raise AssertionError('Test runner release timed out')
            return self.geometry_runner(data)
        self.surveys.runner = blocked
        with ThreadPoolExecutor(max_workers=1) as pool:
            build = pool.submit(self.create)
            try:
                self.assertTrue(entered.wait(3))
                # Exercise the timeout branch immediately; no 18-second sleep.
                with patch.object(self.surveys.finished, 'wait', return_value=False):
                    self.runtime.close()
                self.assertTrue(self.runtime.closed.is_set())
                self.assertIsNotNone(self.runtime.root_lock.file)
                self.assertFalse(lock_available(self.runtime.store.root/'runtime.lock'))
            finally:
                release.set()
            with self.assertRaises(Conflict):
                build.result(timeout=5)
        self.assertEqual(self.surveys.list(self.mid)[0]['state'], 'interrupted')
        self.assertEqual(self.surveys.pending(), [])
        self.runtime.close()
        self.assertIsNone(self.runtime.root_lock.file)

    def test_failed_request_remains_charged_and_retry_does_not_replay_runner(self):
        failure = Mock(side_effect=ValueError('Synthetic read failure'))
        self.surveys.runner = failure
        before = copy.deepcopy(self.runtime.store.get(self.mid))
        with self.assertRaisesRegex(ValueError, 'Synthetic read failure'):
            self.create()
        failed = self.surveys.list(self.mid)[0]
        self.assertEqual(failed['state'], 'failed')
        self.assertEqual(failed['usage']['buildRequests'], 1)
        self.assertEqual(failed['usage']['sourceObservationsRequested'], 1)
        self.assertEqual(failed['usage']['artifactBytes'], 0)
        self.assertEqual(self.create()['id'], failed['id'])
        self.assertEqual(failure.call_count, 1)
        self.assertEqual(self.runtime.store.get(self.mid), before)
        self.assertEqual(self.surveys.pending(), [])
        self.assertTrue(self.surveys.finished.is_set())
        with self.assertRaises(Conflict):
            self.surveys.detail(self.mid, failed['id'])

    def test_twelve_request_limit_counts_failed_builds(self):
        failure = Mock(side_effect=ValueError('Synthetic read failure'))
        self.surveys.runner = failure
        self.assertEqual(MAX_SURVEYS_PER_MISSION, 12)
        for i in range(12):
            with self.assertRaises(ValueError):
                self.create('survey-request-%04d' % i)
        with self.assertRaises(Conflict):
            self.create('survey-request-9999')
        self.assertEqual(failure.call_count, 12)
        self.assertEqual(len(self.surveys.list(self.mid)), 12)
        self.assertEqual(self.event_count('geometry_survey_requested'), 12)

    def test_two_megabyte_dossier_bound_fails_without_registered_artifact(self):
        def oversized(data):
            result = self.geometry_runner(data)
            result['frames'][0]['geometry']['syntheticPadding'] = 'x'*(MAX_ARTIFACT_BYTES+1)
            return result
        self.surveys.runner = oversized
        with self.assertRaisesRegex(ValueError, 'byte budget'):
            self.create()
        failed = self.surveys.list(self.mid)[0]
        self.assertEqual(failed['state'], 'failed')
        self.assertEqual(failed['usage']['buildRequests'], 1)
        self.assertFalse(self.dossier_path(failed).exists())

    def test_journal_export_failure_after_reservation_does_not_leave_live_building_job(self):
        with patch.object(self.runtime.store, 'export', side_effect=OSError('Synthetic journal unavailable')):
            with self.assertRaises(OSError):
                self.create()
        failed = self.surveys.list(self.mid)[0]
        self.assertEqual(failed['state'], 'failed')
        self.assertEqual(failed['usage']['buildRequests'], 1)
        self.assertEqual(self.surveys.pending(), [])
        self.assertEqual(self.runner_calls, [])
        self.assertEqual(self.create()['id'], failed['id'])
        self.assertTrue(self.surveys.finished.is_set())
        self.assertTrue(self.surveys.slot.acquire(blocking=False))
        self.surveys.slot.release()

    def test_dossier_write_or_atomic_rename_failure_is_charged_without_replay(self):
        write_bytes, replace = Path.write_bytes, Path.replace
        def cannot_write(path, value):
            if path.name == 'dossier.tmp':
                raise OSError('Synthetic dossier write failure')
            return write_bytes(path, value)
        def cannot_rename(path, target):
            if path.name == 'dossier.tmp':
                raise OSError('Synthetic dossier rename failure')
            return replace(path, target)
        for index, (method, failure) in enumerate((('write_bytes', cannot_write), ('replace', cannot_rename))):
            with self.subTest(failure=method):
                request_id = 'survey-file-failure-%d' % index
                with patch.object(Path, method, failure):
                    with self.assertRaises(OSError):
                        self.create(request_id)
                failed = self.surveys.list(self.mid)[0]
                self.assertEqual(failed['state'], 'failed')
                self.assertEqual(failed['usage']['buildRequests'], 1)
                self.assertFalse(self.dossier_path(failed).exists())
                self.assertEqual(self.create(request_id)['id'], failed['id'])
                self.assertEqual(self.surveys.pending(), [])
                self.assertTrue(self.surveys.finished.is_set())
        self.assertEqual(len(self.runner_calls), 2)

    def test_corrupted_sources_fail_create_before_charge(self):
        for path in (self.source_path('image'), self.source_path(), self.source_path().parent/'metadata.json'):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.write_bytes(b'corrupted-source')
                try:
                    with self.assertRaises(ValueError):
                        self.create()
                finally:
                    path.write_bytes(original)
        self.assertEqual(self.runner_calls, [])
        self.assertEqual(self.surveys.list(self.mid), [])

    def test_corrupted_source_or_dossier_cannot_be_read_or_reviewed(self):
        record = self.create()
        for path in (self.source_path('image'), self.source_path(),
                     self.source_path().parent/'metadata.json', self.dossier_path(record)):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.write_bytes(b'corrupted-artifact')
                try:
                    with self.assertRaises(ValueError):
                        self.surveys.detail(self.mid, record['id'])
                    with self.assertRaises(ValueError):
                        self.surveys.review(self.mid, record['id'], self.review_payload(record))
                finally:
                    path.write_bytes(original)
        self.assertEqual(self.surveys.get(self.mid, record['id'])['reviews'], [])

    def test_source_change_during_worker_is_detected_and_not_replayed(self):
        source = self.source_path()
        original = source.read_bytes()
        def changed(data):
            result = self.geometry_runner(data)
            source.write_bytes(original+b'changed')
            return result
        self.surveys.runner = changed
        try:
            with self.assertRaises(ValueError):
                self.create()
        finally:
            source.write_bytes(original)
        failed = self.surveys.list(self.mid)[0]
        self.assertEqual(failed['state'], 'failed')
        self.assertFalse(self.dossier_path(failed).exists())
        self.assertEqual(self.create()['id'], failed['id'])
        self.assertEqual(len(self.runner_calls), 1)

    def test_configuration_provenance_mismatch_rejected_before_processing(self):
        with self.runtime.store.connect() as db:
            seq, raw = db.execute("SELECT seq,payload FROM events WHERE mission_id=? AND kind='observation_captured'",
                                  (self.mid,)).fetchone()
            altered = json.loads(raw)
            altered['sensorVersion'] = 'foreign-sensor-version'
            db.execute('UPDATE events SET payload=? WHERE seq=?', (json.dumps(altered), seq))
        with self.assertRaisesRegex(ValueError, 'configuration mismatch'):
            self.create()
        self.assertEqual(self.runner_calls, [])
        self.assertEqual(self.surveys.list(self.mid), [])

    def test_frozen_configuration_corruption_invalidates_detail_and_review(self):
        record = self.create()
        contract = copy.deepcopy(self.runtime.store.get(self.mid)['contract'])
        # Keep the old digest string but corrupt the profile that it commits to.
        contract['runConfiguration']['sensor']['horizontalFovDegrees'] = 80
        self.runtime.store.change(self.mid, 'synthetic_frozen_configuration_corruption', contract=contract)
        with self.assertRaises(ValueError):
            self.surveys.detail(self.mid, record['id'])
        with self.assertRaises(ValueError):
            self.surveys.review(self.mid, record['id'], self.review_payload(record))
        self.assertEqual(self.surveys.get(self.mid, record['id'])['reviews'], [])

    def test_unfinished_mission_or_unreleased_capture_slot_cannot_start_survey(self):
        for state in ('draft', 'running', 'paused'):
            with self.subTest(state=state):
                self.runtime.store.change(self.mid, 'synthetic_unfinished_state', state=state)
                with self.assertRaises(Conflict):
                    self.create()
        self.runtime.store.change(self.mid, 'synthetic_finished_state', state='unconfirmed')
        with self.runtime.store.connect() as db:
            db.execute('INSERT INTO control_lease VALUES(1,?)', (self.mid,))
        try:
            with self.assertRaises(Conflict):
                self.create()
        finally:
            self.runtime.store.release(self.mid)
        self.assertEqual(self.runner_calls, [])
        self.assertEqual(self.surveys.list(self.mid), [])

    def test_requests_and_approval_verdicts_reject_authority_or_path_overrides(self):
        for payload in ({'clientRequestId': 'short'}, {'observationIds': []},
                        {'observationIds': [self.oid]*2}, {'observationIds': [self.oid]*7},
                        {'observationIds': [self.oid], 'depthRef': 'elsewhere.npy'},
                        {'observationIds': [self.oid], 'executionEligible': True},
                        {'observationIds': [self.oid], 'regionSnapshot': {}}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.surveys.create(self.mid, payload)
        record = self.create()
        for verdict in ('approve', 'approved', 'clear', 'supported', 'flight_allowed'):
            with self.subTest(verdict=verdict), self.assertRaises(ValueError):
                self.surveys.review(self.mid, record['id'], self.review_payload(record, verdict=verdict))
        with self.assertRaises(ValueError):
            self.surveys.review(self.mid, record['id'], dict(self.review_payload(record), executionEligible=True))
        self.assertEqual(self.surveys.get(self.mid, record['id'])['reviews'], [])

    def test_review_is_bound_to_artifact_hash_and_duplicate_is_idempotent(self):
        record = self.create()
        with self.assertRaises(Conflict):
            self.surveys.review(self.mid, record['id'], self.review_payload(record, evidenceSha256='0'*64))
        payload = self.review_payload(record, reviewer='  Synthetic reviewer  ', comment='  Need another view.  ')
        first = self.surveys.review(self.mid, record['id'], payload)
        second = self.surveys.review(self.mid, record['id'], payload)
        self.assertEqual(first, second)
        self.assertEqual(len(second['reviews']), 1)
        opinion = second['reviews'][0]
        self.assertEqual(opinion['reviewer'], 'Synthetic reviewer')
        self.assertEqual(opinion['comment'], 'Need another view.')
        self.assertEqual(opinion['regionDigest'], record['regionDigest'])
        self.assertEqual(opinion['evidenceSha256'], record['artifactSha256'])
        self.assertEqual(opinion['scope'], 'dossier_only_no_flight_authority')
        self.assertEqual(self.event_count('geometry_survey_reviewed'), 1)
        rejected = self.surveys.review(self.mid, record['id'], self.review_payload(record, verdict='reject'))
        self.assertEqual(len(rejected['reviews']), 2)
        self.assertFalse(rejected['executionEligible'])

    def test_review_text_and_history_bounds_are_enforced(self):
        record = self.create()
        for changes in (dict(reviewer=' '), dict(reviewer='x'*81), dict(comment=' '), dict(comment='x'*2001)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.surveys.review(self.mid, record['id'], self.review_payload(record, **changes))
        for index in range(20):
            reviewed = self.surveys.review(self.mid, record['id'],
                                          self.review_payload(record, comment='Evidence question %d' % index))
        self.assertEqual(len(reviewed['reviews']), 20)
        with self.assertRaises(Conflict):
            self.surveys.review(self.mid, record['id'], self.review_payload(record, comment='Question 21'))
        duplicate = self.surveys.review(self.mid, record['id'],
                                        self.review_payload(record, comment='Evidence question 0'))
        self.assertEqual(len(duplicate['reviews']), 20)

    def test_other_mission_cannot_read_review_or_select_foreign_source(self):
        record = self.create()
        other_mid, other_oid = self.finished_mission()
        with self.assertRaises(ValueError):
            self.surveys.detail(other_mid, record['id'])
        with self.assertRaises(ValueError):
            self.surveys.review(other_mid, record['id'], self.review_payload(record))
        with self.assertRaises(ValueError):
            self.create('survey-request-foreign', ids=[other_oid])
        self.assertEqual(self.surveys.list(other_mid), [])
        self.assertEqual(len(self.runner_calls), 1)

    def test_interrupted_build_is_recovered_without_source_reads_or_artifact_adoption(self):
        sid = 'survey-'+uuid.uuid4().hex
        mission = self.runtime.store.get(self.mid)
        record = dict(id=sid, missionId=self.mid, clientRequestId='recovered-request', state='building',
                      runId=mission['runId'], runConfigDigest=mission['contract']['runConfigDigest'],
                      regionDigest=mission['contract']['runConfiguration']['regionDigest'],
                      usage=dict(buildRequests=1, artifactBytes=0), reviews=[])
        with self.runtime.store.connect() as db:
            db.execute('INSERT INTO geometry_surveys VALUES(?,?,?,?,?)',
                       (sid, self.mid, record['clientRequestId'], 'building', json.dumps(record)))
        orphan = self.dossier_path(record)
        orphan.parent.mkdir(parents=True)
        orphan.write_text('{"unregistered": true}', encoding='utf-8')
        self.source_path().write_bytes(b'corrupt-source-must-not-be-read')
        with patch('autms_runtime.surveys.sources', side_effect=AssertionError('Recovery must never process sources')):
            recovered = GeometrySurveys(self.runtime)
            again = GeometrySurveys(self.runtime)
        current = recovered.get(self.mid, sid)
        self.assertEqual(current['state'], 'interrupted')
        self.assertEqual(current['usage'], record['usage'])
        self.assertEqual(again.get(self.mid, sid), current)
        self.assertEqual(recovered.pending(), [])
        self.assertEqual(self.event_count('geometry_survey_interrupted'), 1)
        self.assertEqual(orphan.read_text(encoding='utf-8'), '{"unregistered": true}')
        self.assertEqual(self.runner_calls, [])
        with self.assertRaises(Conflict):
            recovered.detail(self.mid, sid)


if __name__ == '__main__':
    unittest.main()
