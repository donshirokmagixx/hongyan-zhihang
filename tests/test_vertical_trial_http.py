"""Admission and private-lease integration checks; temporary data and fake RPC only."""
import copy
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest.mock import Mock, patch

if sys.version_info[:2] == (3, 8):
    import autms_runtime.executor_server

from autms_runtime import __version__
from autms_runtime import executor_server, vertical_trial_service as entry
from autms_runtime.engine import Runtime
from autms_runtime.executor import Executor
from autms_runtime.executor_vertical_preflight import inspect as inspect_preflight
from autms_runtime.idle_upgrade import validate_health
from autms_runtime.preflight_context import PreflightTimeout
from autms_runtime.server import handler
from autms_runtime.store import Conflict, Store
from test_vertical_preflight_http import http_request, payload as preflight_payload
from test_vertical_trial import Clock, binding, limits


ROOT = Path(__file__).resolve().parents[1]


def sample():
    return dict(position=dict(x=0., y=0., z=1.6), orientation=dict(w=1., x=0., y=0., z=0.),
        landed=True, apiControl=False, speed=0., tiltDeg=0., sensorTimestampNs='1000000000',
        collisionTimestampNs='0', hasCollided=False, simulatorPaused=False,
        referencePosition=dict(x=0., y=0., z=1.6), positionSampleSkewSeconds=.02)


def profile():
    t = sample()
    return dict(observedAt=datetime.now(timezone.utc).isoformat(), validitySeconds=60,
        sceneProcessIdentity=binding()['sceneGeneration'], settingsSha256='c'*64,
        homeFrame=dict(bodyPose=dict(pose=t['position'], orientation=t['orientation'])),
        verticalGuardLimits=limits())


class Adapter:
    def __init__(self):self.calls=[]
    def sample(self):return sample()


class TrialEntryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.workspace=Path(self.temp.name);self.store=Store(self.workspace/'research/mainline_20261020/runtime_data')
        self.clock=Clock();self.adapter=Adapter();self.executor=Executor(self.store,lambda:self.adapter,self.clock)
        self.executor.tick();self.addCleanup(self.executor.vertical_context.shutdown)
        self.profile=profile()
        self.load=patch.object(entry,'load_profile',side_effect=lambda *args:copy.deepcopy(self.profile)).start()
        self.scene=patch.object(entry,'scene_process',return_value=binding()['sceneGeneration']).start()
        self.maintenance=patch.object(entry,'maintenance_active',return_value=False).start()
        self.addCleanup(patch.stopall)
        self.snapshot=dict(snapshot=dict(telemetry=sample(),settingsSha256='c'*64),
            refreshedMonotonic=10.,executorInstance=self.executor.session)
        self.refresh_patch=patch.object(self.executor.vertical_context,'request',side_effect=lambda **kwargs:copy.deepcopy(self.snapshot))
        self.refresh=self.refresh_patch.start()

    def payload(self):
        return dict(profileId='admission-'+'1'*32, artifactSha256='b'*64,
            expectedExecutorInstance=self.executor.session,ownerInstance='runtime-one')

    def start(self,value=None):return entry.start(self.executor,self.workspace,self.payload() if value is None else value)

    def test_client_state_or_approval_fields_are_rejected_before_loading(self):
        for key,value in [('telemetry',sample()),('executionEligible',True),('riseMeters',3),('origin',sample()['position'])]:
            with self.subTest(key=key),self.assertRaises(ValueError):self.start(dict(self.payload(),**{key:value}))
        invalid=self.payload();invalid.pop('artifactSha256')
        with self.assertRaises(ValueError):self.start(invalid)
        self.load.assert_not_called();self.refresh.assert_not_called()
        self.assertFalse(self.executor.trial_preparing)

    def test_expired_or_future_observation_is_not_refreshed_by_start(self):
        for offset in (-61,10):
            self.profile['observedAt']=(datetime.now(timezone.utc)+timedelta(seconds=offset)).isoformat()
            with self.subTest(offset=offset),self.assertRaises(Conflict):self.start()
        self.refresh.assert_not_called();self.assertFalse(self.executor.vertical_trial.status()['active'])
        self.assertFalse(self.executor.trial_preparing)

    def test_changed_executor_or_scene_is_rejected_before_snapshot(self):
        with self.assertRaises(Conflict):self.start(dict(self.payload(),expectedExecutorInstance='old-executor'))
        self.load.assert_not_called()
        self.scene.return_value=dict(binding()['sceneGeneration'],pid=999)
        with self.assertRaises(Conflict):self.start()
        self.refresh.assert_not_called()

    def test_busy_flags_and_store_slots_do_not_load_evidence(self):
        for attr in ('current','quarantined','trial_preparing','vertical_preflight_inflight','collision_prepare_pending'):
            with self.subTest(attr=attr),patch.object(self.executor,attr,True),self.assertRaises(Conflict):self.start()
        for method in ('active','active_diagnostic','active_camera_job'):
            with self.subTest(method=method),patch.object(self.store,method,return_value='occupied'),self.assertRaises(Conflict):self.start()
        with patch.object(self.executor.collision_probe,'status',return_value=dict(active=True)),self.assertRaises(Conflict):self.start()
        self.load.assert_not_called()

    def test_camera_quarantine_without_database_slot_still_blocks_admission(self):
        with patch.object(self.executor.camera,'status',return_value=dict(cameraQuarantined=True)),self.assertRaises(Conflict):self.start()
        self.load.assert_not_called()

    def test_orphan_ownership_markers_block_even_without_active_records(self):
        for name in ('execution_unresolved.json','camera_unresolved.json','collision_probe_unresolved.json','vertical_trial_unresolved.json'):
            marker=self.store.root/name;marker.write_text('{}',encoding='utf-8')
            try:
                with self.subTest(marker=name),self.assertRaises(Conflict):self.start()
                self.load.assert_not_called();self.refresh.assert_not_called()
                self.assertFalse(self.executor.trial_preparing)
            finally:marker.unlink()

    def test_changed_settings_pause_or_home_reject_without_marker_or_rpc(self):
        originals=copy.deepcopy(self.snapshot)
        for kind in ('settings','paused','pose'):
            self.snapshot=copy.deepcopy(originals)
            if kind=='settings':self.snapshot['snapshot']['settingsSha256']='d'*64
            elif kind=='paused':self.snapshot['snapshot']['telemetry']['simulatorPaused']=True
            else:self.snapshot['snapshot']['telemetry']['position']['x']=.021
            with self.subTest(kind=kind),self.assertRaises(Conflict):self.start()
        self.assertFalse(self.executor.vertical_trial.marker.exists());self.assertEqual(self.adapter.calls,[])

    def test_snapshot_timeout_or_expired_refresh_cannot_begin(self):
        self.refresh.side_effect=PreflightTimeout('test deadline')
        with self.assertRaises(Conflict):self.start()
        self.refresh.side_effect=lambda **kwargs:copy.deepcopy(self.snapshot)
        self.snapshot['refreshedMonotonic']=8.99
        with self.assertRaises(Conflict):self.start()
        self.assertFalse(self.executor.trial_preparing);self.assertFalse(self.executor.vertical_trial.marker.exists())

    def test_refreshed_instance_sensor_age_and_late_disconnect_are_checked(self):
        original=copy.deepcopy(self.snapshot)
        for change in ('instance','stamp','old','future','disconnect'):
            self.snapshot=copy.deepcopy(original)
            self.executor.connected=True
            if change=='instance':self.snapshot['executorInstance']='old-executor'
            elif change=='stamp':self.snapshot['snapshot']['telemetry']['sensorTimestampNs']='999999999'
            elif change=='old':self.snapshot['refreshedMonotonic']=9.499
            elif change=='future':self.snapshot['refreshedMonotonic']=10.001
            else:
                def disconnected(**kwargs):
                    self.executor.connected=False
                    return copy.deepcopy(self.snapshot)
                self.refresh.side_effect=disconnected
            with self.subTest(change=change),self.assertRaises(Conflict):self.start()
            self.refresh.side_effect=lambda **kwargs:copy.deepcopy(self.snapshot)
        self.assertFalse(self.executor.vertical_trial.marker.exists());self.assertEqual(self.adapter.calls,[])

    def test_real_snapshot_handoff_reads_only_on_worker_before_queueing(self):
        self.refresh_patch.stop();read_threads=[];result={}
        def snapshot():
            read_threads.append(threading.get_ident())
            value=sample();value['sensorTimestampNs']='1200000000'
            return dict(telemetry=value,settingsSha256='c'*64)
        self.adapter.vertical_snapshot=snapshot
        def request():
            try:result['value']=self.start()
            except Exception as failure:result['error']=failure
        requester=threading.Thread(target=request);requester.start()
        deadline=time.monotonic()+1.
        while not self.executor.vertical_context.pending and time.monotonic()<deadline:requester.join(.001)
        worker=threading.Thread(target=self.executor.tick);worker.start()
        worker.join(2);requester.join(2)
        self.assertFalse(worker.is_alive());self.assertFalse(requester.is_alive());self.assertNotIn('error',result)
        self.assertEqual(read_threads,[worker.ident]);self.assertNotEqual(worker.ident,requester.ident)
        self.assertEqual(self.executor.vertical_trial.status()['state'],'queued');self.assertEqual(self.adapter.calls,[])

    def test_position_crosscheck_is_required_before_queueing_any_action(self):
        for change in ('missing','skew','xy','z'):
            self.snapshot['snapshot']['telemetry']=sample()
            t=self.snapshot['snapshot']['telemetry']
            if change=='missing':t.pop('referencePosition')
            elif change=='skew':t['positionSampleSkewSeconds']=.101
            elif change=='xy':t['referencePosition']['x']=.501
            else:t['referencePosition']['z']+=.301
            with self.subTest(change=change),self.assertRaises(ValueError):self.start()
        self.assertFalse(self.executor.vertical_trial.marker.exists());self.assertEqual(self.adapter.calls,[])

    def test_start_records_one_owned_run_and_repeat_never_reissues_token_or_action(self):
        value=self.start();status=self.executor.vertical_trial.status()
        self.assertEqual(status['state'],'queued');self.assertTrue(status['active'])
        self.assertTrue(self.executor.vertical_trial.marker.exists());self.assertEqual(status['commandsSent'],0)
        with self.assertRaises(Conflict):self.start()
        self.assertEqual(self.executor.vertical_trial.status()['runId'],value['runId'])
        self.assertEqual(self.executor.trial_credential['token'],value['token']);self.assertEqual(self.adapter.calls,[])

    def test_wrong_private_owner_token_or_run_cannot_heartbeat_or_abort(self):
        value=self.start();secret={key:value[key] for key in ('runId','ownerInstance','token')}
        for key in secret:
            with self.subTest(key=key),self.assertRaises(Conflict):entry.command(self.executor,'abort',dict(secret,**{key:'wrong'}))
        with self.assertRaises(ValueError):entry.command(self.executor,'heartbeat',dict(secret,telemetry=sample()))
        self.assertIsNone(self.executor.vertical_trial.status()['reason'])
        self.assertTrue(entry.command(self.executor,'heartbeat',secret)['active'])
        entry.command(self.executor,'abort',secret)
        self.assertEqual(self.executor.vertical_trial.status()['reason'],'operator_abort')
        self.assertEqual(self.adapter.calls,[])

    def test_trial_blocks_legacy_flight_preflight_and_upgrade(self):
        self.start()
        diagnostic=self.store.reserve_diagnostic('runtime-other')
        with self.assertRaises(Conflict):self.executor.begin(diagnostic['id'],'runtime-other')
        with self.assertRaises(Conflict):inspect_preflight(self.executor,self.workspace,preflight_payload(self.executor.session))
        with self.assertRaises(Conflict):self.executor.reconcile()
        with self.assertRaises(Conflict):self.executor.recover_ground()
        health=dict(service='autms-executor',workspace=str(self.workspace),pid=os.getpid(),version=__version__,**self.executor.status())
        with self.assertRaisesRegex(ValueError,'Vertical trial'):validate_health(self.workspace,'executor',health)

    def test_ground_reconcile_http_only_schedules_worker_and_rejects_overrides(self):
        self.start();self.executor.vertical_trial.fault('synthetic_restart')
        server=ThreadingHTTPServer(('127.0.0.1',0),executor_server.handler(self.executor,self.workspace))
        worker=threading.Thread(target=lambda:server.serve_forever(poll_interval=.01),daemon=True);worker.start()
        http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        url='http://127.0.0.1:%s/api/executor/'%server.server_port
        try:
            with patch.object(self.executor.vertical_trial,'reconcile_ground') as reconcile:
                self.assertEqual(http_request(http,url,'vertical-trial/reconcile-ground',dict(landed=True))[0],400)
                status,value=http_request(http,url,'vertical-trial/reconcile-ground',{})
                self.assertEqual(status,202);self.assertFalse(value['controlApplied'])
                self.assertTrue(self.executor.trial_reconcile_requested);reconcile.assert_not_called()
                self.assertEqual(http_request(http,url,'camera/begin',dict(cameraJobId='no-slot',ownerInstance='runtime'))[0],409)
            health=http_request(http,url,'vertical-trial')[1]
            self.assertNotIn('token',json.dumps(health));self.assertTrue(health['quarantined'])
            self.assertEqual(self.adapter.calls,[])
        finally:server.shutdown();server.server_close();worker.join(2)

    def test_executor_http_accepts_single_private_lease_and_rejects_duplicate(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),executor_server.handler(self.executor,self.workspace))
        worker=threading.Thread(target=lambda:server.serve_forever(poll_interval=.01),daemon=True);worker.start()
        http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        url='http://127.0.0.1:%s/api/executor/'%server.server_port
        try:
            status,value=http_request(http,url,'vertical-trial/start',self.payload())
            self.assertEqual(status,202)
            secret={key:value[key] for key in ('runId','ownerInstance','token')}
            self.assertEqual(http_request(http,url,'vertical-trial/start',self.payload())[0],409)
            self.assertEqual(http_request(http,url,'vertical-trial/heartbeat',dict(secret,token='wrong'))[0],409)
            self.assertEqual(http_request(http,url,'vertical-trial/heartbeat',secret)[0],200)
            self.assertEqual(http_request(http,url,'vertical-trial/abort',secret)[0],200)
            public=http_request(http,url,'vertical-trial')[1]
            self.assertNotIn('token',json.dumps(public));self.assertEqual(public['reason'],'operator_abort')
            self.assertEqual(self.adapter.calls,[])
        finally:server.shutdown();server.server_close();worker.join(2)

    def test_damaged_trial_archive_cannot_schedule_ground_reconciliation(self):
        self.executor.vertical_trial.current=dict(runId=None,state='quarantined',quarantined=True,
            grant=None,commandsSent=0,reason='unreadable_unresolved_record')
        server=ThreadingHTTPServer(('127.0.0.1',0),executor_server.handler(self.executor,self.workspace))
        worker=threading.Thread(target=lambda:server.serve_forever(poll_interval=.01),daemon=True);worker.start()
        http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        url='http://127.0.0.1:%s/api/executor/'%server.server_port
        try:
            with patch.object(self.executor.vertical_trial,'reconcile_ground') as reconcile:
                status,value=http_request(http,url,'vertical-trial/reconcile-ground',{})
                self.assertEqual(status,409);self.assertIn('archive review',value['error'])
                self.assertFalse(self.executor.trial_reconcile_requested);reconcile.assert_not_called()
            self.assertEqual(self.adapter.calls,[])
        finally:server.shutdown();server.server_close();worker.join(2)

    def active_tick(self,scene,paused=False):
        self.start()
        def trial_sample():
            value=sample();value['sensorTimestampNs']='1200000000';value['simulatorPaused']=paused
            return value
        def enable():
            # Sole worker must persist intent and ownership before native effect.
            marker=json.loads(self.executor.vertical_trial.marker.read_text(encoding='utf-8'))
            self.assertEqual(marker['lastIntent']['action'],'enable')
            self.adapter.calls.append(('enable',threading.get_ident()))
        self.adapter.trial_sample=trial_sample;self.adapter.enable=enable;self.clock.step()
        with patch('autms_runtime.environment_probe.scene_process',return_value=scene) as process:
            worker=threading.Thread(target=self.executor.tick);worker.start();worker.join(2)
            self.assertFalse(worker.is_alive())
            status=self.executor.vertical_trial.status()
        return status,worker.ident,process

    def test_equivalent_windows_scene_spelling_preserves_owner_and_only_worker_enables(self):
        scene=dict(binding()['sceneGeneration'],executable='e:\\SCENE\\cItYeNvIrOn.ExE')
        status,worker_id,_=self.active_tick(scene)
        self.assertEqual(status['state'],'armed');self.assertFalse(status['quarantined'])
        self.assertEqual(self.adapter.calls,[('enable',worker_id)])
        self.assertNotEqual(worker_id,threading.get_ident())
        self.assertEqual(status['commandsSent'],1)

    def test_changed_scene_pid_quarantines_without_any_control_rpc(self):
        status,_,_=self.active_tick(dict(binding()['sceneGeneration'],pid=124))
        self.assertTrue(status['quarantined']);self.assertEqual(status['faultReason'],'scene_generation_changed')
        self.assertEqual(self.adapter.calls,[]);self.assertEqual(status['commandsSent'],0)

    def test_changed_scene_creation_quarantines_without_any_control_rpc(self):
        status,_,_=self.active_tick(dict(binding()['sceneGeneration'],creationTicks='134376000000000002'))
        self.assertTrue(status['quarantined']);self.assertEqual(status['faultReason'],'scene_generation_changed')
        self.assertEqual(self.adapter.calls,[]);self.assertEqual(status['commandsSent'],0)

    def test_paused_simulator_quarantines_on_first_tick_before_control_rpc(self):
        status,_,process=self.active_tick(binding()['sceneGeneration'],paused=True)
        self.assertTrue(status['quarantined']);self.assertEqual(status['faultReason'],'simulator_paused_or_pause_state_unknown')
        self.assertEqual(self.adapter.calls,[]);self.assertEqual(status['commandsSent'],0);process.assert_not_called()

    def test_unknown_pause_quarantines_on_first_tick_before_control_rpc(self):
        status,_,process=self.active_tick(binding()['sceneGeneration'],paused=None)
        self.assertTrue(status['quarantined']);self.assertEqual(status['faultReason'],'simulator_paused_or_pause_state_unknown')
        self.assertEqual(self.adapter.calls,[]);self.assertEqual(status['commandsSent'],0);process.assert_not_called()


class TrialRuntimeHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.runtime=Runtime(ROOT,self.temp.name,capture=lambda record:None)
        self.release=threading.Event();self.beat=threading.Event();self.calls=[]
        self.credential=dict(runId='vertical-'+'2'*32,token='private-token',ownerInstance=self.runtime.session,
            executorInstance='executor-one',ttlSeconds=3.,state='queued',profileAgeSeconds=.2)
        def downstream(route,value=None,**kwargs):
            self.calls.append((route,copy.deepcopy(value)))
            if route=='vertical-trial/start':return copy.deepcopy(self.credential)
            if route=='vertical-trial/heartbeat':
                self.beat.set();return dict(active=not self.release.is_set())
            if route=='vertical-trial/abort':return dict(active=True,state='stopping')
            if route=='vertical-trial':return dict(active=False,state='idle')
            raise AssertionError(route)
        self.runtime.executor_request=Mock(side_effect=downstream)
        self.maintenance=patch('autms_runtime.engine.maintenance_active',return_value=False);self.maintenance.start()
        self.server=ThreadingHTTPServer(('127.0.0.1',0),handler(self.runtime))
        self.worker=threading.Thread(target=lambda:self.server.serve_forever(poll_interval=.01),daemon=True);self.worker.start()
        self.url='http://127.0.0.1:%s/api/runtime/'%self.server.server_port
        self.http=urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def tearDown(self):
        self.release.set();self.server.shutdown();self.server.server_close();self.worker.join(2)
        self.runtime.close();self.maintenance.stop();self.temp.cleanup()

    def request(self,route,value=None):return http_request(self.http,self.url,route,value)

    def payload(self):return dict(profileId='admission-'+'1'*32,artifactSha256='b'*64,expectedExecutorInstance='executor-one')

    def test_runtime_keeps_private_lease_and_heartbeats_without_browser_polling(self):
        status,value=self.request('vertical-trials',self.payload())
        self.assertEqual(status,202);self.assertNotIn('token',value);self.assertNotIn('ownerInstance',value)
        self.assertTrue(self.beat.wait(1))
        secret=self.runtime.vertical_trial_credentials[value['runId']]
        self.assertEqual(secret['token'],'private-token')
        self.assertEqual(self.calls[0],('vertical-trial/start',dict(self.payload(),ownerInstance=self.runtime.session)))
        self.assertEqual(self.request('vertical-trials/'+value['runId']+'/abort',{})[0],200)
        self.assertIn(('vertical-trial/abort',secret),self.calls)
        self.assertEqual(self.runtime.store.list(),[]);self.assertFalse(value.get('missionSuccess',False))

    def test_runtime_rejects_client_control_facts_and_unknown_abort_owner(self):
        self.assertEqual(self.request('vertical-trials',dict(self.payload(),token='browser-token'))[0],400)
        self.assertEqual(self.request('vertical-trials',dict(self.payload(),telemetry=sample()))[0],400)
        self.assertEqual(self.request('vertical-trials/vertical-'+'3'*32+'/abort',{})[0],409)
        self.runtime.executor_request.assert_not_called()

    def test_occupied_or_unresolved_runtime_never_submits_motion(self):
        for method in ('active','active_diagnostic','active_camera_job','pending_recoveries'):
            with self.subTest(method=method),patch.object(self.runtime.store,method,return_value='occupied'):
                self.assertEqual(self.request('vertical-trials',self.payload())[0],409)
        with patch.object(self.runtime.surveys,'pending',return_value=['unfinished']):
            self.assertEqual(self.request('vertical-trials',self.payload())[0],409)
        marker=self.runtime.store.root/'vertical_trial_unresolved.json';marker.write_text('{}',encoding='utf-8')
        self.assertEqual(self.request('vertical-trials',self.payload())[0],409)
        self.runtime.executor_request.assert_not_called()

    def test_capability_and_read_only_current_status_are_exposed(self):
        health=self.request('health')[1]
        self.assertTrue(health['capabilities']['baseAdmission']);self.assertTrue(health['capabilities']['guardedVerticalTrial'])
        self.assertFalse(health['capabilities']['flight'])
        self.assertEqual(self.request('vertical-trials/current'),(200,dict(active=False,state='idle')))
        self.assertEqual(self.runtime.store.list(),[])

    def test_report_preserves_unknown_mission_completion_and_excludes_private_token(self):
        run_id='vertical-'+'4'*32;folder=self.runtime.store.root/'vertical_trials'/run_id;folder.mkdir(parents=True)
        state=dict(runId=run_id,state='passed',targetReached=True)
        (folder/'state.json').write_text(json.dumps(state),encoding='utf-8')
        (folder/'events.jsonl').write_text(json.dumps(dict(kind='native_ground_confirmed'))+'\n',encoding='utf-8')
        status,value=self.request('vertical-trials/'+run_id+'/report')
        self.assertEqual(status,200);self.assertEqual(value['trial'],state)
        self.assertEqual(value['missionSuccess'],'unknown');self.assertFalse(value['acceptedAsCompletionEvidence'])
        self.assertNotIn('token',json.dumps(value))


if __name__=='__main__':unittest.main()
