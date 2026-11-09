"""Offline synthetic fixtures only; never contributes real reference evidence."""
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
import cv2
import numpy as np

spec = importlib.util.spec_from_file_location('visual', Path(__file__).resolve().parents[1] / 'bff/visual_evidence.py')
visual = importlib.util.module_from_spec(spec)
spec.loader.exec_module(visual)


class VisualTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / 'observations').mkdir()
        self.pattern = np.random.RandomState(42).randint(0, 256, (240, 320), dtype=np.uint8)

    def tearDown(self):
        self.temp.cleanup()

    def record(self, oid, split='reference', session='ref', scene='v1', approved=True, image=None):
        folder = self.root / 'observations' / oid
        folder.mkdir()
        data = cv2.imencode('.png', self.pattern if image is None else image)[1].tobytes()
        (folder / 'image.png').write_bytes(data)
        record = dict(observationId=oid, candidatePoiId='poi', split=split, sessionId=session,
                      sceneVersion=scene, acquisitionRunId=session, sha256=hashlib.sha256(data).hexdigest(),
                      quality=dict(width=320, height=240),
                      review=dict(state='approved' if approved else 'pending', roi=[0, 0, 320, 240]))
        visual.write_json(folder / 'metadata.json', record)
        return folder / 'image.png'

    def test_matching_and_blank(self):
        a = self.record('a')
        b = self.record('b', image=np.zeros((240, 320), dtype=np.uint8))
        self.assertGreater(visual.compare_images(a, a)['inliers'], 8)
        self.assertEqual(visual.compare_images(a, b)['inliers'], 0)

    def test_exclusion_and_unknown(self):
        self.record('query', split='query', session='query')
        self.record('pending', approved=False)
        self.record('duplicate')
        self.record('session', session='query')
        self.record('scene', scene='v2')
        result = visual.verify(self.root, 'query', 'poi')
        self.assertEqual(result['state'], 'unknown')
        self.assertFalse(result['verified'])
        self.assertEqual(result['candidates'], [])
        self.assertEqual({e['reason'] for e in result['excluded']},
                         {'duplicate_image', 'same_capture_session', 'scene_version_mismatch'})

    def test_strong_match_still_not_completion(self):
        self.record('ref')
        shifted = np.roll(self.pattern, 4, axis=1)
        self.record('query', split='query', session='query', image=shifted)
        result = visual.verify(self.root, 'query', 'different-poi')
        self.assertGreater(result['candidates'][0]['inliers'], 8)
        self.assertIn('requested_target_disagrees', result['reasonCodes'])
        self.assertIn('uncalibrated_local_feature_baseline', result['reasonCodes'])
        self.assertFalse(result['verified'])

    def test_run_identity_cannot_be_changed_by_session_label(self):
        self.record('ref')
        self.record('query', split='query', session='different', image=np.roll(self.pattern, 4, axis=1))
        file = self.root / 'observations/query/metadata.json'
        data = json.loads(file.read_text())
        data['acquisitionRunId'] = 'ref'
        visual.write_json(file, data)
        result = visual.verify(self.root, 'query', 'poi')
        self.assertEqual(result['excluded'][0]['reason'], 'same_acquisition_run')
        data.pop('acquisitionRunId')
        visual.write_json(file, data)
        self.assertEqual(visual.verify(self.root, 'query', 'poi')['excluded'][0]['reason'], 'missing_acquisition_run')

    def test_review_and_integrity(self):
        image = self.record('ref', approved=False)
        with self.assertRaises(ValueError):
            visual.review(self.root, 'ref', 'tester', [-1, 0, 100, 100], True)
        reviewed = visual.review(self.root, 'ref', 'tester', [0, 0, 320, 240], True)
        self.assertEqual(reviewed['review']['state'], 'approved')
        self.assertTrue((image.parent / 'review_history.jsonl').exists())
        with self.assertRaises(ValueError):
            visual.verify(self.root, 'ref', 'poi')
        image.write_bytes(b'tampered')
        with self.assertRaises(ValueError):
            visual.load_record(self.root, 'ref')


if __name__ == '__main__':
    unittest.main(verbosity=2)
