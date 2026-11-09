"""Vertical preflight wire checks; temporary HTTP/data and fake adapters only."""
import copy
import hashlib
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import Mock, patch

# The legacy SDK interpreter needs its existing scoped SQLite bootstrap first.
if sys.version_info[:2]==(3,8):
    import autms_runtime.executor_server

from autms_runtime import __version__
from autms_runtime import executor_vertical_preflight as entry
from autms_runtime import executor_server
from autms_runtime.engine import Runtime
from autms_runtime.executor import Executor
from autms_runtime.flight_adapter import AirSimAdapter
from autms_runtime.idle_upgrade import validate_health
from autms_runtime.server import handler
from autms_runtime.store import Store,Conflict
from test_environment_scene_probe import SceneClient,vector


ROOT=Path(__file__).resolve().parents[1]


def payload(instance='executor-one'):
    return dict(evidenceId='liftoff-'+'a'*32,artifactSha256='b'*64,riseMeters=3.,
        expectedExecutorInstance=instance,commandId='readonly-check-1')


def blocked_report():
    return dict(state='blocked',actionGranted=False,executionEligible=False,
        acceptedAsCompletionEvidence=False,controlApplied=False)


def http_request(http,url,route,value=None):
    request=urllib.request.Request(url+route,data=None if value is None else json.dumps(value).encode('utf-8'),
        headers={'Content-Type':'application/json'})
    try:
        with http.open(request,timeout=5) as reply:return reply.status,json.load(reply)
    except urllib.error.HTTPError as failure:
        return failure.code,json.loads(failure.read())


class RuntimeHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.runtime=Runtime(ROOT,self.temp.name,capture=lambda record:None)
        self.runtime.executor_request=Mock(return_value=blocked_report())
        self.release=threading.Event()
        self.server=ThreadingHTTPServer(('127.0.0.1',0),handler(self.runtime))
        self.worker=threading.Thread(target=lambda:self.server.serve_forever(poll_interval=.01),daemon=True)
        self.worker.start()
        self.url='http://127.0.0.1:%s/api/runtime/'%self.server.server_port
        self.http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.maintenance=patch('autms_runtime.engine.maintenance_active',return_value=False)
        self.maintenance.start()

    def tearDown(self):
        self.release.set()
        self.server.shutdown();self.server.server_close();self.worker.join(2)
        self.maintenance.stop();self.runtime.close();self.temp.cleanup()

    def request(self,route,value=None):return http_request(self.http,self.url,route,value)

    def test_only_five_reference_fields_are_accepted_before_downstream_call(self):
        bad=[dict(payload(),execute=True),dict(payload(),pose=dict(x=0,y=0,z=-3)),
            dict(payload(),facts=dict(singleControlOwnerVerified=True)),dict(payload(),riseMeters=0),
            dict(payload(),riseMeters=3.1),dict(payload(),riseMeters=True),
            dict(payload(),evidenceId='../outside'),dict(payload(),artifactSha256='bad')]
        missing=payload();missing.pop('expectedExecutorInstance');bad.append(missing)
        for value in bad:
            with self.subTest(value=value):self.assertEqual(self.request('vertical/preflight',value)[0],400)
        self.runtime.executor_request.assert_not_called()
        self.assertFalse(self.runtime.vertical_preflight_inflight)

    def test_reference_only_post_forwards_blocked_shadow_response(self):
        status,value=self.request('vertical/preflight',payload())
        self.assertEqual(status,200);self.assertEqual(value,blocked_report())
        self.runtime.executor_request.assert_called_once_with('vertical/preflight',payload(),timeout=12)
        self.assertEqual(self.runtime.store.list(),[])
        self.assertIsNone(self.runtime.store.active_diagnostic());self.assertFalse(self.runtime.vertical_preflight_inflight)

    def test_busy_or_maintenance_rejects_without_calling_executor(self):
        for method in ('active','active_diagnostic','active_camera_job','pending_recoveries'):
            with self.subTest(method=method),patch.object(self.runtime.store,method,return_value='occupied'):
                self.assertEqual(self.request('vertical/preflight',payload())[0],409)
        with patch.object(self.runtime.surveys,'pending',return_value=['unfinished']):
            self.assertEqual(self.request('vertical/preflight',payload())[0],409)
        self.maintenance.stop()
        self.maintenance=patch('autms_runtime.engine.maintenance_active',return_value=True);self.maintenance.start()
        self.assertEqual(self.request('vertical/preflight',payload())[0],409)
        self.runtime.executor_request.assert_not_called()

    def test_health_exposes_capability_and_pending_until_downstream_exits(self):
        entered=threading.Event();outcome={}
        def downstream(*args,**kwargs):
            entered.set();self.release.wait(2);return blocked_report()
        self.runtime.executor_request.side_effect=downstream
        request_thread=threading.Thread(target=lambda:outcome.update(result=self.request('vertical/preflight',payload())))
        request_thread.start();self.assertTrue(entered.wait(1))
        status,health=self.request('health')
        self.assertEqual(status,200);self.assertTrue(health['capabilities']['verticalPreflight'])
        self.assertTrue(health['verticalPreflightPending'])
        with self.assertRaisesRegex(ValueError,'preflight is still running'):
            validate_health(ROOT,'runtime',health)
        self.release.set();request_thread.join(2)
        self.assertFalse(request_thread.is_alive());self.assertEqual(outcome['result'][0],200)
        self.assertFalse(self.request('health')[1]['verticalPreflightPending'])

    def test_downstream_failure_clears_runtime_pending_and_keeps_data_unmodified(self):
        self.runtime.executor_request.side_effect=Conflict('executor changed')
        status,_=self.request('vertical/preflight',payload())
        self.assertEqual(status,409);self.assertFalse(self.runtime.vertical_preflight_inflight)
        self.assertEqual(self.runtime.store.list(),[])


class Clock:
    def __init__(self):self.value=10.
    def __call__(self):return self.value


class SnapshotAdapter:
    def __init__(self):
        self.stamp=1;self.freeze=False;self.snapshot_threads=[];self.sample_threads=[];self.calls=[]
        self.sample_value=dict(landed=True,apiControl=False,position=dict(x=0.,y=0.,z=1.6),speed=0.,
            tiltDeg=0.,orientation=dict(w=1.,x=0.,y=0.,z=0.),hasCollided=False,
            collisionTimestampNs='0',sensorTimestampNs='1')

    def sample(self):
        self.sample_threads.append(threading.get_ident())
        if not self.freeze:self.stamp+=1
        result=copy.deepcopy(self.sample_value);result['sensorTimestampNs']=str(self.stamp)
        return result

    def vertical_snapshot(self):
        self.snapshot_threads.append(threading.get_ident())
        return dict(telemetry=self.sample(),settingsSha256='c'*64)


class ExecutorEntryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.workspace=Path(self.temp.name)
        self.store=Store(self.workspace/'data');self.clock=Clock();self.adapter=SnapshotAdapter()
        self.executor=Executor(self.store,lambda:self.adapter,self.clock);self.executor.tick()
        self.addCleanup(self.cleanup)
        self.children=[]

    def cleanup(self):
        self.executor.vertical_context.shutdown()
        for thread in self.children:
            thread.join(2);self.assertFalse(thread.is_alive())
        self.temp.cleanup()

    def inspect_thread(self,result,request=None):
        def inspect():
            try:result['value']=entry.inspect(self.executor,self.workspace,request or payload(self.executor.session))
            except Exception as error:result['error']=error
        thread=threading.Thread(target=inspect);self.children.append(thread);thread.start()
        deadline=time.monotonic()+1.
        while not self.executor.vertical_context.pending and thread.is_alive() and time.monotonic()<deadline:
            thread.join(.001)
        return thread

    def test_request_refresh_is_only_read_by_worker_and_report_is_hash_bound_without_lease(self):
        threads=[];source=self.workspace/'source.bin';source.write_bytes(b'immutable-source')
        before=hashlib.sha256(source.read_bytes()).hexdigest()
        evidence=dict(frozen=True)
        def load(*args):
            threads.append(('load',threading.get_ident()))
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),before)
            return evidence
        def evaluate(request,context,loaded):
            threads.append(('evaluate',threading.get_ident()))
            self.assertEqual(loaded,evidence)
            self.assertEqual(context['settingsSha256'],'c'*64)
            self.assertEqual(context['telemetryTimestampAdvancedMonotonic'],10.)
            return blocked_report()
        with patch.object(entry,'load_liftoff_evidence',side_effect=load), \
             patch.object(entry,'scene_process',return_value=dict(pid=1,creationTicks='1',executable='fake')), \
             patch.object(entry,'evaluate_loaded_vertical_preflight',side_effect=evaluate):
            result={};http_thread=self.inspect_thread(result)
            self.assertTrue(self.executor.status()['verticalPreflightPending'])
            self.assertEqual(self.adapter.snapshot_threads,[])
            worker=threading.Thread(target=self.executor.tick);self.children.append(worker);worker.start()
            http_thread.join(2);worker.join(2)
        self.assertNotIn('error',result)
        self.assertEqual(self.adapter.snapshot_threads,[worker.ident])
        self.assertTrue(all(ident==http_thread.ident and ident!=worker.ident for _,ident in threads))
        self.assertEqual([kind for kind,_ in threads],['load','evaluate'])
        value=result['value'];path=self.store.root/'vertical_preflights'/(value['reportId']+'.json')
        raw=path.read_bytes();stored=json.loads(raw)
        self.assertEqual(hashlib.sha256(raw).hexdigest(),value['reportSha256'])
        self.assertEqual(stored,{key:item for key,item in value.items() if key!='reportSha256'})
        with self.assertRaises(FileExistsError):entry._json(path,dict(rewrite=True))
        self.assertEqual(path.read_bytes(),raw)
        self.assertFalse(value['actionGranted']);self.assertFalse(value['controlLeaseCreated'])
        self.assertFalse(value['motionQueued']);self.assertFalse(value['executionEligible'])
        self.assertFalse(value['controlApplied']);self.assertIsNone(self.executor.lease)
        self.assertIsNone(self.store.active_diagnostic());self.assertIsNone(self.store.active_camera_job())
        self.assertEqual(self.adapter.calls,[]);self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),before)
        self.assertFalse(self.executor.status()['verticalPreflightPending'])

    def test_frozen_sensor_cannot_refresh_timestamp_advanced_age(self):
        self.adapter.freeze=True
        self.clock.value=12.;self.executor.tick()
        self.assertEqual(self.executor.telemetry_received_at,12.)
        self.assertEqual(self.executor.telemetry_advanced_at,10.)
        contexts=[]
        def evaluate(request,context,evidence):contexts.append(context);return blocked_report()
        with patch.object(entry,'load_liftoff_evidence',return_value={}), \
             patch.object(entry,'scene_process',return_value=dict(pid=1,creationTicks='1',executable='fake')), \
             patch.object(entry,'evaluate_loaded_vertical_preflight',side_effect=evaluate):
            result={};http_thread=self.inspect_thread(result)
            worker=threading.Thread(target=self.executor.tick);self.children.append(worker);worker.start()
            http_thread.join(2);worker.join(2)
        self.assertNotIn('error',result)
        self.assertEqual(contexts[0]['telemetryTimestampAdvancedMonotonic'],10.)
        self.assertEqual(contexts[0]['telemetryReceivedMonotonic'],12.)
        self.assertEqual(contexts[0]['evaluatedMonotonic'],12.)
        self.assertEqual(self.adapter.snapshot_threads,[worker.ident]);self.assertEqual(self.adapter.calls,[])

    def test_worker_rejects_queued_snapshot_when_camera_is_quarantined(self):
        result={}
        def request():
            try:result['value']=self.executor.vertical_context.request(.5)
            except Exception as error:result['error']=error
        requester=threading.Thread(target=request);self.children.append(requester);requester.start()
        deadline=time.monotonic()+.5
        while not self.executor.vertical_context.pending and time.monotonic()<deadline:requester.join(.001)
        with patch.object(self.executor.camera,'status',return_value=dict(cameraQuarantined=True)):
            self.executor.tick()
        requester.join(1)
        self.assertIn('error',result);self.assertEqual(self.adapter.snapshot_threads,[])
        self.assertFalse(self.executor.vertical_context.pending)

    def test_refreshed_sensor_older_than_cache_is_rejected_before_evaluation(self):
        original=self.adapter.vertical_snapshot
        def older():
            result=original();result['telemetry']['sensorTimestampNs']='1';return result
        self.adapter.vertical_snapshot=older
        with patch.object(entry,'load_liftoff_evidence',return_value={}), \
             patch.object(entry,'scene_process',return_value=dict(pid=1,creationTicks='1',executable='fake')), \
             patch.object(entry,'evaluate_loaded_vertical_preflight') as evaluate:
            result={};http_thread=self.inspect_thread(result)
            worker=threading.Thread(target=self.executor.tick);self.children.append(worker);worker.start()
            http_thread.join(2);worker.join(2)
        self.assertIsInstance(result.get('error'),Conflict);evaluate.assert_not_called()
        self.assertFalse(self.executor.vertical_preflight_inflight)
        self.assertFalse((self.store.root/'vertical_preflights').exists())

    def test_diagnostic_camera_quarantine_and_maintenance_block_before_loading(self):
        for method in ('active_diagnostic','active_camera_job','active'):
            with self.subTest(method=method),patch.object(self.store,method,return_value='occupied'), \
                 patch.object(entry,'load_liftoff_evidence') as load:
                with self.assertRaises(Conflict):entry.inspect(self.executor,self.workspace,payload())
                load.assert_not_called()
        with patch.object(entry,'maintenance_active',return_value=True),patch.object(entry,'load_liftoff_evidence') as load:
            with self.assertRaises(Conflict):entry.inspect(self.executor,self.workspace,payload())
            load.assert_not_called()
        with patch.object(self.executor.camera,'status',return_value=dict(cameraQuarantined=True)), \
             patch.object(entry,'load_liftoff_evidence') as load:
            with self.assertRaises(Conflict):entry.inspect(self.executor,self.workspace,payload())
            load.assert_not_called()
        self.assertFalse(self.executor.vertical_preflight_inflight);self.assertEqual(self.adapter.snapshot_threads,[])

    def test_pending_read_blocks_executor_upgrade_and_new_diagnostic(self):
        self.executor.vertical_preflight_inflight=True
        health=dict(service='autms-executor',workspace=str(self.workspace),pid=os.getpid(),version=__version__,
            **self.executor.status())
        with self.assertRaisesRegex(ValueError,'preflight is still running'):
            validate_health(self.workspace,'executor',health)
        diagnostic=self.store.reserve_diagnostic('runtime-owner')
        with self.assertRaises(Conflict):self.executor.begin(diagnostic['id'],'runtime-owner')
        self.assertEqual(self.adapter.calls,[])

    def test_executor_http_route_delegates_read_only_inspection_and_health(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),executor_server.handler(self.executor,self.workspace))
        worker=threading.Thread(target=lambda:server.serve_forever(poll_interval=.01),daemon=True);worker.start()
        http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        url='http://127.0.0.1:%s/api/executor/'%server.server_port
        try:
            with patch.object(entry,'inspect',return_value=blocked_report()) as inspect:
                self.assertEqual(http_request(http,url,'vertical/preflight',payload()),(200,blocked_report()))
                inspect.assert_called_once_with(self.executor,self.workspace,payload())
            self.executor.vertical_preflight_inflight=True
            status,health=http_request(http,url,'health')
            self.assertEqual(status,200);self.assertTrue(health['verticalPreflightPending'])
        finally:
            self.executor.vertical_preflight_inflight=False
            server.shutdown();server.server_close();worker.join(2)


class SettingsClient(SceneClient):
    def __init__(self):
        super().__init__();self.raw='{"SimMode":"Multirotor"}'
    def simGetCollisionInfo(self):
        self.calls.append('simGetCollisionInfo')
        from types import SimpleNamespace
        return SimpleNamespace(time_stamp=0,has_collided=False)
    def getSettingsString(self):self.calls.append('getSettingsString');return self.raw
    def simIsPause(self):return False


class AdapterSnapshotTests(unittest.TestCase):
    def adapter(self):
        value=AirSimAdapter.__new__(AirSimAdapter);value.client=SettingsClient();return value

    def test_real_snapshot_logic_brackets_settings_with_two_fake_state_reads(self):
        adapter=self.adapter();value=adapter.vertical_snapshot()
        self.assertEqual(value['settingsSha256'],hashlib.sha256(adapter.client.raw.encode()).hexdigest())
        self.assertEqual(adapter.client.calls.count('getMultirotorState'),2)
        settings=adapter.client.calls.index('getSettingsString')
        self.assertLess(adapter.client.calls.index('getMultirotorState'),settings)
        self.assertEqual(adapter.client.calls[settings+1],'getMultirotorState')
        self.assertEqual(value['telemetry']['sensorTimestampNs'],'102')
        self.assertFalse(any(name.startswith(('simSet','armDisarm','takeoff','move','enableApiControl')) for name in adapter.client.calls))

    def test_invalid_settings_or_frozen_state_cannot_become_fresh_snapshot(self):
        for raw in ('[]','not-json','x'*(1024*1024+1)):
            with self.subTest(raw_length=len(raw)):
                adapter=self.adapter();adapter.client.raw=raw
                with self.assertRaises(ValueError):adapter.vertical_snapshot()
        adapter=self.adapter();adapter.client.timestamp_reversed=True
        with self.assertRaisesRegex(ValueError,'fresh stationary'):adapter.vertical_snapshot()

    def test_adjacent_equal_physics_ticks_wait_for_a_new_sample(self):
        adapter=self.adapter();original=adapter.client.getMultirotorState
        ticks=iter([101,101,102])
        def sample(*args,**kwargs):
            value=original(*args,**kwargs);value.timestamp=next(ticks);return value
        adapter.client.getMultirotorState=sample
        with patch('autms_runtime.flight_adapter.time.sleep') as wait:
            result=adapter.vertical_snapshot()
        self.assertEqual(result['telemetry']['sensorTimestampNs'],'102')
        wait.assert_called_once_with(.02)


if __name__=='__main__':unittest.main()
