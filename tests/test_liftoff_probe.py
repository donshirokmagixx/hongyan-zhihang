"""Disposable liftoff evidence/collector checks; no real RPC or flight."""
from contextlib import ExitStack
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import Mock, patch

from autms_runtime import liftoff_probe as probe
from autms_runtime import contact_geometry
from autms_runtime.data_lock import DataBusy, DataLock
from autms_runtime.maintenance import marker_path
from test_environment_scene_probe import SceneClient, region, vector


def encoded(value):
    return json.dumps(value, sort_keys=True, allow_nan=False).encode('utf-8')


class EnvelopeSourceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.workspace=Path(self.temp.name).resolve()
        self.root=probe.envelope_root(self.workspace)
        self.identifier='envelope-'+'a'*32
        self.folder=self.root/self.identifier;self.folder.mkdir(parents=True)
        self.sources={'candidate_profile.json':dict(sourceEnvelopeId=self.identifier,
            bodyRadiusMeters=.75,executionEligible=False),
            'assets.json':dict(sourceFiles=[]), 'envelope.json':dict(state='fixture'),
            'components.json':dict(state='bound_diagnostic')}
        self.dossier=dict(id=self.identifier,scope='vehicle_component_envelope_diagnostic_only',
            recordedAt='2026-10-28T00:00:00+00:00',
            executionEligible=False,controlApplied=False,acceptedAsCompletionEvidence=False,
            artifacts=[])
        for name,value in self.sources.items():
            raw=encoded(value);(self.folder/name).write_bytes(raw)
            self.dossier['artifacts'].append(dict(file=name,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest()))
        self.publish()

    def publish(self):
        raw=encoded(self.dossier);(self.folder/'dossier.json').write_bytes(raw)
        self.reference=dict(id=self.identifier,artifactSha256=hashlib.sha256(raw).hexdigest(),
            recordedAt=self.dossier['recordedAt'],
            scope='vehicle_component_envelope_diagnostic_only',executionEligible=False)
        (self.root/'latest.json').write_bytes(encoded(self.reference))

    def test_verified_source_roundtrip_is_read_only(self):
        files={p.name:p.read_bytes() for p in self.folder.iterdir()}
        reference,dossier,sources=probe.load_envelope(self.workspace)
        self.assertEqual(reference,self.reference);self.assertEqual(dossier,self.dossier)
        self.assertEqual(sources,self.sources)
        self.assertEqual(files,{p.name:p.read_bytes() for p in self.folder.iterdir()})

    def test_dossier_tamper_is_rejected_by_frozen_sha(self):
        (self.folder/'dossier.json').write_bytes(b'{"id":"changed"}')
        with self.assertRaisesRegex(ValueError,'hash mismatch'):probe.load_envelope(self.workspace)

    def test_artifact_tamper_is_rejected_even_when_json_remains_valid(self):
        (self.folder/'candidate_profile.json').write_bytes(encoded(dict(bodyRadiusMeters=.5)))
        with self.assertRaisesRegex(ValueError,'artifact changed'):probe.load_envelope(self.workspace)

    def test_index_scope_permission_or_time_mismatch_is_rejected(self):
        for field,value in (('scope','flight_clearance'),('executionEligible',True),('recordedAt','different-time')):
            with self.subTest(field=field):
                self.publish();reference=dict(self.reference,**{field:value})
                (self.root/'latest.json').write_bytes(encoded(reference))
                with self.assertRaisesRegex(ValueError,'index scope or metadata mismatch'):
                    probe.load_envelope(self.workspace)

    def test_permission_or_scope_claim_cannot_be_promoted(self):
        for field,value in (('scope','flight_clearance'),('executionEligible',True),('controlApplied',True)):
            with self.subTest(field=field):
                saved=self.dossier[field];self.dossier[field]=value;self.publish()
                with self.assertRaisesRegex(ValueError,'permission scope mismatch'):
                    probe.load_envelope(self.workspace)
                self.dossier[field]=saved

    def test_invalid_source_id_cannot_escape_archive_root(self):
        for identifier in ('../outside','envelope-'+'a'*31,'envelope-'+'A'*32):
            with self.subTest(identifier=identifier):
                reference=dict(self.reference,id=identifier)
                (self.root/'latest.json').write_bytes(encoded(reference))
                with self.assertRaisesRegex(ValueError,'identity'):probe.load_envelope(self.workspace)

    def test_manifest_path_traversal_duplicate_or_missing_required_input_rejected(self):
        original=copy.deepcopy(self.dossier)
        for alteration in ('traversal','duplicate','missing'):
            with self.subTest(alteration=alteration):
                self.dossier=copy.deepcopy(original)
                if alteration=='traversal':self.dossier['artifacts'][0]['file']='../outside.json'
                elif alteration=='duplicate':self.dossier['artifacts'].append(copy.deepcopy(self.dossier['artifacts'][0]))
                else:self.dossier['artifacts']=self.dossier['artifacts'][1:]
                self.publish()
                with self.assertRaises(ValueError):probe.load_envelope(self.workspace)

    def test_resolved_source_path_outside_root_is_rejected_before_read(self):
        outside=self.workspace/'outside.json';outside.write_bytes(b'outside private content')
        target=self.folder/'components.json';original_resolve=Path.resolve;original_read=Path.read_bytes
        def resolve(path,*args,**kwargs):
            return outside if path==target else original_resolve(path,*args,**kwargs)
        def read(path,*args,**kwargs):
            if path==outside:self.fail('Out-of-root source content was read')
            return original_read(path,*args,**kwargs)
        with patch.object(Path,'resolve',resolve),patch.object(Path,'read_bytes',read):
            with self.assertRaises(ValueError):probe.load_envelope(self.workspace)


class LiftoffCollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.workspace=Path(self.temp.name).resolve()
        self.client=SceneClient();self.client.names=['SimpleFlight']
        self.process=dict(pid=321,creationTicks='synthetic-scene',executable='fixture.exe')
        self.owner=dict(pid=123,creationTicks='synthetic-owner')
        self.health=dict(runtime=dict(instanceId='runtime',maintenance=True),executor=dict(instanceId='executor'))
        self.region=region();self.region['envelope']['reviewState']='provisional'
        self.region['id']='city_spawn_low_candidate_v1'
        registry=self.workspace/'research/mainline_20261020/assets/regions';registry.mkdir(parents=True)
        (registry/'index.json').write_bytes(encoded(dict(regions=[dict(id=self.region['id'],file='region.json')])))
        (registry/'region.json').write_bytes(encoded(self.region))
        self.registry={path:path.read_bytes() for path in registry.iterdir()}
        self.asset=self.workspace/'fixture_vehicle.uasset';self.asset.write_bytes(b'fixture-vehicle')
        self.reference=dict(id='envelope-'+'a'*32,artifactSha256='b'*64,
            scope='vehicle_component_envelope_diagnostic_only',executionEligible=False)
        self.source=dict(sceneProcessIdentity=self.process,recordedAt='2026-10-28T00:00:00+00:00',
            settingsSha256=hashlib.sha256(self.client.getSettingsString().encode()).hexdigest())
        self.client.calls.clear()
        self.sources={'assets.json':dict(sourceFiles=[dict(relativePath=self.asset.name,
            sha256=hashlib.sha256(self.asset.read_bytes()).hexdigest())]),
            'candidate_profile.json':dict(sourceEnvelopeId=self.reference['id'],executionEligible=False,
                bodyRadiusMeters=.75),'envelope.json':{},'components.json':{}}
        self.policy=ModuleType('autms_runtime.liftoff_policy')
        self.policy.compute_grid_digest=Mock(side_effect=lambda grid:hashlib.sha256(grid['cellValues']).hexdigest())
        self.policy.analyze_liftoff=Mock(return_value=dict(state='shadow_unknown',executionEligible=False,
            acceptedAsCompletionEvidence=False,controlApplied=False))

    def guards(self,healths=None,processes=None,scene_probe=None):
        stack=ExitStack();self.addCleanup(stack.close)
        stack.enter_context(patch.dict(sys.modules,{'autms_runtime.liftoff_policy':self.policy}))
        self.health_mock=stack.enter_context(patch.object(probe,'service_health',side_effect=healths or [self.health,self.health]))
        stack.enter_context(patch.object(probe,'scene_process',side_effect=processes or [self.process,self.process]))
        stack.enter_context(patch.object(probe,'identity',return_value=self.owner))
        stack.enter_context(patch.object(probe,'load_envelope',return_value=(self.reference,self.source,self.sources)))
        stack.enter_context(patch.object(probe,'load_region',return_value=self.region))
        self.contact_mock=stack.enter_context(patch.object(contact_geometry,'analyze_contact',return_value=dict(
            supportCandidate=dict(state='unknown',terrainSurfaceIntervalNed=None))))
        real_probe=probe.collect_scene_probe
        def normal(client,folder,derived,vector_factory,profile):
            self.assertTrue(marker_path(self.workspace).is_file())
            self.assertEqual(profile,'ground_contact_v1')
            return real_probe(client,folder,derived,vector_factory,profile=profile)
        self.scene_mock=stack.enter_context(patch.object(probe,'collect_scene_probe',side_effect=scene_probe or normal))
        return stack

    def collect(self):return probe.collect(self.workspace,self.client,vector)
    def latest(self):return probe.evidence_root(self.workspace)/'latest.json'
    def failures(self):return list(probe.evidence_root(self.workspace).glob('liftoff-*/failure.json'))

    def test_existing_marker_or_duplicate_probe_lock_blocks_without_rpc(self):
        self.guards()
        with DataLock(probe.environment_root(self.workspace)/'probe.lock'):
            with self.assertRaises(DataBusy):self.collect()
        self.assertFalse(marker_path(self.workspace).exists())
        marker=marker_path(self.workspace);marker.parent.mkdir(parents=True,exist_ok=True)
        marker.write_text('{"jobId":"foreign"}',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'already owned'):self.collect()
        self.assertEqual(json.loads(marker.read_text())['jobId'],'foreign')
        self.scene_mock.assert_not_called();self.assertEqual(self.client.calls,[])

    def test_missing_barrier_and_unresolved_control_stop_before_rpc(self):
        health=copy.deepcopy(self.health);health['runtime']['maintenance']=False
        self.guards(healths=[health])
        with self.assertRaisesRegex(ValueError,'not visible'):self.collect()
        self.assertFalse(marker_path(self.workspace).exists());self.scene_mock.assert_not_called()

    def test_unresolved_control_record_is_preserved(self):
        self.guards();marker=marker_path(self.workspace);marker.parent.mkdir(parents=True)
        unresolved=marker.parent/'execution_unresolved.json';unresolved.write_bytes(b'fixture')
        with self.assertRaisesRegex(ValueError,'Unresolved control'):self.collect()
        self.assertEqual(unresolved.read_bytes(),b'fixture');self.assertFalse(marker.exists())
        self.scene_mock.assert_not_called()

    def test_source_from_old_scene_or_mismatched_asset_refuses_before_rpc(self):
        self.source['sceneProcessIdentity']=dict(self.process,creationTicks='old-generation')
        self.guards()
        with self.assertRaisesRegex(ValueError,'another scene process'):self.collect()
        self.assertFalse(marker_path(self.workspace).exists());self.scene_mock.assert_not_called()

    def test_changed_asset_bytes_block_before_rpc(self):
        self.asset.write_bytes(b'tampered');self.guards()
        with self.assertRaisesRegex(ValueError,'asset inputs changed'):self.collect()
        self.assertFalse(marker_path(self.workspace).exists());self.scene_mock.assert_not_called()

    def test_assets_changed_during_evaluation_are_not_adopted(self):
        self.guards()
        def change_assets(*args):
            self.asset.write_bytes(b'changed-during-evaluation')
            return dict(state='fixture',executionEligible=False)
        self.policy.analyze_liftoff.side_effect=change_assets
        with self.assertRaisesRegex(ValueError,'asset inputs changed'):self.collect()
        self.assertTrue(marker_path(self.workspace).exists());self.assertFalse(self.latest().exists())
        self.assertEqual(len(self.failures()),1)

    def test_source_asset_escape_rejected_before_file_digest_or_rpc(self):
        self.sources['assets.json']['sourceFiles'][0]['relativePath']='../outside.uasset'
        self.guards()
        with patch.object(probe,'file_digest') as digest,self.assertRaises(ValueError):self.collect()
        digest.assert_not_called();self.scene_mock.assert_not_called()
        self.assertFalse(marker_path(self.workspace).exists())

    def test_invalid_candidate_cannot_enable_execution_or_change_identity(self):
        self.sources['candidate_profile.json']['executionEligible']=True;self.guards()
        with self.assertRaisesRegex(ValueError,'bounded source envelope candidate'):self.collect()
        self.scene_mock.assert_not_called();self.assertFalse(marker_path(self.workspace).exists())

    def test_changed_settings_keep_barrier_and_publish_no_record(self):
        self.source['settingsSha256']='c'*64;self.guards()
        with self.assertRaisesRegex(ValueError,'settings changed'):self.collect()
        self.assertTrue(marker_path(self.workspace).exists());self.assertFalse(self.latest().exists())
        self.assertEqual(len(self.failures()),1);self.policy.analyze_liftoff.assert_not_called()

    def test_scene_or_service_generation_changed_after_reads_keeps_barrier(self):
        changed=copy.deepcopy(self.health);changed['executor']['instanceId']='replacement'
        self.guards(healths=[self.health,changed])
        with self.assertRaisesRegex(ValueError,'generation changed'):self.collect()
        self.assertTrue(marker_path(self.workspace).exists());self.assertFalse(self.latest().exists())

    def test_unregistered_voxel_frame_is_not_sent_to_policy(self):
        self.guards();self.client.exact_actor=False
        with self.assertRaisesRegex(ValueError,'frame could not be registered'):self.collect()
        self.policy.analyze_liftoff.assert_not_called()
        self.assertTrue(marker_path(self.workspace).exists());self.assertFalse(self.latest().exists())

    def test_body_drift_before_policy_evaluation_keeps_barrier(self):
        self.guards()
        real_body=probe._body
        def drift(client):
            sample=real_body(client);sample['pose']['x']+=.02
            return sample
        with patch.object(probe,'_body',side_effect=drift),self.assertRaisesRegex(ValueError,'Body moved'):
            self.collect()
        self.policy.analyze_liftoff.assert_not_called()
        self.assertTrue(marker_path(self.workspace).exists());self.assertFalse(self.latest().exists())

    def test_scene_generation_changed_after_reads_keeps_barrier(self):
        self.guards(processes=[self.process,dict(self.process,creationTicks='replacement')])
        with self.assertRaisesRegex(ValueError,'generation changed'):self.collect()
        self.assertTrue(marker_path(self.workspace).exists());self.assertFalse(self.latest().exists())

    def test_policy_failure_is_not_replayed_or_adopted_and_keeps_barrier(self):
        self.policy.analyze_liftoff.side_effect=ValueError('policy inference failed');self.guards()
        with self.assertRaisesRegex(ValueError,'policy inference failed'):self.collect()
        self.assertTrue(marker_path(self.workspace).exists());self.assertFalse(self.latest().exists())
        self.assertEqual(self.policy.analyze_liftoff.call_count,1)
        self.assertEqual(self.client.calls.count('simCreateVoxelGrid'),1)

    def test_same_job_replaced_owner_before_rpc_is_preserved(self):
        self.guards()
        def replace_owner(workspace):
            marker=marker_path(workspace);data=json.loads(marker.read_text())
            data['ownerIdentity']=dict(pid=999,creationTicks='foreign-owner')
            marker.write_text(json.dumps(data),encoding='utf-8')
            return self.health
        self.health_mock.side_effect=replace_owner
        with self.assertRaisesRegex(ValueError,'ownership changed'):self.collect()
        self.assertEqual(json.loads(marker_path(self.workspace).read_text())['ownerIdentity']['pid'],999)
        self.scene_mock.assert_not_called();self.assertFalse(self.latest().exists())

    def test_replaced_owner_after_policy_is_preserved_without_publication(self):
        self.guards()
        def replace_owner(*args):
            marker_path(self.workspace).write_text('{"jobId":"foreign-owner"}',encoding='utf-8')
            return dict(state='fixture',executionEligible=False)
        self.policy.analyze_liftoff.side_effect=replace_owner
        with self.assertRaisesRegex(ValueError,'ownership changed'):self.collect()
        self.assertEqual(json.loads(marker_path(self.workspace).read_text())['jobId'],'foreign-owner')
        self.assertFalse(self.latest().exists())

    def test_success_preserves_full_occupancy_registry_and_immutable_scope(self):
        self.client.occupied=True;self.guards();original=copy.deepcopy(self.region)
        result=self.collect();folder=probe.evidence_root(self.workspace)/result['id']
        raw=(folder/'dossier.json').read_bytes();dossier=json.loads(raw)
        self.assertEqual(hashlib.sha256(raw).hexdigest(),result['artifactSha256'])
        self.assertEqual(result['scope'],probe.SCOPE)
        self.assertFalse(result['executionEligible']);self.assertFalse(marker_path(self.workspace).exists())
        self.assertEqual(self.region,original)
        self.assertEqual(self.registry,{path:path.read_bytes() for path in self.registry})
        for field in ('executionEligible','acceptedAsCompletionEvidence','controlApplied','fullDeploymentRehashed'):
            self.assertFalse(dossier[field])
        self.assertEqual(dossier['usage'],dict(voxelBuildRequests=1,sourceGridCells=110592,
            occupiedCellsRetained=110592,imageRequests=0,modelRequests=0,flightRequests=0))
        self.assertEqual(self.policy.analyze_liftoff.call_count,1)
        policy_grid=self.policy.analyze_liftoff.call_args.args[0]
        self.assertEqual(len(policy_grid['cellValues']),110592)
        self.assertTrue(all(policy_grid['cellValues']))
        self.assertEqual(self.client.calls.count('simCreateVoxelGrid'),1)
        self.assertFalse(any(call.startswith(('simSet','enableApiControl','armDisarm','takeoff','landAsync','move')) for call in self.client.calls))
        for artifact in dossier['artifacts']:
            path=folder/artifact['file']
            self.assertEqual(path.stat().st_size,artifact['bytes'])
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),artifact['sha256'])
        with self.assertRaises(FileExistsError):probe._json(folder/'dossier.json',dict(replace=True))
        self.assertEqual((folder/'dossier.json').read_bytes(),raw)


if __name__=='__main__':unittest.main()
