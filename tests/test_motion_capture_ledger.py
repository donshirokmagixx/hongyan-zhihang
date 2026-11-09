"""Disposable journals, synthetic RGBD and explicit process facts; no simulator."""
import array
import copy
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import zlib

from autms_runtime.data_lock import DataLock
from autms_runtime.motion_capture_ledger import MotionCaptureLedger,MotionCaptureConflict,normalize_budget
from autms_runtime import motion_capture_ledger as ledger_module
from autms_runtime.vertical_guard import _binding
from test_vertical_trial import binding


RUN=binding()['runId']
OTHER='vertical-'+'2'*32


class Clock:
    def __init__(self):self.now=10.
    def __call__(self):return self.now


def png():
    def chunk(kind,data):return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',640,360,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'+b'\0'*(640*3))*360))+chunk(b'IEND',b'')


def npy():
    header=repr(dict(descr='<f4',fortran_order=False,shape=(360,640))).encode('ascii')
    header+=b' '*((64-(10+len(header)+1)%64)%64)+b'\n'
    values=array.array('f',[2.]*(640*360))
    if sys.byteorder!='little':values.byteswap()
    return b'\x93NUMPY\x01\x00'+struct.pack('<H',len(header))+header+values.tobytes()


class MotionCaptureLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.clock=Clock();self.alive=False
        self.ledger=MotionCaptureLedger(self.root,'runtime-a',process_alive=lambda _:self.alive,clock=self.clock)
        self.bound=_binding(binding());self.worker='worker-a'
        self.identity=dict(pid=123,creationTicks='134377511426112653',executable=str((self.root/'python.exe').resolve()))
        self.window=dict(windowId='capture-window-a',binding=self.bound,runtimeDeadlineMonotonic=10.8,
            origin=dict(x=0.,y=0.,z=0.),anchorZ=-2.8,settingsSha256='b'*64,openedSensorTimestampNs='1000000000')

    @property
    def folder(self):return self.root/'motion_captures'/RUN

    def reserve(self,budget=None):return self.ledger.reserve(RUN,self.bound,budget)

    def requested(self,budget=None):
        self.reserve(budget);self.ledger.register_worker(RUN,self.worker,self.identity)
        return self.ledger.request(RUN,'request-a',self.window)

    def artifact(self,**changes):
        folder=self.folder/'observations'/('obs-'+'a'*32);folder.mkdir(parents=True)
        image=png();depth=npy();(folder/'rgb.png').write_bytes(image);(folder/'depth_planar.npy').write_bytes(depth)
        before=dict(available=True,landedState=1,apiControl=True,pose=dict(x=.42,y=0.,z=-2.8),
                    linearVelocity=dict(x=0.,y=0.,z=0.),sensorTimestampNs='1000000100')
        packet=dict(ownerKind='motion_trial',ownerInstance='runtime-a',workerId=self.worker,runId=RUN,
            observationId=folder.name,captureRequestId='request-a',windowId=self.window['windowId'],binding=self.bound,
            sensorTimestampNs='1000000200',depthTimestampNs='1000000200',bodyEstimateBefore=before,
            bodyEstimateAfter=dict(before,sensorTimestampNs='1000000300'),
            sceneCheck=dict(before=self.bound['sceneGeneration'],after=self.bound['sceneGeneration'],settingsSha256='b'*64),
            imageRef=str(folder/'rgb.png'),depthRef=str(folder/'depth_planar.npy'),
            sha256=hashlib.sha256(image).hexdigest(),depthSha256=hashlib.sha256(depth).hexdigest(),
            depth=dict(available=True,width=640,height=360,validFraction=1.),intrinsics=dict(width=640,height=360),
            evidenceState='unknown',missionSuccess='unknown',acceptedAsCompletionEvidence=False,artifactBytes=0)
        packet.update(changes)
        for _ in range(8):
            metadata=json.dumps(packet,indent=2).encode('utf-8');total=len(image)+len(depth)+len(metadata)
            if packet['artifactBytes']==total:break
            packet['artifactBytes']=total
        else:self.fail('Unstable fixture artifact size')
        (folder/'metadata.json').write_bytes(metadata)
        return packet

    def finished(self,packet=None,error=None,received=10.4):
        self.ledger.finish_request(RUN,'request-a',packet,error,received)
        return self.ledger.finish_worker(RUN,dict(processStarts=1,exitConfirmed=True))

    def test_budget_defaults_and_invalid_limits_are_rejected_before_motion(self):
        self.assertEqual(normalize_budget(),dict(maxFrames=1,maxArtifactBytes=8388608,maxRequestSeconds=.8))
        for key,value in [('maxFrames',True),('maxFrames',2),('maxArtifactBytes',True),('maxArtifactBytes',16777217),
                ('maxRequestSeconds',True),('maxRequestSeconds',0),('maxRequestSeconds',1.01),('maxRequestSeconds',float('inf'))]:
            budget=normalize_budget();budget[key]=value
            with self.subTest(key=key,value=value),self.assertRaises(ValueError):normalize_budget(budget)
        with self.assertRaises(ValueError):normalize_budget(dict(normalize_budget(),extra=True))

    def test_duplicate_reservation_and_foreign_flight_cannot_replace_owner(self):
        self.reserve();original=self.ledger.marker.read_bytes()
        second=MotionCaptureLedger(self.root,'runtime-b')
        with self.assertRaises(MotionCaptureConflict):second.reserve(OTHER,dict(self.bound,runId=OTHER))
        with self.assertRaises(MotionCaptureConflict):self.reserve()
        self.assertEqual(original,self.ledger.marker.read_bytes())
        self.assertFalse((self.root/'motion_captures'/OTHER).exists())

    def test_foreign_flight_is_blocked_before_capture_marker_creation(self):
        (self.root/'vertical_trial_unresolved.json').write_text(json.dumps(dict(runId=OTHER)))
        with self.assertRaises(MotionCaptureConflict):self.reserve()
        self.assertFalse(self.ledger.marker.exists())

    def test_worker_identity_is_persisted_before_first_request(self):
        self.reserve()
        with self.assertRaises(MotionCaptureConflict):self.ledger.request(RUN,'request-a',self.window)
        record=self.ledger.register_worker(RUN,self.worker,self.identity)
        disk=json.loads((self.folder/'state.json').read_text())
        self.assertEqual(disk['worker'],record['worker']);self.assertEqual(record['usage']['sensorFrameRequests'],0)
        self.assertEqual(record,self.ledger.register_worker(RUN,self.worker,self.identity))
        with self.assertRaises(MotionCaptureConflict):self.ledger.register_worker(RUN,self.worker,dict(self.identity,creationTicks='12'))

    def test_one_frame_request_and_duplicate_are_idempotent(self):
        first=self.requested();events=(self.folder/'events.jsonl').read_bytes()
        again=self.ledger.request(RUN,'request-a',self.window)
        self.assertEqual(first,again);self.assertEqual(events,(self.folder/'events.jsonl').read_bytes())
        with self.assertRaises(MotionCaptureConflict):self.ledger.request(RUN,'request-b',self.window)
        self.assertEqual(self.ledger.read(RUN)['usage']['sensorFrameRequests'],1)

    def test_concurrent_requests_charge_exactly_one(self):
        self.reserve();self.ledger.register_worker(RUN,self.worker,self.identity);results=[]
        def request(identifier):
            try:self.ledger.request(RUN,identifier,self.window);results.append('accepted')
            except MotionCaptureConflict:results.append('rejected')
        threads=[threading.Thread(target=request,args=('request-'+str(i),)) for i in range(2)]
        for thread in threads:thread.start()
        for thread in threads:thread.join()
        self.assertEqual(sorted(results),['accepted','rejected'])
        self.assertEqual(self.ledger.read(RUN)['usage']['sensorFrameRequests'],1)

    def test_expired_wrong_binding_and_oversized_windows_do_not_charge(self):
        self.reserve();self.ledger.register_worker(RUN,self.worker,self.identity)
        for window in (dict(self.window,runtimeDeadlineMonotonic=10.),dict(self.window,runtimeDeadlineMonotonic=11.),
                       dict(self.window,binding=dict(self.bound,planSha256='f'*64))):
            with self.subTest(window=window),self.assertRaises(MotionCaptureConflict):self.ledger.request(RUN,'request-a',window)
        self.assertEqual(self.ledger.read(RUN)['usage']['sensorFrameRequests'],0)

    def test_result_is_not_adopted_until_exit_and_lock_check(self):
        self.requested();packet=self.artifact();record=self.ledger.finish_request(RUN,'request-a',packet,result_received_at=10.4)
        self.assertEqual(record['state'],'received');self.assertIsNone(record['packet'])
        self.assertEqual(record['usage']['acceptedObservations'],0);self.assertTrue(self.ledger.marker.exists())
        record=self.ledger.finish_worker(RUN,dict(processStarts=1,exitConfirmed=True))
        self.assertEqual(record['state'],'captured_unverified');self.assertEqual(record['packet'],packet)
        self.assertEqual(record['usage']['artifactBytes'],packet['artifactBytes']);self.assertEqual(record['usage']['acceptedObservations'],1)
        self.assertEqual(record['missionSuccess'],'unknown');self.assertFalse(record['acceptedAsCompletionEvidence'])
        self.assertFalse(record['usageRecovery']['evidenceAdopted']);self.assertFalse(self.ledger.marker.exists())

    def test_late_and_backdated_results_charge_bytes_but_are_discarded(self):
        for received in (10.81,9.99):
            with self.subTest(received=received):
                if received==9.99:self.doCleanups();self.setUp()
                self.requested();packet=self.artifact();record=self.finished(packet,received=received)
                self.assertEqual(record['state'],'unconfirmed');self.assertIsNone(record['packet'])
                self.assertEqual(record['usage']['artifactBytes'],packet['artifactBytes'])
                self.assertEqual(record['usage']['sensorFrameRequests'],1);self.assertEqual(record['usage']['discardedObservations'],1)

    def test_alive_worker_preserves_blocking_then_reconcile_never_adopts_orphan(self):
        self.requested();packet=self.artifact();self.ledger.finish_request(RUN,'request-a',packet,result_received_at=10.4)
        self.alive=True;record=self.ledger.finish_worker(RUN,dict(processStarts=1,exitConfirmed=True))
        self.assertEqual(record['usageRecovery']['state'],'blocked');self.assertTrue(self.ledger.marker.exists())
        self.assertEqual(record['usage']['artifactBytes'],0)
        self.alive=False;record=self.ledger.reconcile(RUN)
        self.assertEqual(record['state'],'unconfirmed');self.assertEqual(record['usage']['acceptedObservations'],0)
        self.assertEqual(record['usage']['artifactBytes'],packet['artifactBytes']);self.assertFalse(self.ledger.marker.exists())

    def test_held_independent_worker_lock_blocks_even_when_pid_is_absent(self):
        self.requested();self.artifact()
        with DataLock(self.folder/'capture.lock'):
            record=self.ledger.finish_worker(RUN,dict(processStarts=1,exitConfirmed=True))
            self.assertIn('capture_lock_still_owned',record['usageRecovery']['reasons']);self.assertTrue(self.ledger.marker.exists())
        self.assertEqual(self.ledger.reconcile(RUN)['usageRecovery']['state'],'reconciled')

    def test_unknown_process_permission_keeps_owner(self):
        self.requested()
        def denied(_):raise PermissionError('No process access')
        self.ledger.process_alive=denied
        record=self.ledger.finish_worker(RUN,dict(processStarts=1,exitConfirmed=True))
        self.assertEqual(record['usageRecovery']['reasons'],['capture_worker_identity_unavailable'])
        self.assertTrue(self.ledger.marker.exists())

    def test_no_worker_requires_explicit_no_start_fact(self):
        self.reserve();record=self.ledger.reconcile(RUN)
        self.assertEqual(record['state'],'blocked');self.assertTrue(self.ledger.marker.exists())
        record=self.ledger.finish_worker(RUN,dict(processStarts=0,exitConfirmed=True,reason='window_not_available'))
        self.assertEqual(record['state'],'unconfirmed');self.assertEqual(record['usage']['sensorFrameRequests'],0)
        self.assertFalse(self.ledger.marker.exists())

    def test_partial_and_unadopted_bytes_are_settled_once_without_refund(self):
        self.requested();packet=self.artifact()
        partial=self.folder/'observations'/('obs-'+'b'*32);partial.mkdir()
        (partial/'rgb.png.tmp').write_bytes(b'partial-image')
        (partial/'metadata.json').write_bytes(b'{')
        expected=packet['artifactBytes']+len(b'partial-image')+1
        record=self.ledger.reconcile(RUN)
        self.assertEqual(record['usage']['artifactBytes'],expected);self.assertEqual(record['usage']['sensorFrameRequests'],1)
        self.assertEqual(record['usage']['acceptedObservations'],0);self.assertEqual(record['usage']['discardedObservations'],1)
        self.assertEqual(record['usage']['partialArtifacts'],1)
        events=(self.folder/'events.jsonl').read_bytes();self.assertEqual(record,self.ledger.reconcile(RUN))
        self.assertEqual(events,(self.folder/'events.jsonl').read_bytes())

    def test_storage_budget_excess_does_not_erase_cost_or_adopt(self):
        self.requested(dict(maxFrames=1,maxArtifactBytes=100,maxRequestSeconds=.8));packet=self.artifact()
        record=self.finished(packet)
        self.assertEqual(record['usage']['artifactBytes'],packet['artifactBytes'])
        self.assertTrue(record['usageRecovery']['artifactBudgetExceeded']);self.assertIsNone(record['packet'])
        self.assertEqual(record['state'],'unconfirmed')

    def test_foreign_metadata_binding_or_owner_keeps_blocking_and_charges(self):
        self.requested();packet=self.artifact(ownerInstance='foreign-runtime')
        record=self.finished(packet)
        self.assertEqual(record['state'],'blocked');self.assertTrue(self.ledger.marker.exists())
        self.assertEqual(record['usage']['artifactBytes'],packet['artifactBytes']);self.assertEqual(record['usage']['acceptedObservations'],0)

    def test_image_outside_run_is_not_hashed_or_adopted(self):
        self.requested();outside=self.root/'outside.png';outside.write_bytes(b'outside')
        packet=self.artifact(imageRef=str(outside));record=self.finished(packet)
        self.assertEqual(record['state'],'blocked');self.assertIn('artifact_reference_mismatch',record['usageRecovery']['reasons'][0])
        self.assertEqual(outside.read_bytes(),b'outside')

    def test_corrupt_or_wrong_shape_depth_is_partial_not_success(self):
        self.requested();packet=self.artifact();depth=Path(packet['depthRef']);depth.write_bytes(b'not-npy')
        record=self.finished(packet)
        self.assertEqual(record['state'],'unconfirmed');self.assertEqual(record['usage']['acceptedObservations'],0)
        self.assertEqual(record['usage']['partialArtifacts'],1)

    def test_identical_finish_is_idempotent_and_different_response_rejected(self):
        self.requested();packet=self.artifact()
        self.ledger.finish_request(RUN,'request-a',packet,result_received_at=10.4)
        events=(self.folder/'events.jsonl').read_bytes()
        self.ledger.finish_request(RUN,'request-a',packet,result_received_at=10.4)
        self.assertEqual(events,(self.folder/'events.jsonl').read_bytes())
        with self.assertRaises(MotionCaptureConflict):self.ledger.finish_request(RUN,'request-a',packet,error='late',result_received_at=10.4)
        record=self.ledger.finish_worker(RUN,dict(processStarts=1,exitConfirmed=True))
        events=(self.folder/'events.jsonl').read_bytes()
        self.assertEqual(record,self.ledger.finish_worker(RUN,dict(processStarts=1,exitConfirmed=True)))
        self.assertEqual(events,(self.folder/'events.jsonl').read_bytes())

    def test_complete_journal_recovers_projection_write_interruption_without_replay(self):
        self.reserve();self.ledger.register_worker(RUN,self.worker,self.identity)
        with patch.object(Path,'replace',side_effect=OSError('projection write interrupted')):
            with self.assertRaises(OSError):self.ledger.request(RUN,'request-a',self.window)
        record=self.ledger.read(RUN)
        self.assertEqual(record['usage']['sensorFrameRequests'],1)
        self.assertEqual(record['request']['requestId'],'request-a')
        self.assertEqual(record,self.ledger.request(RUN,'request-a',self.window))

    def test_torn_event_or_foreign_marker_never_clears_ownership(self):
        self.requested();original=self.ledger.marker.read_bytes()
        with (self.folder/'events.jsonl').open('ab') as f:f.write(b'{torn')
        self.assertEqual(self.ledger.pending()[0]['state'],'blocked')
        with self.assertRaises(MotionCaptureConflict):self.ledger.reconcile(RUN)
        self.assertEqual(original,self.ledger.marker.read_bytes())

    def test_marker_replacement_is_never_unlinked_by_previous_owner(self):
        self.requested();value=json.loads(self.ledger.marker.read_text());value['reservationId']='foreign'
        self.ledger.marker.write_text(json.dumps(value));raw=self.ledger.marker.read_bytes()
        with self.assertRaises(MotionCaptureConflict):self.ledger.finish_worker(RUN,dict(processStarts=1,exitConfirmed=True))
        self.assertEqual(raw,self.ledger.marker.read_bytes())

    def test_restart_receives_no_permission_to_adopt_saved_candidate(self):
        self.requested();packet=self.artifact();self.ledger.finish_request(RUN,'request-a',packet,result_received_at=10.4)
        restarted=MotionCaptureLedger(self.root,'runtime-b',process_alive=lambda _:False,clock=self.clock)
        with self.assertRaises(MotionCaptureConflict):restarted.finish_worker(RUN,dict(processStarts=1,exitConfirmed=True))
        record=restarted.reconcile(RUN)
        self.assertEqual(record['state'],'unconfirmed');self.assertIsNone(record['packet'])
        self.assertEqual(record['usage']['sensorFrameRequests'],1);self.assertEqual(record['usage']['artifactBytes'],packet['artifactBytes'])

    def test_health_pending_is_read_only(self):
        self.requested();before=(self.folder/'events.jsonl').read_bytes()
        self.assertEqual(len(self.ledger.pending()),1);self.assertEqual(len(self.ledger.pending()),1)
        self.assertEqual(before,(self.folder/'events.jsonl').read_bytes())

    def test_unknown_files_keep_blocking_while_partial_known_files_are_counted(self):
        self.requested();folder=self.folder/'observations'/('obs-'+'a'*32);folder.mkdir(parents=True)
        (folder/'unowned.bin').write_bytes(b'unknown')
        record=self.ledger.reconcile(RUN)
        self.assertEqual(record['state'],'blocked');self.assertEqual(record['usage']['artifactBytes'],7)
        self.assertTrue(self.ledger.marker.exists())

    def test_protocol_fault_rejects_complete_response_without_refunding(self):
        self.requested();packet=self.artifact();self.ledger.finish_request(RUN,'request-a',packet,result_received_at=10.4)
        record=self.ledger.finish_worker(RUN,dict(processStarts=1,exitConfirmed=True,protocolFault='unexpected_extra_response'))
        self.assertEqual(record['state'],'unconfirmed');self.assertIsNone(record['packet'])
        self.assertEqual(record['usage']['artifactBytes'],packet['artifactBytes'])
        self.assertIn('capture_protocol_fault',record['usageRecovery']['unconfirmedReasons'])

    def test_process_generation_checks_do_not_treat_unknown_identity_as_exit(self):
        class Handle:
            def __init__(self,value,exited=False):self.value=value;self.done=exited
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def exited(self):return self.done
            def identity(self):
                if isinstance(self.value,Exception):raise self.value
                return self.value
        with patch.object(ledger_module,'ProcessHandle',return_value=Handle(self.identity)):
            self.assertTrue(ledger_module._process_alive(self.identity))
        with patch.object(ledger_module,'ProcessHandle',return_value=Handle(dict(self.identity,creationTicks='12'))):
            self.assertFalse(ledger_module._process_alive(self.identity))
        with patch.object(ledger_module,'ProcessHandle',return_value=Handle(dict(self.identity,executable=str(self.root/'other.exe')))):
            with self.assertRaises(ValueError):ledger_module._process_alive(self.identity)
        with patch.object(ledger_module,'ProcessHandle',return_value=Handle(PermissionError('access'))):
            with self.assertRaises(PermissionError):ledger_module._process_alive(self.identity)
        with patch.object(ledger_module,'ProcessHandle',return_value=Handle(PermissionError('image no longer exists'),True)):
            self.assertFalse(ledger_module._process_alive(self.identity))


if __name__=='__main__':unittest.main()
