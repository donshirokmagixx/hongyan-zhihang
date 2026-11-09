"""Horizontal immutable-reference handoff and browser-independent lease checks."""
import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from http.server import ThreadingHTTPServer
import threading
import urllib.request
from unittest.mock import Mock, patch
import unittest

import test_vertical_trial_http as vertical
from autms_runtime import horizontal_admission, vertical_trial, vertical_trial_service as entry
from autms_runtime.store import Conflict


class HorizontalEntryTests(unittest.TestCase):
    setUp=vertical.TrialEntryTests.setUp

    def payload(self):
        value=vertical.TrialEntryTests.payload(self)
        value['profileId']='horizontal-'+'2'*32
        return value

    def prepare(self):
        self.profile.update(origin=vertical.sample()['position'])
        horizontal={key:copy.deepcopy(self.profile[key]) for key in
                    ('sceneProcessIdentity','settingsSha256','observedAt','validitySeconds','origin','homeFrame')}
        horizontal.update(id=self.payload()['profileId'],scope=horizontal_admission.SCOPE,
            sourceBaseAdmission=dict(id='admission-'+'1'*32,artifactSha256='b'*64))
        loader=patch.object(horizontal_admission,'load_profile',return_value=horizontal).start()
        factory=patch.object(vertical_trial,'make_horizontal_authorization',create=True,return_value=object()).start()
        begin=patch.object(self.executor.vertical_trial,'begin',return_value=dict(state='queued')).start()
        return horizontal,loader,factory,begin

    def test_exact_refs_bind_plan_and_internal_authorization_without_native_effect(self):
        horizontal,loader,factory,begin=self.prepare()
        value=entry.start_horizontal(self.executor,self.workspace,self.payload())
        ref=dict(id=self.payload()['profileId'],artifactSha256='b'*64)
        loader.assert_called_once_with(self.workspace,ref['id'],ref['artifactSha256'])
        self.load.assert_called_once_with(self.workspace,'admission-'+'1'*32,'b'*64)
        args=factory.call_args[0]
        self.assertEqual(args[:2],(horizontal,ref));self.assertLessEqual(args[2],70.)
        self.assertGreater(args[2],68.)
        grant=begin.call_args[0][0]._data
        expected=dict(profile=horizontal['sourceBaseAdmission'],scene=horizontal['sceneProcessIdentity'],
                      origin=vertical.sample()['position'],horizontalProfile=ref)
        self.assertEqual(grant['binding']['planSha256'],hashlib.sha256(json.dumps(expected,sort_keys=True).encode()).hexdigest())
        self.assertIs(begin.call_args[1]['horizontal_authorization'],factory.return_value)
        self.assertEqual(value['scope'],horizontal_admission.SCOPE)
        self.assertEqual(self.adapter.calls,[]);self.assertFalse(self.executor.trial_preparing)

    def test_extra_control_facts_are_rejected_before_geometry_load(self):
        _,loader,_,begin=self.prepare()
        for key in ('origin','route','horizontal_authorization','executionEligible'):
            with self.subTest(key=key),self.assertRaises(ValueError):
                entry.start_horizontal(self.executor,self.workspace,dict(self.payload(),**{key:True}))
        loader.assert_not_called();begin.assert_not_called()

    def test_busy_owner_or_changed_executor_never_loads_horizontal_geometry(self):
        _,loader,_,begin=self.prepare()
        with patch.object(self.executor,'trial_preparing',True),self.assertRaises(Conflict):
            entry.start_horizontal(self.executor,self.workspace,self.payload())
        with self.assertRaises(Conflict):
            entry.start_horizontal(self.executor,self.workspace,dict(self.payload(),expectedExecutorInstance='old'))
        with self.assertRaises(ValueError):
            entry.start_horizontal(self.executor,self.workspace,dict(self.payload(),ownerInstance=''))
        loader.assert_not_called();begin.assert_not_called()

    def test_mismatched_geometry_base_and_expired_sources_never_begin(self):
        horizontal,_,factory,begin=self.prepare()
        original=copy.deepcopy(horizontal)
        for field in ('sceneProcessIdentity','settingsSha256','origin','observedAt','homeFrame'):
            horizontal.clear();horizontal.update(copy.deepcopy(original))
            horizontal[field]='different'
            with self.subTest(field=field),self.assertRaises(Conflict):
                entry.start_horizontal(self.executor,self.workspace,self.payload())
        horizontal.clear();horizontal.update(copy.deepcopy(original))
        self.profile['observedAt']=(datetime.now(timezone.utc)-timedelta(seconds=61)).isoformat()
        horizontal['observedAt']=self.profile['observedAt']
        with self.assertRaises(Conflict):entry.start_horizontal(self.executor,self.workspace,self.payload())
        factory.assert_not_called();begin.assert_not_called();self.assertFalse(self.executor.trial_preparing)

    def test_executor_http_uses_horizontal_entry_and_never_accepts_client_route(self):
        _,loader,_,begin=self.prepare()
        server=ThreadingHTTPServer(('127.0.0.1',0),vertical.executor_server.handler(self.executor,self.workspace))
        worker=threading.Thread(target=lambda:server.serve_forever(poll_interval=.01),daemon=True);worker.start()
        http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        url='http://127.0.0.1:%s/api/executor/'%server.server_port
        try:
            self.assertEqual(vertical.http_request(http,url,'horizontal-trial/start',dict(self.payload(),route=[]))[0],400)
            loader.assert_not_called();begin.assert_not_called()
            status,result=vertical.http_request(http,url,'horizontal-trial/start',self.payload())
            self.assertEqual(status,202);self.assertEqual(result['scope'],horizontal_admission.SCOPE)
            self.assertEqual(vertical.http_request(http,url,'horizontal-trial')[0],200)
            self.assertEqual(self.adapter.calls,[])
        finally:server.shutdown();server.server_close();worker.join(2)


class HorizontalRuntimeHttpTests(unittest.TestCase):
    setUp=vertical.TrialRuntimeHttpTests.setUp
    tearDown=vertical.TrialRuntimeHttpTests.tearDown
    request=vertical.TrialRuntimeHttpTests.request

    def payload(self):return dict(profileId='horizontal-'+'1'*32,artifactSha256='b'*64,expectedExecutorInstance='executor-one')

    def test_horizontal_runtime_reuses_private_lease_and_common_abort(self):
        old=self.runtime.executor_request.side_effect
        def downstream(route,value=None,**kwargs):
            if route=='horizontal-trial/start':
                self.calls.append((route,copy.deepcopy(value)))
                return dict(self.credential,scope=horizontal_admission.SCOPE)
            return old(route,value,**kwargs)
        self.runtime.executor_request.side_effect=downstream
        status,value=self.request('horizontal-trials',self.payload())
        self.assertEqual(status,202);self.assertNotIn('token',value);self.assertNotIn('ownerInstance',value)
        self.assertTrue(self.beat.wait(1));self.assertEqual(value['scope'],horizontal_admission.SCOPE)
        self.assertEqual(self.calls[0],('horizontal-trial/start',dict(self.payload(),ownerInstance=self.runtime.session)))
        self.assertEqual(self.request('horizontal-trials/'+value['runId']+'/abort',{})[0],200)
        self.assertEqual(self.request('horizontal-trials/current')[0],200)
        self.assertEqual(self.runtime.store.list(),[])

    def test_profile_publication_rejects_client_geometry_and_uses_verified_refs(self):
        reference=dict(id='horizontal-'+'1'*32,artifactSha256='b'*64)
        with patch.object(horizontal_admission,'build_profile',return_value={'review':'server'}) as build, \
             patch.object(horizontal_admission,'publish_profile',return_value=reference) as publish:
            self.assertEqual(self.request('horizontal-admissions',dict(baseProfileId='admission-one',artifactSha256='a'*64,route=[]))[0],400)
            build.assert_not_called()
            self.assertEqual(self.request('horizontal-admissions',dict(baseProfileId='admission-one',artifactSha256='a'*64)),(201,reference))
            build.assert_called_once_with(self.runtime.workspace,'admission-one','a'*64)
            publish.assert_called_once_with(self.runtime.workspace,{'review':'server'})

    def test_new_capability_never_enables_general_flight_or_completion(self):
        health=self.request('health')[1]
        self.assertTrue(health['capabilities']['horizontalAdmission'])
        self.assertTrue(health['capabilities']['boundedHorizontalTrial'])
        self.assertFalse(health['capabilities']['flight']);self.assertFalse(health['capabilities']['visualCompletion'])
        for key in ('telemetry','route','ownerInstance'):
            self.assertEqual(self.request('horizontal-trials',dict(self.payload(),**{key:True}))[0],400)
        self.runtime.executor_request.assert_not_called()

    def test_report_scope_and_checkpoint_do_not_turn_diagnostic_into_success(self):
        run='vertical-'+'3'*32
        folder=self.runtime.store.root/'vertical_trials'/run;folder.mkdir(parents=True)
        state=dict(runId=run,state='passed',horizontalAuthorization={'profile':'reviewed'},
                   checkpoint=dict(state='visited',evidenceState='not_collected'))
        (folder/'state.json').write_text(json.dumps(state),encoding='utf-8')
        (folder/'events.jsonl').write_text('',encoding='utf-8')
        status,result=self.request('horizontal-trials/'+run+'/report')
        self.assertEqual(status,200);self.assertEqual(result['scope'],horizontal_admission.SCOPE)
        self.assertEqual(result['missionSuccess'],'unknown');self.assertFalse(result['acceptedAsCompletionEvidence'])
        self.assertEqual(result['trial']['checkpoint']['evidenceState'],'not_collected')


if __name__=='__main__':unittest.main()
