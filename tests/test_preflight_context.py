"""Threaded idle handoff checks, using fake adapters only."""
import copy
import threading
import time
import unittest

from autms_runtime.preflight_context import (IdlePreflightContext,PreflightConflict,
    PreflightUnavailable,PreflightTimeout)


def snapshot(stamp='100'):
    return dict(settingsSha256='a'*64,telemetry=dict(sensorTimestampNs=stamp,
        landed=True,apiControl=False,speed=0.,position=dict(x=0.,y=0.,z=1.6),
        orientation=dict(w=1.,x=0.,y=0.,z=0.)))


class Adapter:
    def __init__(self,value=None):
        self.value=snapshot() if value is None else value
        self.calls=[]
        self.entered=threading.Event()
        self.release=None
        self.failure=None

    def vertical_snapshot(self):
        self.calls.append(threading.get_ident());self.entered.set()
        if self.release is not None:
            if not self.release.wait(2):raise RuntimeError('Test worker was not released')
        if self.failure is not None:raise self.failure
        return self.value


class IdlePreflightContextTests(unittest.TestCase):
    def setUp(self):
        self.context=IdlePreflightContext()
        self.addCleanup(self.context.shutdown)
        self.adapter=Adapter()
        self.threads=[]
        self.addCleanup(self.join_threads)

    def join_threads(self):
        if self.adapter.release is not None:self.adapter.release.set()
        self.context.shutdown()
        for thread in self.threads:
            thread.join(2)
            self.assertFalse(thread.is_alive(),'Test thread failed to exit')

    def request_thread(self,timeout=1.):
        result={};done=threading.Event()
        def request():
            try:result['value']=self.context.request(timeout)
            except Exception as error:result['error']=error
            finally:done.set()
        thread=threading.Thread(target=request)
        self.threads.append(thread);thread.start()
        deadline=time.monotonic()+.5
        while not self.context.pending and not done.is_set() and time.monotonic()<deadline:
            done.wait(.001)
        return result,done,thread

    def worker_thread(self,adapter=None,idle=True):
        thread=threading.Thread(target=lambda:self.context.poll(adapter or self.adapter,idle,'executor-one'))
        self.threads.append(thread);thread.start()
        return thread

    def test_adapter_is_called_only_by_worker_and_snapshot_has_no_permission_or_token(self):
        result,done,requester=self.request_thread()
        self.assertTrue(self.context.pending);self.assertEqual(self.adapter.calls,[])
        worker=self.worker_thread()
        self.assertTrue(done.wait(1));worker.join(1)
        self.assertEqual(self.adapter.calls,[worker.ident]);self.assertNotEqual(worker.ident,requester.ident)
        value=result['value']
        self.assertEqual(set(value),set(('snapshot','refreshedMonotonic','executorInstance')))
        self.assertEqual(value['snapshot'],self.adapter.value)
        self.assertEqual(value['executorInstance'],'executor-one')
        self.assertGreater(value['refreshedMonotonic'],0.)
        self.assertFalse(self.context.pending)
        self.adapter.value['telemetry']['position']['z']=9.
        self.assertEqual(value['snapshot']['telemetry']['position']['z'],1.6)

    def test_busy_or_quarantined_worker_rejects_without_calling_adapter(self):
        result,done,_=self.request_thread()
        self.assertTrue(self.context.poll(self.adapter,False,'executor-one'))
        self.assertTrue(done.wait(1));self.assertIsInstance(result['error'],PreflightUnavailable)
        self.assertEqual(self.adapter.calls,[]);self.assertFalse(self.context.pending)

    def test_duplicate_pending_request_is_rejected_instead_of_queued(self):
        result,done,_=self.request_thread()
        with self.assertRaises(PreflightConflict):self.context.request(.1)
        self.assertTrue(self.context.poll(self.adapter,True,'executor-one'))
        self.assertTrue(done.wait(1));self.assertIn('value',result)
        self.assertEqual(len(self.adapter.calls),1)

    def test_timeout_before_poll_cancels_without_any_adapter_call(self):
        result,done,_=self.request_thread(.02)
        self.assertTrue(done.wait(.5));self.assertIsInstance(result['error'],PreflightTimeout)
        self.assertFalse(self.context.pending)
        self.assertFalse(self.context.poll(self.adapter,True,'executor-one'))
        self.assertEqual(self.adapter.calls,[])

    def test_timeout_during_read_keeps_inflight_visible_and_discards_late_result(self):
        self.adapter.release=threading.Event()
        result,done,_=self.request_thread(.05);worker=self.worker_thread()
        self.assertTrue(self.adapter.entered.wait(.5));self.assertTrue(done.wait(.5))
        self.assertIsInstance(result['error'],PreflightTimeout);self.assertTrue(self.context.pending)
        with self.assertRaises(PreflightConflict):self.context.request(.1)
        self.assertFalse(self.context.poll(self.adapter,True,'executor-one'))
        self.adapter.release.set();worker.join(1)
        self.assertFalse(self.context.pending);self.assertNotIn('value',result)
        self.adapter=Adapter(snapshot('200'))
        next_result,next_done,_=self.request_thread();self.worker_thread()
        self.assertTrue(next_done.wait(1))
        self.assertEqual(next_result['value']['snapshot']['telemetry']['sensorTimestampNs'],'200')

    def test_shutdown_wakes_queued_request_and_never_reads_adapter(self):
        result,done,_=self.request_thread()
        self.context.shutdown()
        self.assertTrue(done.wait(.5));self.assertIsInstance(result['error'],PreflightUnavailable)
        self.assertFalse(self.context.pending)
        self.assertFalse(self.context.poll(self.adapter,True,'executor-one'))
        with self.assertRaises(PreflightUnavailable):self.context.request(.1)
        self.assertEqual(self.adapter.calls,[])

    def test_shutdown_wakes_waiter_while_rpc_finishes_outside_context_lock(self):
        self.adapter.release=threading.Event()
        result,done,_=self.request_thread();worker=self.worker_thread()
        self.assertTrue(self.adapter.entered.wait(.5))
        # These calls return while adapter RPC is blocked: its work holds no
        # context lock, and its late result cannot revive the cancelled waiter.
        self.assertTrue(self.context.pending);self.context.shutdown()
        self.assertTrue(done.wait(.5));self.assertIsInstance(result['error'],PreflightUnavailable)
        self.assertTrue(self.context.pending)
        self.adapter.release.set();worker.join(1)
        self.assertFalse(self.context.pending);self.assertNotIn('value',result)

    def test_worker_error_fails_one_waiter_without_persisting_stale_snapshot(self):
        self.adapter.failure=ValueError('bad settings')
        result,done,_=self.request_thread();self.worker_thread()
        self.assertTrue(done.wait(1));self.assertIsInstance(result['error'],PreflightUnavailable)
        self.assertIn('ValueError',str(result['error']));self.assertFalse(self.context.pending)

    def test_clock_deadline_rejects_before_read_and_after_read(self):
        clock=[100.];self.context=IdlePreflightContext(lambda:clock[0])
        result,done,_=self.request_thread()
        clock[0]=101.
        self.assertTrue(self.context.poll(self.adapter,True,'executor-one'))
        self.assertTrue(done.wait(1));self.assertIsInstance(result['error'],PreflightTimeout)
        self.assertEqual(self.adapter.calls,[])
        clock[0]=200.
        result,done,_=self.request_thread()
        original=self.adapter.vertical_snapshot
        def late_snapshot():
            value=original();clock[0]=201.;return value
        self.adapter.vertical_snapshot=late_snapshot
        self.assertTrue(self.context.poll(self.adapter,True,'executor-one'))
        self.assertTrue(done.wait(1));self.assertIsInstance(result['error'],PreflightTimeout)
        self.assertNotIn('value',result)

    def test_invalid_timeout_or_identity_is_rejected(self):
        for timeout in (True,False,0,-1,5.01,float('nan'),float('inf'),'1'):
            with self.subTest(timeout=timeout),self.assertRaises(ValueError):self.context.request(timeout)
        self.assertFalse(self.context.pending)
        result,done,_=self.request_thread()
        self.assertTrue(self.context.poll(self.adapter,True,''))
        self.assertTrue(done.wait(1));self.assertIsInstance(result['error'],PreflightUnavailable)
        self.assertEqual(self.adapter.calls,[])

    def test_missing_invalid_or_unbounded_snapshot_never_succeeds(self):
        malformed=[]
        value=snapshot();del value['settingsSha256'];malformed.append(value)
        value=snapshot();value['settingsSha256']='not-a-digest';malformed.append(value)
        value=snapshot();del value['telemetry']['landed'];malformed.append(value)
        value=snapshot();value['telemetry']['position']['z']=float('nan');malformed.append(value)
        value=snapshot();value['telemetry']['apiControl']='False';malformed.append(value)
        value=snapshot();value['telemetry']['orientation']['w']=0.;malformed.append(value)
        value=snapshot();value['telemetry']['extra']='x'*(64*1024);malformed.append(value)
        value=snapshot();value['token']='invented';malformed.append(value)
        for value in malformed:
            with self.subTest(value_keys=list(value)):
                self.adapter=Adapter(value)
                result,done,_=self.request_thread();self.worker_thread()
                self.assertTrue(done.wait(1));self.assertIsInstance(result['error'],PreflightUnavailable)
                self.assertNotIn('value',result);self.assertFalse(self.context.pending)


if __name__=='__main__':unittest.main()
