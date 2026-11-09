"""Disposable synthetic RGBD and ownership checks; no live simulator requests."""
import copy
import hashlib
import io
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch
import zlib
import numpy as np

from autms_runtime import motion_capture_worker as entry
from autms_runtime.budgets import StorageBudgetExceeded

RUN='vertical-'+'7'*32
SCENE=dict(pid=1234,creationTicks='134376000000000001',executable='E:/fixture/CityEnviron.exe')
SETTINGS='{"CameraDefaults":{"CaptureSettings":[]}}'
SHA=hashlib.sha256(SETTINGS.encode()).hexdigest()


def context():
    return dict(runId=RUN,commandVersion=0,taskIndex=0,taskVersion=1,planVersion=1,
        sceneVersion='scene-fixture',mapVersion='B-fixture',sensorVersion='front_rgbd640_v1',
        homeVersion='base-fixture',runConfigId='motion-fixture',runConfigDigest='c'*64,
        sensor=dict(cameraName='0',vehicleName='',width=640,height=360,horizontalFovDegrees=90))


def window():
    return dict(windowId='window-fixture',binding=dict(executorInstance='executor-fixture',runId=RUN,
        commandId='command-fixture',planSha256='a'*64,sceneGeneration=SCENE),
        origin=dict(x=0.,y=0.,z=0.),anchorZ=-2.8,settingsSha256=SHA,openedSensorTimestampNs='1000000000')


def vector(x=0.,y=0.,z=0.):return NS(x_val=x,y_val=y,z_val=z)


def png(width=640,height=360):
    def chunk(kind,payload):return struct.pack('>I',len(payload))+kind+payload+struct.pack('>I',zlib.crc32(kind+payload)&0xffffffff)
    header=struct.pack('>IIBBBBB',width,height,8,2,0,0,0)
    data=zlib.compress((b'\0'+b'\0'*(width*3))*height)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',header)+chunk(b'IDAT',data)+chunk(b'IEND',b'')


class FakeClient:
    def __init__(self):
        self.calls=[];self.settings=[SETTINGS,SETTINGS];self.api=True;self.land=1;self.speed=0.;self.fov=90.
        self.x=.42;self.y=0.;self.z=-2.8;self.body_stamps=[1010000000,1030000000]
        self.rotation=NS(w_val=1.,x_val=0.,y_val=0.,z_val=0.)
        rgb=NS(width=640,height=360,time_stamp=1020000000,image_data_uint8=png(),
            camera_position=vector(.88,0.,-2.8),camera_orientation=self.rotation)
        depth=NS(width=640,height=360,time_stamp=1020000000,image_data_float=np.ones(640*360,dtype=np.float32),
            camera_position=vector(.88,0.,-2.8),camera_orientation=self.rotation)
        self.frames=[rgb,depth]
    def getSettingsString(self):self.calls.append('settings');return self.settings[min(self.calls.count('settings')-1,1)]
    def getMultirotorState(self,vehicle_name):
        self.calls.append('body');stamp=self.body_stamps[min(self.calls.count('body')-1,1)]
        return NS(timestamp=stamp,landed_state=self.land,kinematics_estimated=NS(position=vector(self.x,self.y,self.z),
            orientation=self.rotation,linear_velocity=vector(self.speed,0.,0.)))
    def isApiControlEnabled(self,vehicle_name):self.calls.append('api_read');return self.api
    def simGetImages(self,requests,vehicle_name):self.calls.append('images');return self.frames
    def simGetCameraInfo(self,camera_name,vehicle_name):self.calls.append('camera_info');return NS(fov=self.fov)


class MotionCaptureWorkerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.workspace=self.root/'workspace';self.workspace.mkdir();self.data=self.root/'data'
        self.module=NS(ImageType=NS(Scene=0,DepthPlanar=1),ImageRequest=lambda *a:a)
        self.patch=patch.dict('sys.modules',{'airsim':self.module});self.patch.start();self.addCleanup(self.patch.stop)
        self.client=FakeClient();self.reader=Mock(return_value=SCENE)

    def capture(self,**changes):
        values=dict(workspace=self.workspace,data_root=self.data,run_id=RUN,owner_instance='runtime-fixture',
            worker_id='worker-fixture',context=context(),window=window(),max_artifact_bytes=16000000,
            request_id='request-fixture',client=self.client,scene_reader=self.reader)
        values.update(changes);return entry.capture_checkpoint(**values)

    def test_packet_is_disk_identical_and_owned_by_motion_not_a_fake_mission(self):
        packet=self.capture(context=dict(context(),missionId=RUN));folder=Path(packet['imageRef']).parent
        self.assertEqual(packet,json.loads((folder/'metadata.json').read_text(encoding='utf-8')))
        self.assertEqual(packet['artifactBytes'],sum(p.stat().st_size for p in folder.iterdir()))
        self.assertEqual(packet['sha256'],hashlib.sha256(Path(packet['imageRef']).read_bytes()).hexdigest())
        self.assertEqual(packet['depthSha256'],hashlib.sha256(Path(packet['depthRef']).read_bytes()).hexdigest())
        self.assertEqual(packet['ownerKind'],'motion_trial');self.assertEqual(packet['runId'],RUN)
        self.assertNotIn('missionId',packet);self.assertFalse((self.data/'missions').exists())
        self.assertEqual(packet['binding']['sceneGeneration']['executable'],SCENE['executable'].casefold())
        self.assertEqual(packet['windowId'],'window-fixture');self.assertEqual(packet['captureRequestId'],'request-fixture')
        self.assertEqual(packet['evidenceState'],'unknown');self.assertEqual(packet['calibration'],'not_calibrated')
        self.assertFalse(packet['acceptedAsCompletionEvidence']);self.assertEqual(packet['missionSuccess'],'unknown')
        self.assertEqual(packet['cameraExtrinsics']['state'],'unknown')
        self.assertFalse(packet['bodyEstimateBefore']['synchronizedWithImage'])
        self.assertEqual(packet['bodyEstimateBefore']['timestampDeltaToRgbNs'],-10000000)
        self.assertEqual(packet['bodyEstimateAfter']['timestampDeltaToRgbNs'],10000000)
        self.assertTrue(packet['geometryInputCheck']['eligible'])
        self.assertEqual(self.client.calls,['settings','body','api_read','images','camera_info','body','api_read','settings'])
        self.assertEqual(self.reader.call_count,2)

    def test_exact_storage_budget_is_checked_before_artifacts_exist(self):
        with self.assertRaises(StorageBudgetExceeded):self.capture(max_artifact_bytes=1)
        self.assertFalse(self.data.exists())
        for value in (True,0,-1,160000000):
            with self.subTest(value=value),self.assertRaises(StorageBudgetExceeded):self.capture(max_artifact_bytes=value)

    def test_scene_or_settings_change_rejects_without_persisted_observation(self):
        self.reader.side_effect=[SCENE,dict(SCENE,creationTicks='134376000000000002')]
        with self.assertRaisesRegex(ValueError,'scene generation'):self.capture()
        self.assertFalse(self.data.exists());self.reader.side_effect=None
        self.client=FakeClient();self.client.settings[1]='{}'
        with self.assertRaisesRegex(ValueError,'settings changed'):self.capture()
        self.client=FakeClient();self.client.settings[0]='{}'
        with self.assertRaisesRegex(ValueError,'settings differ'):self.capture()

    def test_ground_api_motion_and_pose_mismatch_are_not_camera_substitutions(self):
        for key,value in [('land',0),('api',False),('api',1),('speed',.051),('speed',float('nan')),
                ('x',.46),('y',.06),('z',-2.5)]:
            with self.subTest(key=key):
                self.client=FakeClient();setattr(self.client,key,value)
                with self.assertRaises(ValueError):self.capture()
        self.assertFalse(self.data.exists())

    def test_image_timestamps_must_fit_this_window_and_bounded_pairing(self):
        for rgb,depth in [(999999999,1020000000),(1020000000,999999999),(0,0),(2020000000,2020000000),
                (1020000000,1050000000)]:
            with self.subTest(rgb=rgb,depth=depth):
                self.client=FakeClient();self.client.frames[0].time_stamp=rgb;self.client.frames[1].time_stamp=depth
                with self.assertRaises(ValueError):self.capture()
        self.client=FakeClient();self.client.body_stamps=[1030000000,1010000000]
        with self.assertRaisesRegex(ValueError,'reversed'):self.capture()

    def test_missing_rgbd_dimensions_fov_and_bad_depth_fail_closed(self):
        for change in ('missing','size','fov','depth_length','depth_invalid','depth_pose','png'):
            with self.subTest(change=change):
                self.client=FakeClient()
                if change=='missing':self.client.frames=[]
                elif change=='size':self.client.frames[0].width=320
                elif change=='fov':self.client.fov=80
                elif change=='depth_length':self.client.frames[1].image_data_float=[]
                elif change=='depth_invalid':self.client.frames[1].image_data_float=np.full(640*360,float('nan'))
                elif change=='depth_pose':self.client.frames[1].camera_position=vector(.92,0.,-2.8)
                elif change=='png':self.client.frames[0].image_data_uint8=b'bad'
                with self.assertRaises(ValueError):self.capture()
        self.assertFalse(self.data.exists())

    def test_window_and_frozen_sensor_identities_cannot_switch_run(self):
        for mutation in ('run','owner','window','binding','sensor','fov','context'):
            changes={}
            if mutation=='run':changes['run_id']='../foreign'
            elif mutation=='owner':changes['owner_instance']='bad\nowner'
            elif mutation=='window':changes['window']=dict(window(),settingsSha256='unknown')
            elif mutation=='binding':changes['window']=dict(window(),binding=dict(window()['binding'],runId='vertical-'+'8'*32))
            elif mutation=='sensor':changes['context']=dict(context(),sensor=dict(context()['sensor'],width=320))
            elif mutation=='fov':changes['context']=dict(context(),sensor=dict(context()['sensor'],horizontalFovDegrees=float('nan')))
            elif mutation=='context':changes['context']=dict(context(),runId='foreign')
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):self.capture(**changes)
        self.assertFalse(self.client.calls)

    def test_partial_write_stays_owned_and_accountable_without_success_packet(self):
        original=entry._atomic
        def interrupted(path,raw):
            if path.name=='depth_planar.npy':
                path.with_suffix(path.suffix+'.tmp').write_bytes(raw[:100]);raise OSError('interrupted disk write')
            original(path,raw)
        with patch.object(entry,'_atomic',side_effect=interrupted),self.assertRaises(OSError):self.capture()
        files=list((self.data/'motion_captures'/RUN/'observations').rglob('*'))
        self.assertTrue(any(p.name=='rgb.png' for p in files));self.assertTrue(any(p.name.endswith('.tmp') for p in files))
        self.assertFalse(any(p.name=='metadata.json' for p in files))

    def test_activation_eof_does_not_create_lock_or_client(self):
        factory=Mock()
        entry.serve(self.workspace,self.data,RUN,'runtime-fixture','worker-fixture',io.StringIO(''),io.StringIO(),factory)
        factory.assert_not_called();self.assertFalse(self.data.exists())

    def test_worker_requires_activation_and_allows_one_request_without_replay(self):
        for line in ['{}\n',json.dumps(dict(kind='activate',workerId='foreign'))+'\n']:
            with self.assertRaises(ValueError):entry.serve(self.workspace,self.data,RUN,'runtime-fixture','worker-fixture',io.StringIO(line),io.StringIO(),Mock())
        request=dict(requestId='request-fixture',context=context(),window=window(),maxArtifactBytes=16000000)
        incoming=json.dumps(dict(kind='activate',workerId='worker-fixture'))+'\n'+json.dumps(request)+'\n'+json.dumps(request)+'\n'
        output=io.StringIO();factory=Mock(return_value=self.client)
        with patch.object(entry,'capture_checkpoint',return_value=dict(fake='packet')) as capture:
            entry.serve(self.workspace,self.data,RUN,'runtime-fixture','worker-fixture',io.StringIO(incoming),output,factory)
        replies=[json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(replies[0]['kind'],'ready');self.assertEqual(replies[1]['packet'],dict(fake='packet'))
        self.assertIn('one request only',replies[2]['error']);self.assertEqual(capture.call_count,1)
        factory.assert_called_once();self.assertFalse(self.client.calls)


if __name__=='__main__':unittest.main()
