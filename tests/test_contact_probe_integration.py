"""Contact refinement guards with fake RPC and disposable immutable sources."""
from contextlib import ExitStack
import copy
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autms_runtime.contact_probe import collect
from autms_runtime.contact_evidence import evidence_root
from autms_runtime.environment_scene_probe import collect_scene_probe
from autms_runtime.maintenance import marker_path
from test_environment_scene_probe import SceneClient,region,vector


class ContactClient(SceneClient):
    def __init__(self):
        super().__init__()
        self.scale_reads=0
        self.scale_changes=False

    def simGetObjectScale(self,actor):
        self.calls.append('simGetObjectScale:'+actor)
        self.scale_reads+=1
        factor=2. if self.scale_changes and self.scale_reads>1 else 1.
        return vector(factor,factor,factor)


class ContactProbeIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.workspace=Path(self.temp.name).resolve()
        self.source=self.workspace/'parent';self.source.mkdir()
        frozen_region=region();frozen_region['envelope']['reviewState']='provisional'
        probe=collect_scene_probe(SceneClient(),self.source,frozen_region,vector)
        self.process=dict(pid=321,creationTicks='synthetic-generation',executable='synthetic-scene.exe')
        self.parent=dict(sceneProcessIdentity=self.process,sceneProbe=probe,
            regionSnapshot=frozen_region,regionDigest='synthetic-region',deployment=dict(files=[]))
        package=self.workspace/'A_No_CNN 150K/CityEnviron/WindowsNoEditor'
        asset=package/'CityEnviron/Content/Vehicle.uasset';asset.parent.mkdir(parents=True);asset.write_bytes(b'synthetic-vehicle')
        digest=hashlib.sha256(asset.read_bytes()).hexdigest()
        self.assets=dict(assetLocalRadiusXYMeters=.6,assetLocal=dict(body=dict(collision=dict(convexElements=[]))),sourceFiles=[dict(
            relativePath=str(asset.relative_to(self.workspace)),sha256=digest)])
        self.parent['deployment']['files']=[dict(relativePath=asset.relative_to(package).as_posix(),sha256=digest)]
        self.reference=dict(id='environment-'+'a'*32,artifactSha256='b'*64,currentProcessAssociation='same_process_generation')
        self.health=dict(runtime=dict(instanceId='runtime',maintenance=True),executor=dict(instanceId='executor'))
        self.client=ContactClient()

    def guards(self,source=None,processes=None,healths=None):
        stack=ExitStack();self.addCleanup(stack.close)
        stack.enter_context(patch('autms_runtime.contact_probe.latest_environment',return_value=dict(evidence=source or self.reference)))
        stack.enter_context(patch('autms_runtime.contact_probe.parent_dossier',return_value=(self.source,self.parent)))
        stack.enter_context(patch('autms_runtime.contact_probe.service_health',side_effect=healths or [self.health,self.health]))
        stack.enter_context(patch('autms_runtime.contact_probe.scene_process',side_effect=processes or [self.process,self.process]))
        stack.enter_context(patch('autms_runtime.contact_probe.identity',return_value=dict(pid=123,creationTicks='fixture')))
        stack.enter_context(patch('autms_runtime.vehicle_asset_geometry.inspect_vehicle_assets',return_value=self.assets))
        return stack

    def test_ground_contact_profile_is_fixed_bounded_and_keeps_all_occupancy(self):
        self.client.occupied=True
        probe=collect_scene_probe(self.client,self.workspace/'fixed-profile',self.parent['regionSnapshot'],vector,
                                  profile='ground_contact_v1')
        self.assertEqual(probe['request']['sizeMeters'],dict(x=6,y=6,z=6))
        self.assertEqual(probe['request']['resolutionMeters'],.125)
        self.assertEqual(probe['request']['collectionProfile'],'ground_contact_v1')
        self.assertEqual(probe['gridSummary']['cellCount'],110592)
        self.assertEqual(probe['gridSummary']['occupiedCellCount'],110592)
        self.assertTrue(all(c['status']=='blocked' for c in probe['candidates']))
        self.assertFalse(probe['executionEligible'])
        self.assertFalse(any(call.startswith(('simSet','enableApiControl','armDisarm','takeoff','landAsync','move')) for call in self.client.calls))

    def test_unknown_profile_is_rejected_before_any_rpc(self):
        with self.assertRaisesRegex(ValueError,'Unregistered'):
            collect_scene_probe(self.client,self.workspace/'unregistered',self.parent['regionSnapshot'],vector,profile='custom-free-space')
        self.assertEqual(self.client.calls,[])

    def test_refinement_rejects_parent_from_a_different_process_before_rpc(self):
        self.guards(processes=[dict(self.process,creationTicks='new-generation')])
        with self.assertRaisesRegex(ValueError,'another scene process'):
            collect(self.workspace,client=self.client,vector_factory=vector)
        self.assertEqual(self.client.calls,[])
        self.assertFalse(marker_path(self.workspace).exists())

    def test_refinement_requires_parent_be_marked_current(self):
        self.guards(source=dict(self.reference,currentProcessAssociation='historical_or_unknown'))
        with self.assertRaisesRegex(ValueError,'another scene process'):
            collect(self.workspace,client=self.client,vector_factory=vector)
        self.assertEqual(self.client.calls,[])
        self.assertFalse(marker_path(self.workspace).exists())

    def test_refinement_requires_runtime_to_observe_maintenance_barrier(self):
        unavailable=copy.deepcopy(self.health);unavailable['runtime']['maintenance']=False
        self.guards(healths=[unavailable])
        with self.assertRaisesRegex(ValueError,'[Mm]aintenance'):
            collect(self.workspace,client=self.client,vector_factory=vector)
        self.assertEqual(self.client.calls,[])
        self.assertFalse(marker_path(self.workspace).exists())

    def test_changed_actor_scale_keeps_uncertain_rpc_barrier_and_does_not_publish(self):
        self.guards();self.client.scale_changes=True
        with self.assertRaisesRegex(ValueError,'Actor scale changed'):
            collect(self.workspace,client=self.client,vector_factory=vector)
        self.assertTrue(marker_path(self.workspace).exists())
        self.assertFalse((evidence_root(self.workspace)/'latest.json').exists())
        self.assertTrue(list(evidence_root(self.workspace).glob('contact-*/failure.json')))

    def test_changed_service_generation_after_query_keeps_barrier_and_no_publication(self):
        changed=copy.deepcopy(self.health);changed['runtime']['instanceId']='replacement'
        self.guards(healths=[self.health,changed])
        with self.assertRaisesRegex(ValueError,'Scene or services changed'):
            collect(self.workspace,client=self.client,vector_factory=vector)
        self.assertTrue(marker_path(self.workspace).exists())
        self.assertFalse((evidence_root(self.workspace)/'latest.json').exists())

    def test_successful_refinement_releases_only_its_barrier_and_preserves_parent(self):
        original=copy.deepcopy(self.parent);self.guards()
        result=collect(self.workspace,client=self.client,vector_factory=vector)
        self.assertEqual(result['summary']['probeMode'],'refined_current')
        self.assertFalse(result['executionEligible'])
        self.assertEqual(result['summary']['sourceEnvironmentId'],self.reference['id'])
        self.assertFalse(marker_path(self.workspace).exists())
        self.assertEqual(self.parent,original)
        self.assertTrue((evidence_root(self.workspace)/result['id']/'collision.binvox').is_file())

if __name__=='__main__':unittest.main()
