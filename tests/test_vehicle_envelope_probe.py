"""Disposable component-query/probe checks; no live services or AirSim calls."""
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

from autms_runtime import vehicle_envelope_probe as probe
from autms_runtime import vehicle_asset_geometry, vehicle_envelope
from autms_runtime.data_lock import DataBusy, DataLock
from autms_runtime.maintenance import marker_path
from test_environment_scene_probe import SceneClient


ACTOR='/Game/Main_CityEnvironment.Main_CityEnvironment:PersistentLevel.SimpleFlight'
DISCOVERY='getall Actor RootComponent NAME=SimpleFlight'
ROOT_LINE='[2026.10.28-01.42.27:459][255]0) BP_FlyingPawn_C '+ACTOR+'.RootComponent = BodyMesh\r\n'


class Clock:
    def __init__(self):
        self.now=0.
        self.events=[]

    def monotonic(self):return self.now

    def sleep(self,seconds):
        self.now+=seconds
        due=[item for item in self.events if item[0]<=self.now]
        self.events=[item for item in self.events if item[0]>self.now]
        for _,callback in due:callback()


class QueryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.log=Path(self.temp.name)/'scene.log'
        self.log.write_bytes(b'old content\n')
        self.clock=Clock();self.client=Mock()
        self.client.simRunConsoleCommand.return_value=True
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(probe.time,'monotonic',self.clock.monotonic))
        self.stack.enter_context(patch.object(probe.time,'sleep',self.clock.sleep))

    def append(self,text):
        with self.log.open('a',encoding='utf-8',newline='') as stream:stream.write(text)

    def test_delayed_fresh_matching_property_waits_for_log_flush(self):
        self.clock.events.append((.2,lambda:self.append(ROOT_LINE)))
        result=probe.read_query(self.client,self.log,DISCOVERY,timeout=1.)
        self.assertEqual(result['log'],ROOT_LINE)
        self.assertGreaterEqual(self.clock.now,.45)
        self.assertEqual(result['logOffset'],len(b'old content\n'))
        self.assertEqual(result['logEnd']-result['logOffset'],len(ROOT_LINE.encode()))
        self.client.simRunConsoleCommand.assert_called_once_with(DISCOVERY)

    def test_rpc_true_without_matching_field_is_not_success(self):
        self.clock.events.append((.1,lambda:self.append('Property does not exist\n')))
        with self.assertRaisesRegex(ValueError,'No complete fresh property'):
            probe.read_query(self.client,self.log,DISCOVERY,timeout=.7)

    def test_historical_matching_property_is_not_reused(self):
        self.append(ROOT_LINE)
        with self.assertRaisesRegex(ValueError,'No complete fresh property'):
            probe.read_query(self.client,self.log,DISCOVERY,timeout=.7)

    def test_rotated_log_is_rejected_even_when_new_file_contains_match(self):
        def rotate():
            self.log.rename(self.log.with_suffix('.old'))
            self.log.write_text(ROOT_LINE,encoding='utf-8')
        self.clock.events.append((.1,rotate))
        with self.assertRaisesRegex(ValueError,'rotated'):
            probe.read_query(self.client,self.log,DISCOVERY,timeout=.7)

    def test_truncated_log_is_rejected(self):
        self.clock.events.append((.1,lambda:self.log.write_bytes(b'')))
        with self.assertRaisesRegex(ValueError,'Truncated'):
            probe.read_query(self.client,self.log,DISCOVERY,timeout=.7)

    def test_oversized_log_is_rejected(self):
        self.clock.events.append((.1,lambda:self.append('x'*(probe._MAX_LOG+1))))
        with self.assertRaisesRegex(ValueError,'oversized'):
            probe.read_query(self.client,self.log,DISCOVERY,timeout=.7)

    def test_console_transport_false_is_rejected(self):
        self.client.simRunConsoleCommand.return_value=False
        with self.assertRaisesRegex(ValueError,'transport'):
            probe.read_query(self.client,self.log,DISCOVERY,timeout=.7)

    def test_mutation_or_command_injection_rejected_before_rpc(self):
        for command in ('set Actor bActorEnableCollision False',
                        DISCOVERY+'; quit',DISCOVERY+'\nquit',
                        'getall Actor RootComponent OUTER=/Game/X;quit'):
            with self.subTest(command=command),self.assertRaises(ValueError):
                probe.read_query(self.client,self.log,command,timeout=.7)
        self.client.simRunConsoleCommand.assert_not_called()

    def test_non_allowlisted_class_or_property_is_rejected_before_rpc(self):
        for command in ('getall Actor Health NAME=SimpleFlight',
                        'getall Actor Hidden OUTER='+ACTOR,
                        'getall StaticMeshComponent ArbitraryField OUTER='+ACTOR,
                        'getall World RootComponent OUTER='+ACTOR):
            with self.subTest(command=command),self.assertRaises(ValueError):
                probe.read_query(self.client,self.log,command,timeout=.7)
        self.client.simRunConsoleCommand.assert_not_called()


class ChildInventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.log=Path(self.temp.name)/'scene.log';self.log.write_bytes(b'previous log\n')
        self.clock=Clock();self.stack=ExitStack();self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(probe.time,'monotonic',self.clock.monotonic))
        self.stack.enter_context(patch.object(probe.time,'sleep',self.clock.sleep))
        names=['BackCenterCamera','BottomCenterCamera','FrontCenterCamera','FrontLeftCamera','FrontRightCamera']
        self.references={name:dict(objectPath='/Game/Main_CityEnvironment.Main_CityEnvironment:PersistentLevel.BP_PIPCamera_C_'+str(index))
                         for index,name in enumerate(names)}
        self.client=Mock()

    def append_summary(self,count,command=None):
        with self.log.open('a',encoding='utf-8',newline='') as stream:
            if command is not None:
                stream.write('[2026.10.28-01.42.27:459][255]Obj List: '+command[len('obj list '):]+'\r\n')
            stream.write('[2026.10.28-01.42.27:459][255]'+str(count)+' Objects (Total: 0.000M / Max: 0.000M)\r\n')

    def test_five_camera_zero_counts_are_fresh_and_use_only_exact_paths(self):
        def reply(command):self.append_summary(0,command);return True
        self.client.simRunConsoleCommand.side_effect=reply
        result=probe.read_child_inventory(self.client,self.log,self.references)
        self.assertEqual(result['state'],'no_extra_primitives_or_child_components')
        self.assertEqual(len(result['entries']),10)
        self.assertFalse(result['executionEligible'])
        self.assertFalse(result['arbitraryAttachedActorsVerified'])
        commands=[call.args[0] for call in self.client.simRunConsoleCommand.call_args_list]
        self.assertEqual(len(set(commands)),10)
        for name,reference in self.references.items():
            for cls in ('PrimitiveComponent','ChildActorComponent'):
                self.assertIn('obj list class='+cls+' INSIDE='+reference['objectPath'],commands)
        self.assertTrue(all(item['count']==0 for item in result['entries']))
        self.assertEqual(result['consoleRequests'],10)

    def test_one_nonzero_count_keeps_inventory_unresolved(self):
        replies=iter([1]+[0]*9)
        def reply(command):self.append_summary(next(replies),command);return True
        self.client.simRunConsoleCommand.side_effect=reply
        result=probe.read_child_inventory(self.client,self.log,self.references)
        self.assertEqual(result['state'],'additional_components_unresolved')
        self.assertEqual(result['entries'][0]['count'],1)
        self.assertFalse(result['executionEligible'])

    def test_rpc_true_without_fresh_object_count_times_out(self):
        self.append_summary(0)
        self.client.simRunConsoleCommand.return_value=True
        with self.assertRaisesRegex(ValueError,'No complete fresh'):
            probe.read_child_inventory(self.client,self.log,self.references)
        self.client.simRunConsoleCommand.assert_called_once()

    def test_invalid_camera_path_is_rejected_before_console_rpc(self):
        self.references['BackCenterCamera']['objectPath']='/Game/X.BP_PIPCamera_C_0;quit'
        with self.assertRaisesRegex(ValueError,'exact child camera path'):
            probe.read_child_inventory(self.client,self.log,self.references)
        self.client.simRunConsoleCommand.assert_not_called()

    def glyph_client(self,visible=False,colliding=False):
        def reply(command):
            if command.startswith('obj list '):
                path=command.split('INSIDE=')[1]
                primitive='class=PrimitiveComponent ' in command
                with self.log.open('a',encoding='utf-8',newline='') as stream:
                    stream.write('[2026.10.28-01.42.27:459][255]Obj List: '+command[len('obj list '):]+'\r\n')
                    if primitive:
                        stream.write('[2026.10.28-01.42.27:459][255]  StaticMeshComponent '+path+'.LookAtGlyph  0.01  0.02\r\n')
                    stream.write('[2026.10.28-01.42.27:459][255]'+('1' if primitive else '0')+' Objects (Total: 0.000M / Max: 0.000M)\r\n')
            else:
                prefix,cls,field,outer=command.split()
                self.assertEqual((prefix,cls),('getall','StaticMeshComponent'))
                path=outer[len('OUTER='):]
                body=('(ObjectType=ECC_WorldStatic,CollisionEnabled='+('QueryAndPhysics' if colliding else 'NoCollision')+','
                      'CollisionProfileName="NoCollision",bSimulatePhysics=False,bAutoWeld=False,'
                      'bNotifyRigidBodyCollision=True,CollisionResponses=(ResponseToChannels='
                      '(WorldStatic=ECR_Block,Pawn=ECR_Block),ResponseArray=))')
                values=dict(StaticMesh="StaticMesh'/Engine/BasicShapes/Cone.Cone'",BodyInstance=body,
                            bHiddenInGame='True',bVisible='True' if visible else 'False')
                with self.log.open('a',encoding='utf-8',newline='') as stream:
                    stream.write('[2026.10.28-01.42.27:459][255]0) StaticMeshComponent '+path+'.LookAtGlyph.'+field+' = '+values[field]+'\r\n')
            return True
        self.client.simRunConsoleCommand.side_effect=reply

    def test_five_disabled_debug_glyphs_are_read_and_boundedly_excluded(self):
        self.glyph_client()
        result=probe.read_child_inventory(self.client,self.log,self.references)
        self.assertEqual(result['state'],'disabled_debug_glyphs_only')
        self.assertEqual(result['consoleRequests'],30)
        self.assertEqual(self.client.simRunConsoleCommand.call_count,30)
        glyphs=[item for item in result['entries'] if item['className']=='PrimitiveComponent']
        self.assertEqual(len(glyphs),5)
        self.assertTrue(all(item['glyphReview']['excludedFromActiveSimulationEnvelope'] for item in glyphs))
        self.assertTrue(all(len(item['glyphQueries'])==4 for item in glyphs))
        self.assertFalse(result['executionEligible'])
        self.assertFalse(result['arbitraryAttachedActorsVerified'])

    def test_visible_or_colliding_debug_mesh_stays_unresolved(self):
        for change in (dict(visible=True),dict(colliding=True)):
            with self.subTest(change=change):
                self.client.reset_mock();self.glyph_client(**change)
                result=probe.read_child_inventory(self.client,self.log,self.references)
                self.assertEqual(result['state'],'additional_components_unresolved')
                self.assertEqual(result['consoleRequests'],30)
                self.assertEqual(self.client.simRunConsoleCommand.call_count,30)
                self.assertTrue(all(item['glyphReview']['excludedFromActiveSimulationEnvelope'] is False
                                    for item in result['entries'] if item['className']=='PrimitiveComponent'))

    def test_zero_summary_for_foreign_query_header_is_rejected(self):
        def reply(command):
            self.append_summary(0,command.replace('BP_PIPCamera_C_0','BP_PIPCamera_C_999'))
            return True
        self.client.simRunConsoleCommand.side_effect=reply
        with self.assertRaisesRegex(ValueError,'exact query identity'):
            probe.read_child_inventory(self.client,self.log,self.references)
        self.client.simRunConsoleCommand.assert_called_once()


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.workspace=Path(self.temp.name).resolve()
        self.client=SceneClient();self.client.names=['SimpleFlight']
        self.process=dict(pid=321,creationTicks='synthetic-generation',executable='synthetic-scene.exe')
        self.health=dict(runtime=dict(instanceId='runtime',maintenance=True),executor=dict(instanceId='executor'))
        asset=self.workspace/'asset.uasset';asset.write_bytes(b'fixture-asset')
        self.assets=dict(sourceFiles=[dict(relativePath=asset.name,sha256=hashlib.sha256(asset.read_bytes()).hexdigest())])
        self.envelope=dict(physicalBoundsReference=dict(fullAttitudeSphereRadiusMeters=.717),
            collisionHullReference=dict(fullYawRadiusMetersUpperBound=.614),
            legacyRadiusComparison=dict(radiusMeters=.5,physicalReferenceConflict=True))
        self.components=ModuleType('autms_runtime.vehicle_components')
        self.components.discover_actor=Mock(return_value=ACTOR)
        self.components.component_queries=Mock(return_value=[
            'getall Actor RootComponent NAME=SimpleFlight',
            'getall Actor bActorEnableCollision NAME=SimpleFlight'])
        self.components.parse_component_snapshot=Mock(return_value=dict(state='verified_fixture',childActorReferences={}))
        self.components.envelope_bindings=Mock(return_value=dict(fixture=True))

    def guards(self,healths=None,processes=None,query=None):
        stack=ExitStack();self.addCleanup(stack.close)
        stack.enter_context(patch.dict(sys.modules,{'autms_runtime.vehicle_components':self.components}))
        self.health_mock=stack.enter_context(patch.object(probe,'service_health',side_effect=healths or [self.health,self.health]))
        stack.enter_context(patch.object(probe,'scene_process',side_effect=processes or [self.process,self.process]))
        stack.enter_context(patch.object(probe,'identity',return_value=dict(pid=123,creationTicks='fixture-owner')))
        stack.enter_context(patch.object(vehicle_asset_geometry,'inspect_vehicle_assets',return_value=self.assets))
        stack.enter_context(patch.object(vehicle_envelope,'build_vehicle_envelope',return_value=self.envelope))
        stack.enter_context(patch.object(probe,'read_child_inventory',return_value=dict(
            state='no_extra_primitives_or_child_components',entries=[],executionEligible=False)))
        def normal_query(client,log,command):
            self.assertTrue(marker_path(self.workspace).is_file())
            client.calls.append(command)
            return dict(command=command,rpcReply=True,log=ROOT_LINE,logOffset=0,logEnd=len(ROOT_LINE))
        self.query_mock=stack.enter_context(patch.object(probe,'read_query',side_effect=query or normal_query))
        return stack

    def failures(self):return list(probe.evidence_root(self.workspace).glob('envelope-*/failure.json'))

    def test_existing_maintenance_is_preserved_and_no_rpc_sent(self):
        self.guards();marker=marker_path(self.workspace);marker.parent.mkdir(parents=True)
        marker.write_text('{"jobId":"foreign-owner"}',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'already owned'):probe.collect(self.workspace,self.client)
        self.assertEqual(json.loads(marker.read_text())['jobId'],'foreign-owner')
        self.health_mock.assert_not_called();self.assertEqual(self.client.calls,[])

    def test_concurrent_probe_lock_rejected_before_creating_maintenance(self):
        self.guards()
        with DataLock(probe.environment_root(self.workspace)/'probe.lock'):
            with self.assertRaises(DataBusy):probe.collect(self.workspace,self.client)
        self.assertFalse(marker_path(self.workspace).exists());self.assertEqual(self.client.calls,[])

    def test_invisible_maintenance_barrier_rejected_before_rpc_and_released(self):
        bad=copy.deepcopy(self.health);bad['runtime']['maintenance']=False
        self.guards(healths=[bad])
        with self.assertRaisesRegex(ValueError,'not visible'):probe.collect(self.workspace,self.client)
        self.assertFalse(marker_path(self.workspace).exists());self.assertEqual(self.client.calls,[])

    def test_same_job_foreign_owner_before_rpc_is_rejected_and_not_unlinked(self):
        self.guards()
        def replace_owner(workspace):
            marker=marker_path(workspace)
            record=json.loads(marker.read_text(encoding='utf-8'))
            original_job=record['jobId']
            record['ownerIdentity']=dict(pid=999,creationTicks='replacement-owner')
            marker.write_text(json.dumps(record),encoding='utf-8')
            self.assertEqual(json.loads(marker.read_text())['jobId'],original_job)
            return self.health
        self.health_mock.side_effect=replace_owner
        with self.assertRaisesRegex(ValueError,'ownership changed'):
            probe.collect(self.workspace,self.client)
        self.assertEqual(json.loads(marker_path(self.workspace).read_text())['ownerIdentity'],
                         dict(pid=999,creationTicks='replacement-owner'))
        self.assertEqual(self.client.calls,[])
        self.query_mock.assert_not_called()
        self.assertFalse((probe.evidence_root(self.workspace)/'latest.json').exists())

    def test_unresolved_control_marker_blocks_before_rpc(self):
        self.guards();marker=marker_path(self.workspace);marker.parent.mkdir(parents=True)
        unresolved=marker.parent/'execution_unresolved.json';unresolved.write_text('{}')
        with self.assertRaisesRegex(ValueError,'Unresolved control'):probe.collect(self.workspace,self.client)
        self.assertTrue(unresolved.exists());self.assertFalse(marker.exists());self.assertEqual(self.client.calls,[])

    def test_query_failure_keeps_barrier_and_does_not_publish(self):
        self.guards(query=Mock(side_effect=ValueError('unsupported query')))
        with self.assertRaisesRegex(ValueError,'unsupported query'):probe.collect(self.workspace,self.client)
        self.assertTrue(marker_path(self.workspace).exists())
        self.assertFalse((probe.evidence_root(self.workspace)/'latest.json').exists())
        self.assertEqual(len(self.failures()),1)

    def test_replaced_service_generation_after_reads_is_not_published(self):
        changed=copy.deepcopy(self.health);changed['runtime']['instanceId']='replaced'
        self.guards(healths=[self.health,changed])
        with self.assertRaisesRegex(ValueError,'generation changed'):probe.collect(self.workspace,self.client)
        self.assertTrue(marker_path(self.workspace).exists());self.assertEqual(len(self.failures()),1)
        self.assertFalse((probe.evidence_root(self.workspace)/'latest.json').exists())

    def test_replaced_scene_generation_after_reads_is_not_published(self):
        self.guards(processes=[self.process,dict(self.process,creationTicks='new-generation')])
        with self.assertRaisesRegex(ValueError,'generation changed'):probe.collect(self.workspace,self.client)
        self.assertTrue(marker_path(self.workspace).exists());self.assertEqual(len(self.failures()),1)

    def test_changed_asset_bytes_after_inspection_keep_barrier(self):
        self.guards();(self.workspace/'asset.uasset').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'assets changed'):probe.collect(self.workspace,self.client)
        self.assertTrue(marker_path(self.workspace).exists());self.assertEqual(len(self.failures()),1)

    def test_success_is_immutable_bound_to_artifacts_and_clears_own_barrier(self):
        self.guards();original=copy.deepcopy(self.assets)
        result=probe.collect(self.workspace,self.client)
        folder=probe.evidence_root(self.workspace)/result['id']
        raw=(folder/'dossier.json').read_bytes();dossier=json.loads(raw)
        self.assertEqual(hashlib.sha256(raw).hexdigest(),result['artifactSha256'])
        for item in dossier['artifacts']:
            self.assertEqual(hashlib.sha256((folder/item['file']).read_bytes()).hexdigest(),item['sha256'])
        self.assertEqual(self.assets,original);self.assertFalse(marker_path(self.workspace).exists())
        self.assertFalse(result['executionEligible']);self.assertFalse(dossier['controlApplied'])
        self.assertFalse(dossier['physxShapesVerified'])
        self.assertEqual(dossier['summary']['candidateProfile']['bodyRadiusMeters'],.75)
        self.assertEqual(dossier['usage'],dict(consoleRequests=3,imageRequests=0,modelRequests=0,flightRequests=0))
        self.assertFalse(any(call.startswith(('simSet','enableApiControl','armDisarm','takeoff','landAsync','move')) for call in self.client.calls))
        with self.assertRaises(FileExistsError):probe._json(folder/'dossier.json',dict(overwrite=True))
        self.assertEqual((folder/'dossier.json').read_bytes(),raw)

    def test_owner_replacement_before_publication_is_rejected_and_preserved(self):
        self.guards()
        original_json=probe._json
        def swap_owner(path,value):
            result=original_json(path,value)
            if path.name=='queries.json':
                marker_path(self.workspace).write_text('{"jobId":"replacement-owner"}',encoding='utf-8')
            return result
        with patch.object(probe,'_json',side_effect=swap_owner),self.assertRaisesRegex(ValueError,'owner'):
            probe.collect(self.workspace,self.client)
        self.assertEqual(json.loads(marker_path(self.workspace).read_text())['jobId'],'replacement-owner')
        self.assertFalse((probe.evidence_root(self.workspace)/'latest.json').exists())
        self.assertEqual(len(self.failures()),1)


if __name__=='__main__':unittest.main()
