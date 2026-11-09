"""Native dwell publication only: temporary journals and synthetic telemetry."""
import copy
import hashlib
import json
from http.server import ThreadingHTTPServer
import threading
import unittest
import urllib.request
from unittest.mock import patch

from autms_runtime import executor_server, horizontal_admission, vertical_trial, vertical_trial_service as service
from autms_runtime.store import Conflict
import test_horizontal_trial as fixture
import test_horizontal_trial_http as http_fixture
import test_vertical_trial_http as vertical_http


class ObservationWindowTests(unittest.TestCase):
    def setUp(self):
        self.helper=fixture.HorizontalTrialTests();self.helper.setUp();self.addCleanup(self.helper.doCleanups)
        self.h=self.helper.h;self.enabled=True;self.original_begin=self.h.trial.begin
        self.h.trial.begin=lambda *args,**kwargs:self.original_begin(*args,**dict(kwargs,observation_enabled=self.enabled))
        original_sample=self.h.sample
        self.h.sample=lambda **changes:dict(original_sample(**changes),simulatorPaused=False)

    def checkpoint(self):
        self.helper.enter();self.helper.x=.36
        value=self.helper.advance_to('checkpoint')
        self.assertEqual(value['state'],'horizontal');return value

    def event_rows(self):
        path=self.h.trial._folder()/'events.jsonl'
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]

    def test_window_opens_after_real_stop_with_exact_run_plan_sensor_reference(self):
        value=self.checkpoint();window=value['captureWindow']
        self.assertEqual(value['captureMode'],'checkpoint_rgbd_once')
        self.assertEqual(window['state'],'open');self.assertGreater(window['remainingSeconds'],0)
        self.assertLessEqual(window['remainingSeconds'],1.)
        self.assertEqual(window['binding'],self.h.trial.current['grant']['binding'])
        self.assertEqual(window['origin'],dict(x=0.,y=0.,z=0.))
        self.assertEqual(window['anchorZ'],-2.805)
        self.assertEqual(window['settingsSha256'],'c'*64)
        self.assertEqual(window['profileReference'],self.helper.ref)
        self.assertEqual(window['openedSensorTimestampNs'],value['lastTelemetry']['sensorTimestampNs'])
        self.assertEqual(window['evidenceState'],'not_collected');self.assertFalse(window['acceptedAsCompletionEvidence'])
        self.assertNotIn('captureWindowTiming',value)
        self.assertEqual([e['kind'] for e in self.event_rows()].count('capture_window_opened'),1)

    def test_plain_horizontal_route_never_publishes_capture_window(self):
        self.enabled=False;value=self.checkpoint()
        self.assertNotIn('captureMode',value);self.assertNotIn('captureWindow',value)
        self.assertFalse(any(e['kind'].startswith('capture_window_') for e in self.event_rows()))

    def test_status_is_read_only_and_remaining_uses_only_executor_clock(self):
        value=self.checkpoint();folder=self.h.trial._folder()
        before={p.name:p.read_bytes() for p in folder.iterdir()};calls=list(self.h.adapter.calls)
        initial=value['captureWindow']['remainingSeconds'];self.h.clock.step(.1)
        for _ in range(5):status=self.h.trial.status()
        self.assertAlmostEqual(status['captureWindow']['remainingSeconds'],initial-.1)
        self.assertEqual(before,{p.name:p.read_bytes() for p in folder.iterdir()})
        self.assertEqual(calls,self.h.adapter.calls)

    def test_stale_read_closes_derived_window_without_persisting_or_reopening(self):
        self.checkpoint();before=self.h.trial.marker.read_bytes();self.h.clock.step(.51)
        status=self.h.trial.status()
        self.assertEqual(status['captureWindow']['state'],'closed');self.assertEqual(status['captureWindow']['remainingSeconds'],0.)
        self.assertEqual(before,self.h.trial.marker.read_bytes())
        self.assertEqual(self.h.trial.current['captureWindow']['state'],'open')
        # A resumed tick handles the stale native stage; no motion is replayed.
        status=self.h.send(heartbeat=False)
        self.assertTrue(status['quarantined'])
        self.assertEqual(status['captureWindow']['state'],'closed')
        self.assertEqual([e['kind'] for e in self.event_rows()].count('capture_window_closed'),1)

    def test_departure_closes_once_and_does_not_extend_the_original_dwell(self):
        value=self.checkpoint();opened=self.h.clock.now;window_id=value['captureWindow']['windowId']
        value=self.helper.advance_to('returning')
        self.assertLessEqual(self.h.clock.now-opened,1.2+1e-9)
        self.assertEqual(value['captureWindow']['state'],'closed');self.assertEqual(value['captureWindow']['windowId'],window_id)
        self.assertEqual(value['captureWindow']['remainingSeconds'],0.)
        for _ in range(2):self.h.send()
        kinds=[e['kind'] for e in self.event_rows()]
        self.assertEqual(kinds.count('capture_window_opened'),1);self.assertEqual(kinds.count('capture_window_closed'),1)

    def test_unconfirmed_stop_and_invalid_pause_never_open_window(self):
        self.helper.enter();self.helper.x=.36
        for _ in range(4):value=self.h.send(speed=.1)
        self.assertNotIn('captureWindow',value)
        original_sample=self.h.sample
        self.h.sample=lambda **changes:dict(original_sample(**changes),simulatorPaused=True)
        value=self.helper.advance_to('checkpoint')
        self.assertNotIn('captureWindow',value)

    def test_foreign_binding_is_never_exposed_as_open(self):
        self.checkpoint();self.h.trial.current['captureWindow']['binding']['commandId']='foreign'
        value=self.h.trial.status()
        self.assertEqual(value['captureWindow']['state'],'closed');self.assertEqual(value['captureWindow']['remainingSeconds'],0.)

    def test_abort_closes_authority_immediately_and_tick_journals_once(self):
        self.checkpoint();self.h.trial.abort(self.h.bound)
        self.assertEqual(self.h.trial.status()['captureWindow']['state'],'closed')
        self.h.send()
        self.assertEqual([e['kind'] for e in self.event_rows()].count('capture_window_closed'),1)
        self.assertEqual(self.h.trial.status()['captureWindow']['state'],'closed')

    def test_restart_cannot_revive_window_or_replay_native_command(self):
        self.checkpoint();calls=list(self.h.adapter.calls)
        restored=vertical_trial.VerticalTrial(self.h.root,self.h.clock)
        value=restored.status()
        self.assertTrue(value['quarantined']);self.assertEqual(value['captureWindow']['state'],'closed')
        self.assertEqual(value['captureWindow']['remainingSeconds'],0.)
        restored.tick(self.h.adapter,self.h.sample(),self.h.bound)
        self.assertEqual(calls,self.h.adapter.calls)

    def test_incomplete_stored_window_remains_readable_blocked_without_any_motion(self):
        self.checkpoint();record=json.loads(self.h.trial.marker.read_text(encoding='utf-8'))
        record['captureWindowTiming']['expiresMonotonic']='unknown'
        self.h.trial.marker.write_text(json.dumps(record),encoding='utf-8')
        restored=vertical_trial.VerticalTrial(self.h.root,self.h.clock)
        status=restored.status()
        self.assertTrue(status['quarantined']);self.assertIn('unreadable_unresolved_record',status['reason'])
        self.assertNotIn('captureWindow',status)

    def test_capture_mode_is_explicit_bool_and_not_available_to_vertical_only_grant(self):
        for value in (1,'yes',None):
            self.enabled=value
            with self.subTest(value=value),self.assertRaises(ValueError):self.h.start()
        self.enabled=False
        grant=vertical_trial.make_validated_grant(self.h.bound,dict(x=0.,y=0.,z=0.),vertical_http.limits(),
            dict(id='profile-a',artifactSha256='b'*64),'c'*64)
        with self.assertRaises(ValueError):self.original_begin(grant,self.h.sample(),observation_enabled=True)

    def test_marker_capture_mode_and_window_expiry_cannot_change(self):
        self.checkpoint();raw=self.h.trial.marker.read_bytes();marker=json.loads(raw)
        marker['captureMode']='client-selected-mode'
        self.h.trial.marker.write_text(json.dumps(marker),encoding='utf-8')
        with self.assertRaises(RuntimeError):self.h.trial._persist()
        self.h.trial.marker.write_bytes(raw);marker=json.loads(raw)
        marker['captureWindowTiming']['expiresMonotonic']+=1
        self.h.trial.marker.write_text(json.dumps(marker),encoding='utf-8');calls=len(self.h.adapter.calls)
        value=self.h.send();self.assertTrue(value['quarantined']);self.assertEqual(len(self.h.adapter.calls),calls)


class ObservationEntryTests(unittest.TestCase):
    setUp=vertical_http.TrialEntryTests.setUp
    payload=http_fixture.HorizontalEntryTests.payload
    prepare=http_fixture.HorizontalEntryTests.prepare

    def test_server_only_mode_binds_plan_and_does_not_accept_client_sensor_or_window(self):
        horizontal,loader,factory,begin=self.prepare()
        result=service.start_horizontal_observation(self.executor,self.workspace,self.payload())
        self.assertEqual(result['captureMode'],'checkpoint_rgbd_once')
        self.assertIs(begin.call_args[1]['observation_enabled'],True)
        grant=begin.call_args[0][0]._data
        expected=dict(profile=horizontal['sourceBaseAdmission'],scene=horizontal['sceneProcessIdentity'],
            origin=vertical_http.sample()['position'],horizontalProfile=dict(id=self.payload()['profileId'],artifactSha256='b'*64),
            captureMode='checkpoint_rgbd_once')
        self.assertEqual(grant['binding']['planSha256'],hashlib.sha256(json.dumps(expected,sort_keys=True).encode()).hexdigest())
        for key in ('captureMode','windowId','sensor','observation_enabled'):
            with self.subTest(key=key),self.assertRaises(ValueError):
                service.start_horizontal_observation(self.executor,self.workspace,dict(self.payload(),**{key:True}))

    def test_unresolved_capture_marker_blocks_direct_start_before_geometry_or_rpc(self):
        _,loader,_,begin=self.prepare()
        (self.store.root/'motion_capture_unresolved.json').write_text('{}')
        for entry in (service.start_horizontal,service.start_horizontal_observation):
            with self.assertRaises(Conflict):entry(self.executor,self.workspace,self.payload())
        loader.assert_not_called();begin.assert_not_called();self.assertFalse(self.adapter.calls)

    def test_http_start_opt_in_and_capture_marker_block_all_new_control_work(self):
        _,loader,_,begin=self.prepare()
        server=ThreadingHTTPServer(('127.0.0.1',0),executor_server.handler(self.executor,self.workspace))
        thread=threading.Thread(target=lambda:server.serve_forever(poll_interval=.01),daemon=True);thread.start()
        http=urllib.request.build_opener(urllib.request.ProxyHandler({}));url='http://127.0.0.1:%s/api/executor/'%server.server_port
        try:
            code,result=vertical_http.http_request(http,url,'horizontal-observation-trial/start',self.payload())
            self.assertEqual(code,202);self.assertEqual(result['captureMode'],'checkpoint_rgbd_once')
            (self.store.root/'motion_capture_unresolved.json').write_text('{}')
            routes=('horizontal-observation-trial/start','horizontal-trial/start','vertical-trial/start',
                    'camera/begin','camera/recover','vertical/preflight','collision-probe/start','begin')
            for route in routes:
                with self.subTest(route=route):self.assertEqual(vertical_http.http_request(http,url,route,self.payload())[0],409)
            self.assertEqual(vertical_http.http_request(http,url,'vertical-trial')[0],200)
            self.assertEqual(self.adapter.calls,[])
        finally:server.shutdown();server.server_close();thread.join(2)
