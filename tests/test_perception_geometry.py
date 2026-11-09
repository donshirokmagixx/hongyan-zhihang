"""Synthetic fixtures for geometry, provenance and bounded inference; not accuracy tests."""
import copy
import hashlib
import json
import math
from pathlib import Path
import tempfile
import threading
import time
import unittest

import numpy as np
from PIL import Image

from autms_runtime.dataset import export_rows, validate_splits
from autms_runtime.artifacts import perception_result
from autms_runtime.geometry import alignment, intrinsics, project, unproject
from autms_runtime.perception import Perception, Busy
from autms_runtime.semantics import Knowledge, parse_contract
from autms_runtime.store import Store

ROOT=Path(__file__).resolve().parents[1]


def camera():
    return dict(intrinsics=intrinsics(640,360,90),pose=dict(x=10,y=20,z=-80),
        orientation=dict(w=1,x=0,y=0,z=0),depth=dict(type='DepthPlanar',available=True,width=640,height=360),
        depthPose=dict(x=10,y=20,z=-80),depthOrientation=dict(w=1,x=0,y=0,z=0),sensorSkewNs=0)


class GeometryTests(unittest.TestCase):
    def test_optical_depth_is_not_ray_distance(self):
        c=camera()
        point=unproject(639,179.5,10,c)
        self.assertAlmostEqual(point['x'],20)
        self.assertGreater(math.dist(list(c['pose'].values()),list(point.values())),10)

    def test_projection_roundtrip_rotated_camera(self):
        c=camera()
        c['orientation']=dict(w=math.cos(math.pi/4),x=0,y=0,z=math.sin(math.pi/4))
        for u,v in ((0,0),(319.5,179.5),(639,359)):
            point=unproject(u,v,20,c)
            result=project(point,c)
            self.assertAlmostEqual(result['u'],u,places=6)
            self.assertAlmostEqual(result['v'],v,places=6)

    def test_downward_camera_rotates_forward_into_ned_down(self):
        c=camera()
        c['orientation']=dict(w=math.cos(math.pi/4),x=0,y=-math.sin(math.pi/4),z=0)
        self.assertAlmostEqual(unproject(319.5,179.5,10,c)['z'],-70)

    def test_bad_depth_and_pixels_rejected(self):
        for pixel,depth in (((-1,0),10),((0,0),float('nan')),((0,0),0),((640,0),10)):
            with self.assertRaises(ValueError):
                unproject(*pixel,depth,camera())

    def test_time_shape_and_pose_alignment(self):
        self.assertTrue(alignment(camera())['eligible'])
        for key,value in (('sensorSkewNs',30_000_000),('depthPose',dict(x=11,y=20,z=-80)),
                          ('sensorSkewNs',-1),('sensorSkewNs',None),('sensorSkewNs',float('nan')),
                          ('depth',dict(available=True,width=320,height=180))):
            bad=camera()
            bad[key]=value
            self.assertFalse(alignment(bad)['eligible'])


class FakeModels:
    def ready(self):
        return {'openclip':{'configured':True}}

    def infer(self,backend,image,queries):
        return dict(encoderVersion='synthetic-only',feature=[1.,0.],featureDimension=2,calibrated=False)


class PerceptionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=Store(self.temp.name)
        contract=parse_contract('施工路口',Knowledge(ROOT))
        m=self.store.create(contract,'shadow')
        self.mid=m['id']
        self.mission,_=self.store.start(self.mid)
        folder=Path(self.temp.name)/'missions'/self.mid/'observations'/'synthetic'
        folder.mkdir(parents=True)
        Image.new('RGB',(640,360)).save(folder/'rgb.png')
        np.save(folder/'depth.npy',np.full((360,640),10,dtype=np.float32))
        self.packet=dict(camera(),missionId=self.mid,runId=self.mission['runId'],observationId='synthetic',
            taskVersion=1,planVersion=1,sceneVersion='city_environ_v1',mapVersion='city_z80_v1',
            sensorVersion='synthetic-rgbd-v1',homeVersion='unregistered',runConfigId='synthetic-config',
            runConfigDigest='synthetic-config-hash',commandVersion=0,taskIndex=0,
            clockSessionId='test',sensorTimestampNs='100',receivedMonotonicNs=time.monotonic_ns(),sourceMode='synthetic_test',
            imageRef=str(folder/'rgb.png'),depthRef=str(folder/'depth.npy'),
            sha256=hashlib.sha256((folder/'rgb.png').read_bytes()).hexdigest(),
            depthSha256=hashlib.sha256((folder/'depth.npy').read_bytes()).hexdigest())
        self.store.change(self.mid,'observation_captured',self.packet)
        self.service=Perception(ROOT,self.store,FakeModels())

    def tearDown(self):
        self.temp.cleanup()

    def request(self,**changes):
        return dict(dict(missionId=self.mid,observationId='synthetic',backend='openclip'),**changes)

    def test_inference_is_diagnostic_and_export_has_no_labels(self):
        result=self.service.analyze(self.request())
        self.assertFalse(result['controlEligible'])
        self.assertEqual(result['visualGoalVerified'],'unknown')
        self.store.change(self.mid,'perception_diagnostic',result)
        self.store.change(self.mid,'perception_diagnostic',result)
        rows=export_rows(self.store,self.mid)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['split'],'unassigned')
        self.assertIsNone(rows[0]['futureEvidenceLabel'])
        for key in ('sensorVersion','homeVersion','runConfigId','runConfigDigest','commandVersion','taskIndex'):
            self.assertEqual(result[key], self.packet[key])
            self.assertEqual(rows[0][key], self.packet[key])

    def test_geometry_reads_only_hash_checked_depth(self):
        result=self.service.analyze(self.request(backend='geometry',pixel=[320,180]))
        self.assertIn('diagnosticWorldPointNed',result)
        Path(self.packet['depthRef']).write_bytes(b'tampered')
        with self.assertRaises(ValueError):
            self.service.analyze(self.request(backend='geometry',pixel=[320,180]))

    def test_unknown_observation_and_image_tampering_rejected(self):
        with self.assertRaises(ValueError):
            self.service.analyze(self.request(observationId='missing'))
        Path(self.packet['imageRef']).write_bytes(b'tampered')
        with self.assertRaises(ValueError):
            self.service.analyze(self.request())

    def test_busy_slot_rejects_without_queuing(self):
        self.assertTrue(self.service.slot.acquire(blocking=False))
        try:
            with self.assertRaises(Busy):
                self.service.analyze(self.request())
        finally:
            self.service.slot.release()

    def test_stale_live_request_is_not_historical_success(self):
        with self.assertRaises(ValueError):
            self.service.analyze(self.request(mode='live',validUntilMonotonicNs=1))

    def test_feature_artifact_tampering_rejected_on_export(self):
        result=self.service.analyze(self.request())
        self.store.change(self.mid,'perception_diagnostic',result)
        Path(result['artifactRef']).write_text('{}')
        with self.assertRaises(ValueError):
            export_rows(self.store,self.mid)

    def test_feature_event_cannot_disagree_with_artifact_or_source(self):
        result=self.service.analyze(self.request())
        for key,value in (('feature',[0.,1.]),('sourceImageSha256','wrong'),('sceneVersion','another-scene'),
                          ('sensorVersion','other'),('homeVersion','other'),('runConfigDigest','other'),('commandVersion',9)):
            with self.subTest(key=key):
                changed=copy.deepcopy(result)
                changed[key]=value
                with self.assertRaises(ValueError):
                    perception_result(self.store,changed,self.packet)


class SplitTests(unittest.TestCase):
    def test_same_run_or_route_or_image_cannot_cross_split(self):
        base=dict(routeGroup='route',runId='r',sourceImageSha256='hash',split='train')
        for shared in ('routeGroup','runId','sourceImageSha256'):
            other=dict(routeGroup='other',runId='r2',sourceImageSha256='hash2',split='test')
            other[shared]=base[shared]
            with self.assertRaises(ValueError):
                validate_splits([base,other])

    def test_assigned_split_requires_group(self):
        with self.assertRaises(ValueError):
            validate_splits([dict(split='train',routeGroup=None)])


if __name__=='__main__':
    unittest.main()
