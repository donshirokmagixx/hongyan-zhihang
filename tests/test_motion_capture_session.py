"""Real disposable process transport; synthetic JSON peer, never AirSim RPC."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from autms_runtime.budgets import StorageBudgetExceeded
from autms_runtime.motion_capture_session import MotionCaptureSession
from test_motion_capture_worker import RUN,context,window

ROOT=Path(__file__).resolve().parents[1]
PEER='''import json,os,pathlib,sys,time
mode,run,owner,worker,root=sys.argv[1:]
line=sys.stdin.readline()
if not line:raise SystemExit(0)
value=json.loads(line)
assert value==dict(kind='activate',workerId=worker)
pathlib.Path(root,'activated.txt').write_text('activated')
ready=dict(kind='ready',workerId=worker,pid=os.getpid(),runId=run,ownerInstance=owner)
if mode=='bad_ready':ready['runId']='foreign'
print(json.dumps(ready),flush=True)
for line in sys.stdin:
 request=json.loads(line)
 if mode in ('timeout','partial'):
  if mode=='partial':
   folder=pathlib.Path(root,'motion_captures',run,'observations','obs-partial');folder.mkdir(parents=True)
   (folder/'rgb.png.tmp').write_bytes(b'x'*123)
  time.sleep(5)
 if mode=='late':time.sleep(.12)
 packet=dict(ownerKind='motion_trial',ownerInstance=owner,workerId=worker,runId=run,
  windowId=request['window']['windowId'],captureRequestId=request['requestId'],evidenceState='unknown')
 response=dict(requestId=request['requestId'],packet=packet)
 if mode=='wrong_request':response['requestId']='wrong'
 if mode=='bad_owner':packet['ownerInstance']='foreign'
 if mode=='mission':packet['missionId']='fake-mission'
 if mode=='budget':response=dict(requestId=request['requestId'],errorCode='artifact_budget_exhausted',error='budget')
 print(json.dumps(response),flush=True)
 if mode=='duplicate':
  print(json.dumps(response),flush=True);print(json.dumps(response),flush=True);print(json.dumps(response),flush=True)
'''


class MotionCaptureSessionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.peer=self.root/'peer.py';self.peer.write_text(PEER,encoding='utf-8');self.sessions=[]
        self.addCleanup(self.shutdown);self.identities=[]

    def shutdown(self):
        for session in self.sessions:session.close()

    def session(self,mode='echo',callback=None):
        def registered(identity):
            self.assertFalse((self.root/'activated.txt').exists())
            self.assertEqual(identity['pid'],session.process.pid)
            self.assertTrue(identity['creationTicks'].isdigit());self.assertTrue(Path(identity['executable']).is_file())
            self.identities.append(identity)
            if callback:callback(identity)
        command=[sys.executable,'-u',str(self.peer),mode,RUN,'runtime-fixture','worker-fixture',str(self.root)]
        session=MotionCaptureSession(ROOT,self.root,RUN,'runtime-fixture','worker-fixture',registered,
            command=command,ready_timeout=4.)
        self.sessions.append(session);return session

    def capture(self,session,timeout=.8):return session.capture(context(),window(),8000000,timeout,'request-fixture')

    def test_activation_follows_generation_registration_and_prepare_is_idempotent(self):
        session=self.session();one=session.prepare();two=session.prepare()
        self.assertEqual(one,two);self.assertEqual(len(self.identities),1)
        self.assertTrue((self.root/'activated.txt').exists())
        self.assertEqual(one['processStarts'],1);self.assertEqual(one['processIdentity'],self.identities[0])
        packet=self.capture(session);self.assertEqual(packet['captureRequestId'],'request-fixture')
        self.assertNotIn('workerReceivedMonotonicNs',packet)
        stats=session.close();self.assertTrue(stats['exitConfirmed']);self.assertEqual(stats['requests'],1)
        self.assertEqual(stats['replies'],1);self.assertEqual(stats['queueCapacity'],1)
        self.assertFalse(session.reader.is_alive());self.assertFalse((self.root/'missions').exists())

    def test_registration_failure_never_activates_client_and_confirms_exit(self):
        def failed(_):raise OSError('registration write failed')
        session=self.session(callback=failed)
        with self.assertRaisesRegex(OSError,'registration'):session.prepare()
        self.assertFalse((self.root/'activated.txt').exists());self.assertTrue(session.close()['exitConfirmed'])
        self.assertEqual(session.stats['requests'],0)

    def test_readiness_owner_mismatch_closes_without_request(self):
        session=self.session('bad_ready')
        with self.assertRaisesRegex(ValueError,'readiness identity'):session.prepare()
        self.assertTrue(session.close()['exitConfirmed']);self.assertEqual(session.stats['requests'],0)

    def test_wrong_reply_owner_or_fake_mission_closes_and_never_restarts(self):
        for mode in ('wrong_request','bad_owner','mission'):
            with self.subTest(mode=mode):
                (self.root/'activated.txt').unlink(missing_ok=True) if sys.version_info>=(3,8) else None
                session=self.session(mode);session.prepare()
                with self.assertRaises(ValueError):self.capture(session)
                self.assertTrue(session.close()['exitConfirmed'])
                with self.assertRaises(RuntimeError):session.prepare()
                self.assertEqual(session.stats['processStarts'],1)

    def test_timeout_confirms_exit_counts_partial_bytes_and_does_not_replay(self):
        session=self.session('partial');session.prepare()
        with self.assertRaises(TimeoutError):self.capture(session,.08)
        stats=session.close();self.assertTrue(stats['exitConfirmed']);self.assertEqual(stats['bytesObserved'],123)
        self.assertEqual(stats['requests'],1);self.assertEqual(stats['replies'],0)
        with self.assertRaises(RuntimeError):self.capture(session)

    def test_late_valid_packet_is_not_returned_or_adopted(self):
        session=self.session('late');session.prepare()
        with self.assertRaises(TimeoutError):self.capture(session,.03)
        self.assertTrue(session.close()['exitConfirmed']);self.assertEqual(session.stats['replies'],0)
        self.assertTrue(session.closed)

    def test_exact_one_request_and_cross_run_rejection(self):
        session=self.session();session.prepare();self.capture(session)
        with self.assertRaises(ValueError):self.capture(session)
        self.assertEqual(session.stats['requests'],1)
        other=self.session('echo')
        with self.assertRaises(RuntimeError):self.capture(other)

    def test_no_second_request_backlog_while_first_waits(self):
        session=self.session('timeout');session.prepare();errors=[]
        def first():
            try:self.capture(session,.25)
            except Exception as error:errors.append(type(error).__name__)
        thread=threading.Thread(target=first);thread.start();deadline=time.monotonic()+1
        while not session.stats['requests'] and time.monotonic()<deadline:time.sleep(.005)
        with self.assertRaises(ValueError):self.capture(session)
        thread.join(timeout=3);self.assertEqual(errors,['TimeoutError']);self.assertTrue(session.close()['exitConfirmed'])

    def test_invalid_context_window_budget_and_timeout_do_not_send(self):
        session=self.session();session.prepare()
        for kwargs,exception in [({'context':dict(context(),runId='foreign')},ValueError),
                ({'window':dict(window(),binding=dict(window()['binding'],runId='foreign'))},ValueError),
                ({'max_artifact_bytes':0},StorageBudgetExceeded),({'timeout_seconds':1.01},ValueError),
                ({'timeout_seconds':True},ValueError)]:
            values=dict(context=context(),window=window(),max_artifact_bytes=8000000,
                timeout_seconds=.8,request_id='request-fixture');values.update(kwargs)
            with self.subTest(kwargs=kwargs),self.assertRaises(exception):session.capture(**values)
        self.assertEqual(session.stats['requests'],0)

    def test_budget_failure_keeps_charged_request_and_closes(self):
        session=self.session('budget');session.prepare()
        with self.assertRaises(StorageBudgetExceeded):self.capture(session)
        self.assertEqual(session.stats['requests'],1);self.assertTrue(session.close()['exitConfirmed'])

    def test_extra_responses_are_bounded_and_reported_at_exit(self):
        session=self.session('duplicate');session.prepare()
        try:self.capture(session)
        except RuntimeError:pass
        deadline=time.monotonic()+.5
        while not session.protocol_fault and time.monotonic()<deadline:time.sleep(.005)
        self.assertIsNotNone(session.protocol_fault)
        self.assertLessEqual(session.responses.qsize(),1);stats=session.close()
        self.assertIsNotNone(stats['protocolFault']);self.assertEqual(stats['queueOverflows'],1)

    def test_close_without_prepare_is_bounded_and_does_not_spawn(self):
        session=self.session();one=session.close();two=session.close()
        self.assertTrue(one['exitConfirmed']);self.assertEqual(one,two);self.assertEqual(one['processStarts'],0)


if __name__=='__main__':unittest.main()
