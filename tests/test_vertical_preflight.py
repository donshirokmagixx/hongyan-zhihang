"""Immutable synthetic archives and trusted cache snapshots; no RPC/services."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autms_runtime import vertical_preflight as preflight
from autms_runtime.liftoff_policy import analyze_liftoff
from autms_runtime.liftoff_probe import evidence_root,SCOPE
from autms_runtime.vehicle_envelope_probe import evidence_root as envelope_root
from autms_runtime.regions import region_digest
from test_contact_geometry import fixture
from test_liftoff_policy import reviewed_facts,SCENE,NOW,ENVELOPE


def encoded(grid):
    nx,ny,nz=(grid['dimensions'][axis] for axis in ('x','y','z'))
    raw=bytearray()
    for value in grid['cellValues']:raw.extend((value,1))
    return ('#binvox 1\ndim %d %d %d\ntranslate 0 0 0\nscale 1\ndata\n'%(nx,nz,ny)).encode()+bytes(raw)


class VerticalPreflightTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.workspace=Path(self.temp.name).resolve()
        self.eid='liftoff-'+'1'*32;self.sid='envelope-'+'2'*32
        self.folder=evidence_root(self.workspace)/self.eid;self.folder.mkdir(parents=True)
        self.source_folder=envelope_root(self.workspace)/self.sid;self.source_folder.mkdir(parents=True)
        self.grid=fixture(lambda x,y,z:z>=.25,dict(min=[-4.,-4.,-5.],max=[4.,4.,5.]))
        self.geometry=copy.deepcopy(ENVELOPE)
        self.settings=dict(SimMode='Multirotor')
        self.settings_raw=json.dumps(self.settings).encode()
        self.settings_sha=hashlib.sha256(self.settings_raw).hexdigest()
        self.asset=self.workspace/'assets/fixture.bin';self.asset.parent.mkdir();self.asset.write_bytes(b'asset')
        self.region=dict(schemaVersion='1.0',id='city_spawn_low_candidate_v1',label='synthetic',
            sceneVersion='synthetic',mapVersion='synthetic',frame='airsim_ned',units='meters',
            unlistedSpace='unknown',bounds=dict(min=[-4,-4,-4],max=[4,4,4]),
            freeVolumes=[],obstacleVolumes=[],noEntryVolumes=[],unknownVolumes=[],
            envelope=dict(ENVELOPE,bodyRadiusMeters=.5),review=dict(state='pending',evidenceRefs=[]))
        region_root=self.workspace/'research/mainline_20261020/assets/regions';region_root.mkdir(parents=True)
        (region_root/'index.json').write_text(json.dumps(dict(schemaVersion='1.0',regions=[dict(id=self.region['id'],file='region.json')])),encoding='utf-8')
        (region_root/'region.json').write_text(json.dumps(self.region),encoding='utf-8')
        source_payloads={name:{} for name in preflight._ENVELOPE_FILES}
        source_payloads['settings.json']=self.settings
        source_payloads['assets.json']=dict(sourceFiles=[dict(relativePath='assets/fixture.bin',sha256=hashlib.sha256(b'asset').hexdigest())])
        source_payloads['candidate_profile.json']=dict(sourceEnvelopeId=self.sid,bodyRadiusMeters=.75,
            reviewState='pending',executionEligible=False,acceptedAsCompletionEvidence=False)
        self.source=dict(schemaVersion='1.0',id=self.sid,recordedAt='2026-10-28T00:00:00+00:00',
            scope='vehicle_component_envelope_diagnostic_only',sceneProcessIdentity=copy.deepcopy(SCENE),
            settingsSha256=self.settings_sha,executionEligible=False,acceptedAsCompletionEvidence=False,controlApplied=False)
        self.source['artifacts']=self.write_payloads(self.source_folder,source_payloads)
        source_ref=self.write_dossier(self.source_folder,self.source)
        self.source_ref=dict(id=self.sid,recordedAt=self.source['recordedAt'],artifactSha256=source_ref,
            scope=self.source['scope'],executionEligible=False)
        facts=reviewed_facts(self.grid)
        facts['configurationSha256']=self.settings_sha
        facts['contactSupport']['configurationSha256']=self.settings_sha
        facts['checks'].update(homeRegistered=False,envelopeReviewed=False,localizationBoundsReviewed=False,
            corridorReviewed=False,dynamicsStopPolicyReviewed=False,singleControlOwnerVerified=False,currentVehicleBinding=False)
        facts['contactSupport']=None
        self.policy_request=dict(riseMeters=3.,facts=facts)
        self.body=dict(pose=dict(x=0.,y=0.,z=0.),orientation=dict(w=1.,x=0.,y=0.,z=0.),sensorTimestampNs=NOW)
        analysis=analyze_liftoff(self.grid,self.body['pose'],self.geometry,self.policy_request)
        self.probe=dict(request=self.grid['request'],registration=self.grid['request']['frameRegistration'],
            bodyBefore=copy.deepcopy(self.body),bodyAfter=copy.deepcopy(self.body),settingsSha256=self.settings_sha)
        payloads={'analysis.json':analysis,'contact_comparison.json':{},
            'candidate_envelope.json':dict(sourceEnvelope=self.source_ref,envelope=self.geometry,
                registeredRegionDigest=region_digest(self.region),registeredRegionModified=False),
            'policy_request.json':self.policy_request,'scene/settings.json':self.settings_raw,
            'scene/registration.json':self.probe['registration'],'scene/voxel_request.json':self.grid['request'],
            'scene/collision.binvox':encoded(self.grid),
            'scene/body_samples.json':dict(before=self.body,after=self.body)}
        self.dossier=dict(schemaVersion='1.0',id=self.eid,scope=SCOPE,sourceEnvelope=self.source_ref,
            sourceEnvelopeRecordedAt=self.source['recordedAt'],sceneProcessIdentity=copy.deepcopy(SCENE),
            serviceInstances=dict(executor='executor-1',runtime='runtime-1'),probe=self.probe,
            gridSha256=hashlib.sha256(payloads['scene/collision.binvox']).hexdigest(),
            regionDigest=region_digest(self.region),envelope=self.geometry,analysis=analysis,
            executionEligible=False,acceptedAsCompletionEvidence=False,controlApplied=False)
        self.dossier['artifacts']=self.write_payloads(self.folder,payloads)
        self.sha=self.write_dossier(self.folder,self.dossier)
        self.request=dict(evidenceId=self.eid,artifactSha256=self.sha,riseMeters=3.,
            expectedExecutorInstance='executor-1',commandId='vertical-probe-1')
        self.context=dict(executorInstance='executor-1',sceneProcessIdentity=copy.deepcopy(SCENE),settingsSha256=self.settings_sha,
            connected=True,quarantined=False,phase='idle',diagnosticId=None,activeCameraJobId=None,maintenance=False,
            telemetryReceivedMonotonic=100.,telemetryTimestampAdvancedMonotonic=100.,evaluatedMonotonic=100.2,
            telemetry=dict(position=dict(x=0.,y=0.,z=0.),orientation=dict(w=1.,x=0.,y=0.,z=0.),
                sensorTimestampNs=str(int(NOW)+200000000),landed=True,apiControl=False,speed=0.))

    @staticmethod
    def write_payloads(folder,payloads):
        records=[]
        for name,value in payloads.items():
            path=folder/name;path.parent.mkdir(parents=True,exist_ok=True)
            raw=value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False,allow_nan=False).encode()
            path.write_bytes(raw)
            records.append(dict(file=name,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest()))
        return records

    @staticmethod
    def write_dossier(folder,dossier):
        raw=json.dumps(dossier,ensure_ascii=False,allow_nan=False).encode()
        (folder/'dossier.json').write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    def resign(self):
        for item in self.dossier['artifacts']:
            raw=(self.folder/item['file']).read_bytes();item.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
        self.sha=self.write_dossier(self.folder,self.dossier);self.request['artifactSha256']=self.sha

    def evaluate(self,context=None,request=None):
        return preflight.evaluate_vertical_preflight(self.workspace,request or self.request,context or self.context)

    def test_complete_chain_is_reconstructed_and_source_blockers_are_preserved(self):
        evidence=preflight.load_liftoff_evidence(self.workspace,self.eid,self.sha)
        self.assertEqual(evidence['analysis'],self.dossier['analysis'])
        report=self.evaluate()
        self.assertTrue(all(value for key,value in report['liveChecks'].items() if key!='sourceEnvelopeReviewed'))
        self.assertEqual(report['sourceMissingPrerequisites'],self.dossier['analysis']['missingPrerequisites'])
        self.assertTrue(set(report['sourceMissingPrerequisites']).issubset(report['blockReasons']))
        self.assertEqual(report['state'],'blocked')
        self.assertFalse(report['actionGranted']);self.assertFalse(report['executionEligible'])
        self.assertFalse(report['controlApplied']);self.assertFalse(report['controlLeaseCreated'])
        self.assertEqual(report['commandsSent'],0)

    def test_exact_reference_ignores_a_different_or_malformed_latest_pointer(self):
        (evidence_root(self.workspace)/'latest.json').write_text('{malformed',encoding='utf-8')
        (envelope_root(self.workspace)/'latest.json').write_text('{different',encoding='utf-8')
        self.assertEqual(self.evaluate()['evidenceId'],self.eid)

    def test_legacy_windows_crlf_preserves_file_digest_and_sdk_hash(self):
        # SDK strings can already contain CRLF; historical write_text expands
        # them to CRCRLF. Reversing exactly once must recover the SDK hash.
        raw=b'{\r\n  "SimMode": "Multirotor"\r\n}'
        sdk_hash=hashlib.sha256(raw).hexdigest()
        self.source['settingsSha256']=sdk_hash
        self.source_ref['artifactSha256']=self.write_dossier(self.source_folder,self.source)
        self.dossier['sourceEnvelope']=copy.deepcopy(self.source_ref)
        self.dossier['probe']['settingsSha256']=sdk_hash
        self.policy_request['facts']['configurationSha256']=sdk_hash
        analysis=analyze_liftoff(self.grid,self.body['pose'],self.geometry,self.policy_request)
        self.dossier['analysis']=analysis
        bound=json.loads((self.folder/'candidate_envelope.json').read_text(encoding='utf-8'))
        bound['sourceEnvelope']=copy.deepcopy(self.source_ref)
        (self.folder/'candidate_envelope.json').write_text(json.dumps(bound),encoding='utf-8')
        (self.folder/'policy_request.json').write_text(json.dumps(self.policy_request),encoding='utf-8')
        (self.folder/'analysis.json').write_text(json.dumps(analysis),encoding='utf-8')
        (self.folder/'scene/settings.json').write_bytes(raw.replace(b'\n',b'\r\n'))
        self.resign()
        self.assertEqual(preflight.load_liftoff_evidence(self.workspace,self.eid,self.sha)['dossier']['probe']['settingsSha256'],sdk_hash)
        # Same JSON values with different formatting cannot impersonate SDK bytes.
        (self.folder/'scene/settings.json').write_bytes(json.dumps(self.settings).encode())
        self.resign()
        with self.assertRaisesRegex(ValueError,'Effective settings differ'):
            preflight.load_liftoff_evidence(self.workspace,self.eid,self.sha)

    def test_mutated_dossier_or_source_is_rejected(self):
        for path in (self.folder/'dossier.json',self.source_folder/'dossier.json',self.folder/'scene/collision.binvox',
                     self.source_folder/'assets.json'):
            with self.subTest(path=path):
                raw=path.read_bytes();path.write_bytes(raw+b' ')
                with self.assertRaises(ValueError):self.evaluate()
                path.write_bytes(raw)

    def test_regenerated_hashes_cannot_forge_a_ready_analysis(self):
        analysis=copy.deepcopy(self.dossier['analysis'])
        analysis['conditionalReadiness']=True;analysis['missingPrerequisites']=[]
        self.dossier['analysis']=analysis
        (self.folder/'analysis.json').write_text(json.dumps(analysis),encoding='utf-8');self.resign()
        with self.assertRaisesRegex(ValueError,'independent reconstruction'):self.evaluate()

    def test_changed_region_or_envelope_input_is_rejected(self):
        self.asset.write_bytes(b'different')
        with self.assertRaisesRegex(ValueError,'asset changed'):self.evaluate()
        self.asset.write_bytes(b'asset')
        path=self.workspace/'research/mainline_20261020/assets/regions/region.json'
        modified=copy.deepcopy(self.region);modified['label']='changed'
        path.write_text(json.dumps(modified),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'Registered region changed'):self.evaluate()

    def test_shadow_scope_cannot_be_changed_even_with_new_dossier_hash(self):
        self.dossier['executionEligible']=True;self.resign()
        with self.assertRaisesRegex(ValueError,'shadow permission scope'):self.evaluate()

    def test_unsafe_artifact_reference_is_rejected_without_reading_outside(self):
        outside=self.workspace/'outside.json';outside.write_text('{}',encoding='utf-8')
        self.dossier['artifacts'][0]['file']='../outside.json';self.resign_if_possible()
        opened=Path.read_bytes
        def read(path,*args,**kwargs):
            self.assertNotEqual(path,outside)
            return opened(path,*args,**kwargs)
        with patch.object(Path,'read_bytes',read),self.assertRaisesRegex(ValueError,'Unsafe'):
            self.evaluate()

    def resign_if_possible(self):
        self.sha=self.write_dossier(self.folder,self.dossier);self.request['artifactSha256']=self.sha

    def test_duplicate_and_missing_artifacts_are_rejected(self):
        original=copy.deepcopy(self.dossier['artifacts'])
        for records in (original+[original[0]],original[1:]):
            self.dossier['artifacts']=records;self.resign_if_possible()
            with self.assertRaises(ValueError):self.evaluate()

    def test_request_schema_rejects_client_live_facts_and_bad_numbers_before_load(self):
        invalid=[]
        bad=copy.deepcopy(self.request);bad['executor_context']=self.context;invalid.append(bad)
        for value in (True,0.,-1.,3.01,float('nan'),float('inf'),10**1000):
            invalid.append(dict(self.request,riseMeters=value))
        invalid.extend([dict(self.request,evidenceId='../outside'),dict(self.request,artifactSha256='invalid'),
            dict(self.request,commandId='bad command'),dict(self.request,expectedExecutorInstance='')])
        with patch.object(preflight,'load_liftoff_evidence',side_effect=AssertionError('must reject before IO')):
            for request in invalid:
                with self.subTest(request=request),self.assertRaises(ValueError):self.evaluate(request=request)

    def test_stale_future_or_frozen_live_state_is_blocked(self):
        changes=[('telemetryReceivedMonotonic',90.,'telemetry_cache_stale_future_or_missing'),
            ('telemetryReceivedMonotonic',101.,'telemetry_cache_stale_future_or_missing'),
            ('telemetryTimestampAdvancedMonotonic',90.,'telemetry_timestamp_not_advancing_or_unknown'),
            ('telemetryTimestampAdvancedMonotonic',101.,'telemetry_timestamp_not_advancing_or_unknown')]
        for key,value,reason in changes:
            with self.subTest(key=key,value=value):
                context=copy.deepcopy(self.context);context[key]=value
                self.assertIn(reason,self.evaluate(context=context)['blockReasons'])
        for stamp in ('1',str(int(NOW)-1),str(int(NOW)+6000000000),None):
            context=copy.deepcopy(self.context);context['telemetry']['sensorTimestampNs']=stamp
            self.assertIn('voxel_observation_stale_future_or_missing',self.evaluate(context=context)['blockReasons'])

    def test_new_executor_cannot_rebind_old_evidence_even_with_new_expected_instance(self):
        context=dict(self.context,executorInstance='executor-2')
        request=dict(self.request,expectedExecutorInstance='executor-2')
        report=self.evaluate(context=context,request=request)
        self.assertIn('evidence_executor_instance_changed_or_missing',report['blockReasons'])
        self.assertTrue(report['liveChecks']['executorInstanceMatches'])
        self.assertFalse(report['conditionalReadiness'])

    def test_scene_generation_settings_target_and_owner_checks_are_independent(self):
        changes=[('sceneProcessIdentity',dict(SCENE,creationTicks='999'),'scene_process_generation_changed_or_unverified'),
            ('settingsSha256','f'*64,'effective_settings_changed_or_unverified'),
            ('phase','ascending','executor_not_idle'),('diagnosticId','another','control_owner_present_or_unknown'),
            ('activeCameraJobId','camera','control_owner_present_or_unknown'),('maintenance',True,'maintenance_active_or_unknown'),
            ('quarantined',True,'executor_quarantined_or_unknown'),('connected',False,'executor_disconnected')]
        for key,value,reason in changes:
            with self.subTest(key=key):
                context=dict(self.context,**{key:value})
                self.assertIn(reason,self.evaluate(context=context)['blockReasons'])
        self.assertIn('vertical_request_differs_from_frozen_analysis',self.evaluate(request=dict(self.request,riseMeters=2.))['blockReasons'])

    def test_ground_position_orientation_and_released_control_are_not_assumed(self):
        changes=[('landed',False,'vehicle_not_grounded_or_unknown'),('apiControl',True,'api_control_not_released_or_unknown'),
            ('speed',.06,'vehicle_not_stationary_or_unknown'),('speed',float('nan'),'vehicle_not_stationary_or_unknown'),
            ('position',dict(x=.02,y=0.,z=0.),'body_pose_changed_or_unverified'),
            ('orientation',dict(w=0.,x=0.,y=0.,z=1.),'body_pose_changed_or_unverified')]
        for key,value,reason in changes:
            with self.subTest(key=key):
                context=copy.deepcopy(self.context);context['telemetry'][key]=value
                self.assertIn(reason,self.evaluate(context=context)['blockReasons'])

    def test_trusted_loaded_api_avoids_second_file_read_and_always_remains_shadow(self):
        evidence=preflight.load_liftoff_evidence(self.workspace,self.eid,self.sha)
        with patch.object(preflight,'load_liftoff_evidence',side_effect=AssertionError('no duplicate IO')):
            report=preflight.evaluate_loaded_vertical_preflight(self.request,self.context,evidence)
        self.assertEqual(report['executionMode'],'shadow')
        self.assertFalse(report['actionGranted'])
        self.assertEqual(report['sourceMissingPrerequisites'],evidence['analysis']['missingPrerequisites'])

    def test_validated_request_copy_is_normalized_and_does_not_mutate_input(self):
        request=dict(self.request,riseMeters=3)
        normalized=preflight.validate_preflight_request(request)
        self.assertIs(type(normalized['riseMeters']),float)
        self.assertIs(type(request['riseMeters']),int)
        self.assertIsNot(normalized,request)

    def test_fully_reviewed_synthetic_chain_is_shadow_ready_without_granting_motion(self):
        self.geometry['reviewState']='reviewed'
        facts=reviewed_facts(self.grid)
        facts['configurationSha256']=self.settings_sha
        facts['contactSupport']['configurationSha256']=self.settings_sha
        policy=dict(riseMeters=3.,facts=facts)
        analysis=analyze_liftoff(self.grid,self.body['pose'],self.geometry,policy)
        self.assertTrue(analysis['conditionalReadiness'])
        candidate=json.loads((self.source_folder/'candidate_profile.json').read_text(encoding='utf-8'))
        candidate['reviewState']='reviewed'
        (self.source_folder/'candidate_profile.json').write_text(json.dumps(candidate),encoding='utf-8')
        for item in self.source['artifacts']:
            raw=(self.source_folder/item['file']).read_bytes()
            item.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
        self.source_ref['artifactSha256']=self.write_dossier(self.source_folder,self.source)
        self.dossier['analysis']=analysis
        for name,value in {'analysis.json':analysis,'policy_request.json':policy,
            'candidate_envelope.json':dict(sourceEnvelope=self.source_ref,envelope=self.geometry,
                registeredRegionDigest=region_digest(self.region),registeredRegionModified=False)}.items():
            (self.folder/name).write_text(json.dumps(value),encoding='utf-8')
        self.resign()
        report=self.evaluate()
        self.assertEqual(report['state'],'review_ready_shadow')
        self.assertEqual(report['blockReasons'],[])
        self.assertTrue(report['conditionalReadiness'])
        self.assertFalse(report['actionGranted']);self.assertFalse(report['executionEligible'])
        self.assertFalse(report['controlLeaseCreated']);self.assertEqual(report['commandsSent'],0)


if __name__=='__main__':unittest.main()
