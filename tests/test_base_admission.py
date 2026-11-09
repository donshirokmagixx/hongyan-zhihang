"""Complete temporary collision archives; the parent archive parser is mocked.

The existing vertical-preflight suite tests that independent parent parser's
full chain. Here no RPC, process discovery, clock-dependent expiry, or service
is used; changed artifacts are deliberately re-signed to test recomputation.
"""
import copy
import datetime
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autms_runtime import base_admission as admission
from autms_runtime.attribution_geometry import analyze_attribution, _cell_bounds
from test_contact_geometry import fixture
from test_vertical_preflight import encoded
from test_liftoff_policy import SCENE


ACTOR = '/Game/Main_CityEnvironment.Main_CityEnvironment:PersistentLevel.SimpleFlight'


class BaseAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name).resolve()
        self.cid = 'collision-' + '3'*32
        self.folder = self.workspace/'research/mainline_20261020/runtime_data/collision_probes'/self.cid
        self.folder.mkdir(parents=True)
        bounds = dict(min=[-4., -4., -5.], max=[4., 4., 5.])
        self.b = fixture(lambda x,y,z: z >= .25, bounds)
        self.a = fixture(lambda x,y,z: z >= .25 or
            (abs(x)<.25 and abs(y)<.25 and -.25<z<.25), bounds)
        for grid in (self.a, self.b):
            grid['request']['frameRegistration']['actorName'] = 'SimpleFlight'
            grid['request']['frameRegistration']['vehicleName'] = 'SimpleFlight'
        self.body = dict(pose=dict(x=0.,y=0.,z=0.), orientation=dict(w=1.,x=0.,y=0.,z=0.))
        self.envelope_ref = dict(id='envelope-'+'2'*32,artifactSha256='b'*64,
            recordedAt=self.at(0),scope='vehicle_component_envelope_diagnostic_only',executionEligible=False)
        self.liftoff_ref = dict(id='liftoff-'+'1'*32,artifactSha256='a'*64,
            recordedAt=self.at(0),scope='vertical_liftoff_shadow_diagnostic_only',executionEligible=False)
        self.source = dict(dossier=dict(id=self.liftoff_ref['id'], recordedAt=self.at(0),
            scope=self.liftoff_ref['scope'], sourceEnvelope=copy.deepcopy(self.envelope_ref),
            sceneProcessIdentity=copy.deepcopy(SCENE),
            probe=dict(request=copy.deepcopy(self.b['request']), bodyAfter=copy.deepcopy(self.body),
                       settingsSha256='c'*64)),
            sourceEnvelope=dict(sceneProcessIdentity=copy.deepcopy(SCENE), actorPath=ACTOR),
            sourceEnvelopeArtifacts={'components.json':dict(actorPath=ACTOR),
                'assets.json':dict(sourceFiles=[dict(relativePath='assets/mesh.bin',sha256='d'*64)]),
                'candidate_profile.json':dict(reviewState='pending',bodyRadiusMeters=.75,
                    sourceEnvelopeId=self.envelope_ref['id'],executionEligible=False)},
            analysis=dict(missingPrerequisites=['home_not_registered', 'dynamics_stop_policy_unreviewed']))
        self.submission = dict(sourceEvidence=copy.deepcopy(self.liftoff_ref),
            sourceEnvelope=copy.deepcopy(self.envelope_ref), bodyPose=copy.deepcopy(self.body),
            executorInstance='executor-before-upgrade',sceneProcessIdentity=copy.deepcopy(SCENE),
            simulationStateApplied=True,flightControlApplied=False,executionEligible=False)
        self.job = dict(schemaVersion='1.0',jobId=self.cid,state='succeeded',quarantined=False,reason=None,
            restorationVerified=True,recoveryOnly=False,simulationStateWrites=4,voxelRequests=3,
            pauseMayHaveChanged=True,collisionMayHaveChanged=True,origin=copy.deepcopy(self.body['pose']),
            updatedAt=self.at(30),spec=dict(jobId=self.cid,sceneProcessIdentity=copy.deepcopy(SCENE),
                actorPath=ACTOR,request=copy.deepcopy(self.b['request']), outputFolder=str(self.folder),
                originalPause=False,originalCollision=True))
        self.blobs = {'A1.binvox':encoded(self.a),'B.binvox':encoded(self.b),'A2.binvox':encoded(self.a)}
        self.rows = self.journal()
        self.dossier = dict(schemaVersion='1.0',id=self.cid,recordedAt=self.at(40),
            scope='restored_paused_actor_collision_attribution',job=self.job,submission=self.submission,
            analysis=analyze_attribution(self.a,self.b,self.a,self.body['pose']),
            simulationStateApplied=True,controlApplied=True,flightControlApplied=False,
            executionEligible=False,acceptedAsCompletionEvidence=False)
        self.resign()
        self.loader = patch.object(admission,'load_liftoff_evidence',return_value=self.source).start()
        self.addCleanup(patch.stopall)

    @staticmethod
    def at(number):
        return (datetime.datetime(2026,10,28,tzinfo=datetime.timezone.utc)+
                datetime.timedelta(milliseconds=number*10)).isoformat()

    def journal(self):
        request = self.b['request']
        pause = lambda value: dict(rpcReturned=True,operation='simPause',paused=value)
        setter = lambda value: dict(rpcReturned=True,command='ke '+ACTOR+
            ' SetActorEnableCollision '+str(value).lower(),propertyReadbackStillRequired=True)
        capture = lambda name: dict(rpcReturned=True,bytes=len(self.blobs[name]),
            sha256=hashlib.sha256(self.blobs[name]).hexdigest())
        rows = [dict(event='job_started',state='preflight')]
        steps = [
            ('check_initial_pause','is_paused',[],False),
            ('check_initial_collision','collision_enabled',[ACTOR],True),
            ('pause','pause',[True],pause(True)),
            ('verify_pause','is_paused',[],True),
            ('capture_a1','capture_voxel',[request,str(self.folder/'A1.binvox')],capture('A1.binvox')),
            ('disable_collision','set_actor_collision',[ACTOR,False],setter(False)),
            ('verify_disabled','collision_enabled',[ACTOR],False),
            ('capture_b','capture_voxel',[request,str(self.folder/'B.binvox')],capture('B.binvox')),
            ('restore_collision','set_actor_collision',[ACTOR,True],setter(True)),
            ('verify_collision','collision_enabled',[ACTOR],True),
            ('capture_a2','capture_voxel',[request,str(self.folder/'A2.binvox')],capture('A2.binvox')),
            ('final_collision_check','collision_enabled',[ACTOR],True),
            ('unpause','collision_enabled',[ACTOR],True),
            ('unpause','pause',[False],pause(False)),
            ('verify_unpaused','is_paused',[],False)]
        for state,operation,args,receipt in steps:
            rows.extend([dict(event='intent',state=state,operation=operation,args=copy.deepcopy(args)),
                         dict(event='returned',state=state,operation=operation,receipt=copy.deepcopy(receipt))])
        rows.append(dict(event='job_finished',state='succeeded',restorationVerified=True))
        for index,row in enumerate(rows):
            row.update(at=self.at(index),monotonic=100.+index*.01,jobId=self.cid)
        return rows

    def resign(self):
        self.blobs['state.json'] = json.dumps(self.job).encode()
        self.blobs['submission.json'] = json.dumps(self.submission).encode()
        self.blobs['journal.jsonl'] = b'\n'.join(json.dumps(r).encode() for r in self.rows)+b'\n'
        entries = []
        for name,raw in self.blobs.items():
            (self.folder/name).write_bytes(raw)
            entries.append(dict(file=name,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest()))
        self.dossier['artifacts'] = entries
        raw = json.dumps(self.dossier).encode()
        (self.folder/'dossier.json').write_bytes(raw)
        self.sha = hashlib.sha256(raw).hexdigest()

    def build(self):
        return admission.build_profile(self.workspace,self.cid,self.sha)

    def test_verified_geometry_keeps_raw_ground_blockage_and_requires_live_checks(self):
        profile = self.build()
        self.loader.assert_called_once_with(self.workspace,self.liftoff_ref['id'],self.liftoff_ref['artifactSha256'])
        self.assertEqual(profile['scope'],'native_vertical_trial_only')
        self.assertEqual(profile['state'],'simulation_trial_reviewed')
        self.assertEqual(profile['observedAt'],self.rows[16]['at'])
        self.assertEqual(profile['validitySeconds'],60)
        self.assertLess(profile['observedAt'],profile['sourceRecordedAt'])
        self.assertTrue(profile['requiresOnlinePositionCrosscheck'])
        for field in ('executionEligible','acceptedAsCompletionEvidence','taskCompletion','controlApplied','flightControlApplied'):
            self.assertIs(profile[field],False)
        analysis = profile['sourceAnalysis']
        self.assertEqual(analysis['backgroundInitial']['result']['status'],'blocked')
        self.assertEqual(analysis['backgroundFullCorridor']['result']['status'],'blocked')
        self.assertEqual(analysis['backgroundAboveSupportPlane']['result']['status'],'free_sampled')
        self.assertFalse(profile['groundSupport']['currentContactVerified'])
        self.assertFalse(profile['groundSupport']['completeTakeoffPathVerified'])
        self.assertTrue(profile['sourceCollision']['controlApplied'])
        self.assertEqual(profile['sourceEnvelopeCandidate']['reviewState'],'pending')
        self.assertEqual(profile['sourcePrerequisites'],self.source['analysis']['missingPrerequisites'])
        limits = profile['verticalGuardLimits']
        self.assertEqual((limits['riseMeters'],limits['maxHorizontalDriftMeters'],limits['maxSpeedMetersPerSecond'],
            limits['maxTiltDegrees'],limits['heartbeatTtlSeconds']),(3.,.2,3.,15.,3.))
        self.assertEqual(profile['worldGrid']['occupiedCells'],sum(self.b['cellValues']))
        self.assertEqual(profile['worldGrid']['sha256'],hashlib.sha256(self.blobs['B.binvox']).hexdigest())
        self.assertEqual(profile['trialAnalysis']['fullRawResult']['status'],'blocked')
        self.assertTrue(profile['trialAnalysis']['fullRawResult']['coverageComplete'])
        self.assertEqual(profile['trialWorldClearance']['result']['status'],'free_sampled')
        self.assertEqual(profile['trialBounds']['min'][:2],[-1.7,-1.7])
        self.assertEqual(profile['verticalGuardLimits']['maxDescentMeters'],.05)
        self.assertTrue(set(profile['trialAnalysis']['occupiedIntersectionIndices']).issubset(
            set(profile['groundSupport']['cellIndices'])))
        interval = profile['groundSupport']['groundTopIntervalNed']
        for index in profile['groundSupport']['cellIndices']:
            self.assertEqual(self.b['cellValues'][index],1)
            self.assertGreaterEqual(_cell_bounds(self.b,index)[0][2],interval['min']-1e-9)

    def test_immutable_publish_load_and_latest_independence(self):
        profile = self.build(); reference = admission.publish_profile(self.workspace,profile)
        (admission.profile_root(self.workspace)/'latest.json').write_text('{malformed')
        self.assertEqual(admission.publish_profile(self.workspace,profile),reference)
        loaded = admission.load_profile(self.workspace,reference['id'],reference['artifactSha256'])
        self.assertEqual(loaded,profile)
        self.assertEqual(loaded['observedAt'],self.rows[16]['at'])
        self.assertFalse((self.workspace/'research/mainline_20261020/assets/regions').exists())
        self.assertFalse((self.workspace/'research/mainline_20261020/runtime_data/missions').exists())

    def test_published_or_client_modified_permissions_and_support_are_rejected(self):
        profile = self.build()
        for field,value in [('executionEligible',True),('taskCompletion',True),('validitySeconds',3600)]:
            forged = copy.deepcopy(profile); forged[field] = value
            with self.subTest(field=field),self.assertRaisesRegex(ValueError,'independently rebuilt'):
                admission.publish_profile(self.workspace,forged)
        reference = admission.publish_profile(self.workspace,profile)
        path = admission.profile_root(self.workspace)/reference['id']/'profile.json'
        changed = copy.deepcopy(profile); changed['groundSupport']['cellIndices'].append(0)
        raw = json.dumps(changed).encode(); path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError,'SHA256'):
            admission.load_profile(self.workspace,reference['id'],reference['artifactSha256'])
        with self.assertRaisesRegex(ValueError,'independently rebuilt'):
            admission.load_profile(self.workspace,reference['id'],hashlib.sha256(raw).hexdigest())
        with self.assertRaisesRegex(ValueError,'Immutable profile'):
            admission.publish_profile(self.workspace,profile)

    def test_artifact_bytes_and_exact_file_set_and_dossier_hash(self):
        with self.assertRaisesRegex(ValueError,'SHA256'):
            admission.build_profile(self.workspace,self.cid,'0'*64)
        (self.folder/'B.binvox').write_bytes(self.blobs['B.binvox']+b'junk')
        with self.assertRaisesRegex(ValueError,'byte/hash'):
            self.build()
        self.resign(); self.dossier['artifacts'][0]['file']='../A1.binvox'
        raw=json.dumps(self.dossier).encode();(self.folder/'dossier.json').write_bytes(raw)
        self.sha=hashlib.sha256(raw).hexdigest()
        with self.assertRaisesRegex(ValueError,'Exact collision artifact set'):
            self.build()

    def test_signed_claims_do_not_replace_native_setter_and_property_readback(self):
        mutations = [
            (12,'receipt',dict(rpcReturned=True,command='set '+ACTOR+' bActorEnableCollision false',propertyReadbackStillRequired=True)),
            (14,'receipt',True),(20,'receipt',False),(26,'receipt',False),
            (30,'receipt',True),(16,'receipt',dict(rpcReturned=True,bytes=1,sha256='a'*64)),
            (11,'args',[ACTOR,True]),(28,'receipt',dict(rpcReturned=True,operation='simPause',paused=True))]
        original=copy.deepcopy(self.rows)
        for index,key,value in mutations:
            self.rows=copy.deepcopy(original);self.rows[index][key]=value;self.resign()
            with self.subTest(index=index),self.assertRaisesRegex(ValueError,'intent/readback'):
                self.build()

    def test_incomplete_out_of_order_wrong_worker_and_false_restore_are_rejected(self):
        original=copy.deepcopy(self.rows)
        variants=[]
        changed=copy.deepcopy(original);changed[7],changed[8]=changed[8],changed[7];variants.append(changed)
        changed=copy.deepcopy(original);changed[16]['jobId']='collision-'+'4'*32;variants.append(changed)
        changed=copy.deepcopy(original);changed[-1]['restorationVerified']=False;variants.append(changed)
        changed=copy.deepcopy(original);changed[16]['at']=self.at(0);variants.append(changed)
        variants.append(original[:-1])
        for number,rows in enumerate(variants):
            self.rows=rows;self.resign()
            with self.subTest(number=number),self.assertRaises(ValueError):self.build()
        self.rows=original;self.job['restorationVerified']=False;self.resign()
        with self.assertRaisesRegex(ValueError,'restoration'):
            self.build()

    def test_worker_output_scene_parent_and_origin_are_strictly_bound(self):
        original_job=copy.deepcopy(self.job);original_submission=copy.deepcopy(self.submission)
        mutations=[('output',lambda:self.job['spec'].update(outputFolder=str(self.workspace/'elsewhere'))),
            ('scene',lambda:self.job['spec']['sceneProcessIdentity'].update(creationTicks='987654321')),
            ('actor',lambda:self.job['spec'].update(actorPath=ACTOR.replace('Main_CityEnvironment','Wrong_Level'))),
            ('origin',lambda:self.submission['bodyPose']['pose'].update(z=.05)),
            ('source',lambda:self.submission['sourceEvidence'].update(scope='unverified')),
            ('envelope',lambda:self.submission['sourceEnvelope'].update(artifactSha256='e'*64))]
        for name,change in mutations:
            self.job=copy.deepcopy(original_job);self.submission=copy.deepcopy(original_submission)
            self.dossier.update(job=self.job,submission=self.submission);change();self.resign()
            with self.subTest(name=name),self.assertRaises(ValueError):self.build()

    def test_small_native_ground_settling_keeps_current_origin_without_rebinding_parent(self):
        self.submission['bodyPose']['pose']['z']=.006
        self.job['origin']['z']=.006
        self.dossier['analysis']=analyze_attribution(self.a,self.b,self.a,self.submission['bodyPose']['pose'])
        self.resign();profile=self.build()
        self.assertEqual(profile['origin']['z'],.006)
        self.assertEqual(profile['homeFrame']['sourceBodyPose']['pose']['z'],0.)
        self.assertEqual(profile['worldGrid']['request'],self.source['dossier']['probe']['request'])
        self.submission['bodyPose']['pose']['z']=.0101
        self.job['origin']['z']=.0101
        self.dossier['analysis']=analyze_attribution(self.a,self.b,self.a,self.submission['bodyPose']['pose'])
        self.resign()
        with self.assertRaisesRegex(ValueError,'origin differs'):
            self.build()

    def test_recomputed_attribution_rejects_forged_success_and_unrestored_grid(self):
        self.dossier['analysis']['selfOnlyDifference']['count'] += 1;self.resign()
        with self.assertRaisesRegex(ValueError,'recomputation'):
            self.build()
        self.dossier['analysis']=analyze_attribution(self.a,self.b,self.a,self.body['pose'])
        self.blobs['A2.binvox']=self.blobs['B.binvox']
        self.rows=self.journal();self.resign()
        with self.assertRaisesRegex(ValueError,'recomputation'):
            self.build()

    def test_counterfactual_wall_above_floor_cannot_be_reviewed(self):
        # Unlike genuine ground, a B obstacle above the plane may not be masked.
        bounds=dict(min=[-4.,-4.,-5.],max=[4.,4.,5.])
        wall=lambda x,y,z:z>=.25 or (1.<x<1.5 and abs(y)<.5 and -1.5<z<0.)
        self.b=fixture(wall,bounds)
        self.a=fixture(lambda x,y,z:wall(x,y,z) or (abs(x)<.25 and abs(y)<.25 and -.25<z<.25),bounds)
        for grid in (self.a,self.b):
            grid['request']['frameRegistration'].update(actorName='SimpleFlight',vehicleName='SimpleFlight')
        self.blobs.update({'A1.binvox':encoded(self.a),'B.binvox':encoded(self.b),'A2.binvox':encoded(self.a)})
        self.dossier['analysis']=analyze_attribution(self.a,self.b,self.a,self.body['pose'])
        self.rows=self.journal();self.resign()
        with self.assertRaisesRegex(ValueError,'review is blocked'):
            self.build()

    def test_clear_nominal_corridor_does_not_authorize_obstacle_in_allowed_drift_envelope(self):
        bounds=dict(min=[-4.,-4.,-5.],max=[4.,4.,5.])
        # A cell starting at x=1.625 clears the nominal x<=1.5 corridor,
        # but intersects its required drift-expanded x<=1.7 envelope.
        self.b=fixture(lambda x,y,z:z>=.25 or (1.625<x<1.75 and abs(y)<.5 and -2.5<z<-2.),bounds,res=.125)
        self.a=fixture(lambda x,y,z:z>=.25 or (1.625<x<1.75 and abs(y)<.5 and -2.5<z<-2.) or
            (abs(x)<.25 and abs(y)<.25 and -.25<z<.25),bounds,res=.125)
        for grid in (self.a,self.b):
            grid['request']['frameRegistration'].update(actorName='SimpleFlight',vehicleName='SimpleFlight')
        self.job['spec']['request']=copy.deepcopy(self.b['request'])
        self.source['dossier']['probe']['request']=copy.deepcopy(self.b['request'])
        self.blobs.update({'A1.binvox':encoded(self.a),'B.binvox':encoded(self.b),'A2.binvox':encoded(self.a)})
        self.dossier['analysis']=analyze_attribution(self.a,self.b,self.a,self.body['pose'])
        self.assertTrue(self.dossier['analysis']['simulationScopedReviewReady'])
        self.rows=self.journal();self.resign()
        with self.assertRaisesRegex(ValueError,'non-ground world occupancy'):
            self.build()

    def test_parent_verifier_failure_and_malformed_ids_are_not_bypassed(self):
        self.loader.side_effect=ValueError('Parent source asset changed')
        with self.assertRaisesRegex(ValueError,'Parent source asset changed'):
            self.build()
        for identifier in ('../collision-'+32*'3',self.cid+'/../other','latest'):
            with self.subTest(identifier=identifier),self.assertRaises(ValueError):
                admission.build_profile(self.workspace,identifier,self.sha)
        for identifier in ('../admission-'+32*'3','latest'):
            with self.subTest(identifier=identifier),self.assertRaises(ValueError):
                admission.load_profile(self.workspace,identifier,'a'*64)


if __name__ == '__main__':
    unittest.main()
