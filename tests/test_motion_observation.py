"""Observer orchestration and public API fixtures; no simulator or image RPC."""
import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import threading
import unittest
from unittest.mock import Mock,patch

from autms_runtime.motion_observation import MotionObservationManager,frozen_context,local_window
from autms_runtime.vertical_guard import _binding
import test_vertical_trial as flight
import test_vertical_trial_http as http_fixtures


def state():
    binding=_binding(flight.binding())
    return dict(runId=binding['runId'],active=True,state='horizontal',reason=None,quarantined=False,
        captureMode='checkpoint_rgbd_once',grant=dict(binding=binding),
        horizontalAuthorization=dict(reference=dict(id='horizontal-'+'2'*32,artifactSha256='b'*64),
            profile=dict(sourceWorldGrid=dict(sha256='c'*64),settingsSha256='d'*64,
                sourceBaseAdmission=dict(id='admission-'+'3'*32))),
        captureWindow=dict(state='open',windowId='window-one',binding=binding,origin=dict(x=0.,y=0.,z=0.),
            anchorZ=-2.8,settingsSha256='d'*64,openedSensorTimestampNs='100',remainingSeconds=1.))


class FakeLedger:
    def __init__(self):self.events=[];self.result=None;self.stats=None;self.fail_result=False
    def reserve(self,*args):self.events.append('reserve');return dict(state='reserved')
    def register_worker(self,*args):self.events.append('registered')
    def request(self,run,request,window):self.events.append('request');self.window=copy.deepcopy(window)
    def finish_request(self,*args,**result):
        self.events.append('result');self.result=result
        if self.fail_result:raise OSError('disk interrupted')
    def finish_worker(self,run,stats):self.events.append('finished');self.stats=stats
    def pending(self):return []


class ObserverTests(unittest.TestCase):
    def setUp(self):
        self.clock=flight.Clock();self.ledger=FakeLedger();self.states=[state()];self.sessions=[]
        self.late=False;self.prepare_error=False;self.protocol_fault=None;self.close_error=False;self.abort_during=False
        self.runtime=SimpleNamespace(store=SimpleNamespace(root=Path('unused-fixture')),workspace=Path.cwd(),
            session='runtime-fixture',closed=threading.Event())
        def request(route,**kwargs):
            self.assertEqual(route,'vertical-trial')
            result=self.states.pop(0) if len(self.states)>1 else self.states[0]
            return copy.deepcopy(result)
        self.runtime.executor_request=Mock(side_effect=request)
        parent=self
        class Session:
            def __init__(self,*args,on_spawn):self.spawn=on_spawn;self.closed=False;parent.sessions.append(self)
            def prepare(self):
                self.spawn(dict(pid=1,creationTicks='2',executable='E:/fixture.exe'))
                if parent.prepare_error:raise RuntimeError('prepare failed')
            def capture(self,context,window,budget,timeout,request_id):
                parent.assertEqual(parent.ledger.events[-1],'request');parent.assertLessEqual(timeout,.8)
                parent.ledger.events.append('capture')
                parent.clock.step(2. if parent.late else .1)
                if parent.abort_during:parent.runtime.closed.set()
                return dict(ownerKind='motion_trial',runId=context['runId'],windowId=window['windowId'])
            def close(self):
                parent.ledger.events.append('closed');self.closed=True
                if parent.close_error:raise RuntimeError('exit unknown')
                return dict(processStarts=1,exitConfirmed=True,protocolFault=parent.protocol_fault)
        self.manager=MotionObservationManager(self.runtime,self.ledger,Session,self.clock)

    def run_observer(self):
        s=state();self.manager._run(s['runId'],s['grant']['binding'],frozen_context(s),
            dict(maxFrames=1,maxArtifactBytes=8388608,maxRequestSeconds=.8))

    def test_persisted_request_precedes_send_and_closed_worker_precedes_result_adoption(self):
        self.run_observer()
        self.assertEqual(self.ledger.events,['registered','request','capture','closed','result','finished'])
        self.assertIsNone(self.ledger.result['error']);self.assertTrue(self.ledger.stats['exitConfirmed'])
        self.assertLessEqual(self.ledger.window['runtimeDeadlineMonotonic'],10.8)

    def test_context_uses_scene_geometry_versions_without_a_fake_mission(self):
        context=frozen_context(state())
        self.assertNotIn('missionId',context);self.assertTrue(context['mapVersion'].startswith('B-grid-'))
        self.assertNotIn('z80',json.dumps(context));self.assertEqual(context['sensor']['width'],640)

    def test_relative_window_subtracts_whole_roundtrip_and_never_uses_executor_absolute_clock(self):
        s=state();window=local_window(s['captureWindow'],s['grant']['binding'],1000.,1000.1)
        self.assertAlmostEqual(window['runtimeDeadlineMonotonic'],1001.)
        for remaining in (False,-1,0,2,float('nan')):
            with self.subTest(remaining=remaining),self.assertRaises(ValueError):
                local_window(dict(s['captureWindow'],remainingSeconds=remaining),s['grant']['binding'],10.,10.1)

    def test_late_reply_retains_candidate_as_discarded_not_success(self):
        self.late=True;self.run_observer()
        self.assertIn('Late',self.ledger.result['error']);self.assertIsNotNone(self.ledger.result['packet'])
        self.assertTrue(self.sessions[0].closed)

    def test_abort_after_image_reply_prevents_adoption(self):
        self.states=[state(),dict(state(),reason='operator_abort')];self.run_observer()
        self.assertIn('authority changed',self.ledger.result['error'])

    def test_closed_window_after_reply_prevents_adoption(self):
        closed=state();closed['captureWindow']['state']='closed';self.states=[state(),closed];self.run_observer()
        self.assertIn('authority changed',self.ledger.result['error'])

    def test_runtime_shutdown_during_capture_prevents_adoption(self):
        self.abort_during=True;self.run_observer();self.assertIsNotNone(self.ledger.result['error'])

    def test_no_window_does_not_spend_request_budget(self):
        s=state();s.update(active=False,captureWindow=None);self.states=[s];self.run_observer()
        self.assertNotIn('request',self.ledger.events);self.assertTrue(self.ledger.stats['exitConfirmed'])

    def test_prepare_failure_still_closes_registered_worker(self):
        self.prepare_error=True;self.run_observer()
        self.assertEqual(self.ledger.events,['registered','closed','finished'])

    def test_result_persistence_failure_cannot_skip_worker_close(self):
        self.ledger.fail_result=True;self.run_observer()
        self.assertTrue(self.sessions[0].closed);self.assertIsNotNone(self.manager.recovery_error)
        self.assertEqual(self.ledger.events[-1],'finished')

    def test_protocol_fault_after_reply_is_recorded_before_adoption(self):
        self.protocol_fault='extra stdout';self.run_observer()
        self.assertIn('protocol_fault',self.ledger.result['error'])

    def test_unknown_close_is_not_reported_as_confirmed(self):
        self.close_error=True;self.run_observer();self.assertFalse(self.ledger.stats['exitConfirmed'])


class ObservationRuntimeHttpTests(unittest.TestCase):
    setUp=http_fixtures.TrialRuntimeHttpTests.setUp
    tearDown=http_fixtures.TrialRuntimeHttpTests.tearDown
    request=http_fixtures.TrialRuntimeHttpTests.request

    def payload(self):return dict(profileId='horizontal-'+'2'*32,artifactSha256='b'*64,expectedExecutorInstance='executor-one')

    def test_invalid_budget_or_control_facts_are_rejected_before_motion(self):
        for extra in (dict(captureBudget=dict(maxFrames=2)),dict(origin=True),dict(captureBudget=True)):
            self.assertEqual(self.request('horizontal-observation-trials',dict(self.payload(),**extra))[0],400)
        self.runtime.executor_request.assert_not_called()

    def test_new_public_start_keeps_private_heartbeat_and_does_not_create_a_mission(self):
        current=state();current['runId']=self.credential['runId'];current['grant']['binding']['runId']=current['runId']
        current['captureWindow']=None
        downstream=self.runtime.executor_request.side_effect
        def request(route,*args,**kwargs):
            if route=='horizontal-observation-trial/start':return copy.deepcopy(self.credential)
            if route=='vertical-trial':return current
            return downstream(route,*args,**kwargs)
        self.runtime.executor_request.side_effect=request
        with patch.object(self.runtime.motion_observations,'begin',return_value={}) as begin:
            code,result=self.request('horizontal-observation-trials',self.payload())
        self.assertEqual(code,202);self.assertNotIn('token',result);self.assertNotIn('ownerInstance',result)
        self.assertTrue(self.beat.wait(1));self.assertEqual(begin.call_args[0][1]['maxFrames'],1)
        self.assertEqual(self.runtime.store.list(),[])

    def test_pending_capture_blocks_new_flight_and_is_visible_in_health(self):
        marker=self.runtime.store.root/'motion_capture_unresolved.json';marker.write_text('{}')
        self.assertEqual(self.request('horizontal-observation-trials',self.payload())[0],409)
        self.runtime.executor_request.assert_not_called()
        status,health=self.request('health');self.assertEqual(status,200)
        self.assertTrue(health['motionCapturePending']);self.assertTrue(health['motionCaptureRecoveryPending'])
        self.assertFalse(health['capabilities']['flight'])

    def test_reconciliation_does_not_accept_fact_or_accounting_overrides(self):
        route='horizontal-observation-trials/vertical-'+'2'*32+'/reconcile-capture'
        self.assertEqual(self.request(route,dict(apiReleased=True))[0],400)
        with patch.object(self.runtime.motion_observations,'reconcile',return_value={'state':'unconfirmed'}) as rec:
            self.assertEqual(self.request(route,{})[0],200);rec.assert_called_once()

    def test_report_keeps_native_result_and_capture_separate(self):
        run='vertical-'+'4'*32;folder=self.runtime.store.root/'vertical_trials'/run;folder.mkdir(parents=True)
        record=dict(runId=run,state='passed',captureMode='checkpoint_rgbd_once')
        (folder/'state.json').write_text(json.dumps(record));(folder/'events.jsonl').write_text('')
        with patch.object(self.runtime.motion_observations,'read',return_value=dict(state='unconfirmed')):
            code,result=self.request('horizontal-observation-trials/'+run+'/report')
        self.assertEqual(code,200);self.assertEqual(result['trial']['state'],'passed')
        self.assertEqual(result['observationCapture']['state'],'unconfirmed');self.assertEqual(result['missionSuccess'],'unknown')
