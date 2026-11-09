"""Whole-volume horizontal review; temporary files and synthetic registered B only."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autms_runtime import horizontal_admission as admission
from autms_runtime.regions import region_digest
from autms_runtime.voxel_geometry import query_aabb
from test_contact_geometry import fixture
from test_vertical_preflight import encoded


class HorizontalAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.workspace=Path(self.temp.name).resolve()
        self.bid='admission-'+'1'*32;self.sha='b'*64;self.cid='collision-'+'2'*32
        self.folder=self.workspace/'research/mainline_20261020/runtime_data/collision_probes'/self.cid
        self.folder.mkdir(parents=True)
        self.origin=dict(x=0.,y=0.,z=0.)
        self.base=dict(id=self.bid,scope='native_vertical_trial_only',state='simulation_trial_reviewed',
            observedAt='2020-01-01T00:00:00+00:00',validitySeconds=60,
            origin=copy.deepcopy(self.origin),sceneProcessIdentity=dict(pid=1,creationTicks='2',executable='E:/fixture.exe'),
            settingsSha256='c'*64,actorPath='/Game/City.City:PersistentLevel.SimpleFlight',
            envelope=copy.deepcopy(admission._ENVELOPE),homeFrame=dict(frame='vehicle_local_ned'),
            onlineBounds=dict(maxXYDifferenceMeters=.5,maxZDifferenceMeters=.3,maxPairSkewSeconds=.1),
            sourceCollision=dict(id=self.cid,artifactSha256='d'*64),
            sourceLiftoff=dict(id='liftoff-'+'3'*32,artifactSha256='e'*64),
            sourceEnvelope=dict(id='envelope-'+'4'*32,artifactSha256='f'*64),
            executionEligible=False,acceptedAsCompletionEvidence=False,controlApplied=False)
        self.region_root=self.workspace/'research/mainline_20261020/assets/regions'
        self.region_root.mkdir(parents=True)
        self.region=dict(schemaVersion='1.0',id='city_spawn_low_candidate_v1',label='old candidate',
            sceneVersion='original',mapVersion='original',frame='airsim_ned',units='meters',
            unlistedSpace='unknown',bounds=dict(min=[-6.,-6.,-5.],max=[6.,6.,5.]),
            freeVolumes=[],obstacleVolumes=[],noEntryVolumes=[],unknownVolumes=[],
            envelope=copy.deepcopy(admission._ENVELOPE),review=dict(state='pending',evidenceRefs=[]))
        self.write_region()
        self.set_grid(lambda x,y,z:z>=.25)
        self.loader=patch.object(admission,'load_base_profile',side_effect=lambda *args:copy.deepcopy(self.base)).start()
        self.addCleanup(patch.stopall)

    def write_region(self):
        (self.region_root/'index.json').write_text(json.dumps(dict(schemaVersion='1.0',
            regions=[dict(id=self.region['id'],file='region.json')])),encoding='utf-8')
        (self.region_root/'region.json').write_text(json.dumps(self.region),encoding='utf-8')

    def set_grid(self,occupied,bounds=None):
        self.grid=fixture(occupied,bounds or dict(min=[-6.,-6.,-5.],max=[6.,6.,5.]))
        registration=self.grid['request']['frameRegistration']
        registration.update(actorName='SimpleFlight',vehicleName='SimpleFlight')
        self.base['homeFrame']['registration']=copy.deepcopy(registration)
        raw=encoded(self.grid);(self.folder/'B.binvox').write_bytes(raw)
        self.base['worldGrid']=dict(sourceCollisionId=self.cid,file='B.binvox',sha256=hashlib.sha256(raw).hexdigest(),
            request=copy.deepcopy(self.grid['request']),requestSha256=admission._hash(admission._canonical(self.grid['request'])),
            cells=len(self.grid['cellValues']),occupiedCells=sum(self.grid['cellValues']))

    def build(self):return admission.build_profile(self.workspace,self.bid,self.sha)

    def test_fixed_route_and_full_swept_volume_include_tracking_and_altitude_band(self):
        before=copy.deepcopy(self.grid);profile=self.build()
        self.loader.assert_called_once_with(self.workspace,self.bid,self.sha)
        self.assertEqual(profile['airborneRoute'],[dict(x=0.,y=0.,z=-2.8),dict(x=.4,y=0.,z=-2.8),dict(x=0.,y=0.,z=-2.8)])
        self.assertEqual(profile['frame'],'vehicle_local_ned')
        self.assertEqual(profile['routeAxis'],'vehicle_local_ned_positive_x_not_body_forward')
        self.assertEqual(profile['deviationBounds'],dict(maxCrossTrackXYMeters=.15,minRiseMeters=2.6,maxRiseMeters=3.))
        bounds=profile['completeSweptVolume']['bounds']
        for a,b in zip(bounds['min'],[-1.65,-1.65,-4.3]):self.assertAlmostEqual(a,b)
        for a,b in zip(bounds['max'],[2.05,1.65,-1.3]):self.assertAlmostEqual(a,b)
        self.assertEqual(profile['pathCheck']['geometryState'],'clear')
        self.assertTrue(all(row['fullSegmentChecked'] and row['result']['coverageComplete'] for row in profile['sweptVoxelQueries']))
        self.assertEqual(profile['rawWorldOccupiedCellsRetained'],sum(self.grid['cellValues']))
        self.assertEqual(before,self.grid);self.assertFalse(profile['rawOccupancyMasked'])
        self.assertFalse(profile['executionEligible']);self.assertFalse(profile['taskCompletion'])
        self.assertFalse(profile['acceptedAsCompletionEvidence']);self.assertEqual(profile['missionSuccess'],'unknown')
        self.assertEqual(profile['referenceRegion']['review']['state'],'reviewed')
        self.assertFalse(profile['referenceRegion']['homeGroundIncluded'])

    def test_publish_is_immutable_and_leaves_old_region_bytes_and_observation_age_unchanged(self):
        originals={p.name:p.read_bytes() for p in self.region_root.iterdir()}
        profile=self.build();reference=admission.publish_profile(self.workspace,profile)
        self.assertEqual(admission.publish_profile(self.workspace,profile),reference)
        self.assertEqual(admission.load_profile(self.workspace,reference['id'],reference['artifactSha256']),profile)
        self.assertEqual(reference['observedAt'],'2020-01-01T00:00:00+00:00')
        self.assertEqual(reference['validitySeconds'],60);self.assertFalse(profile['publicationRefreshesObservation'])
        self.assertFalse((admission.profile_root(self.workspace)/'latest.json').exists())
        self.assertEqual(originals,{p.name:p.read_bytes() for p in self.region_root.iterdir()})
        self.assertEqual(profile['sourceRegisteredRegionDigest'],region_digest(self.region))

    def test_endpoint_center_samples_cannot_replace_vehicle_swept_corridor(self):
        self.set_grid(lambda x,y,z:z>=.25 or (.1<x<.3 and .4<y<.8 and -3.1<z<-2.7))
        for x in (0.,.4):
            result=query_aabb(self.grid,dict(min=[x,-.01,-2.81],max=[x+.01,.01,-2.79]))
            self.assertEqual(result['status'],'free_sampled')
        with self.assertRaisesRegex(ValueError,'swept corridor'):self.build()

    def test_long_swept_aabb_catches_middle_when_both_complete_endpoint_boxes_are_free(self):
        self.set_grid(lambda x,y,z:z>=.25 or (abs(x)<.2 and abs(y)<.2 and -3.1<z<-2.7))
        a=dict(x=-2.,y=0.,z=-2.8);b=dict(x=2.,y=0.,z=-2.8)
        for endpoint in (a,b):
            bounds=admission._swept_bounds(endpoint,endpoint,self.origin,admission._ENVELOPE)
            self.assertEqual(query_aabb(self.grid,bounds)['status'],'free_sampled')
        swept=admission._swept_bounds(a,b,self.origin,admission._ENVELOPE)
        self.assertEqual(query_aabb(self.grid,swept)['status'],'blocked')
        # This is a diagnostic helper counterexample, not an arbitrary-route API.
        with self.assertRaises(TypeError):admission.build_profile(self.workspace,self.bid,self.sha,[a,b])

    def test_tracking_margin_is_not_reused_from_narrow_vertical_review(self):
        self.set_grid(lambda x,y,z:z>=.25 or (2.<x<2.25 and abs(y)<.2 and -3.1<z<-2.7))
        nominal=dict(min=[-1.5,-1.5,-4.3],max=[1.9,1.5,-1.3])
        self.assertEqual(query_aabb(self.grid,nominal)['status'],'free_sampled')
        with self.assertRaisesRegex(ValueError,'swept corridor'):self.build()

    def test_full_altitude_band_is_included_at_extended_path_corner(self):
        self.set_grid(lambda x,y,z:z>=.25 or (1.8<x<2. and abs(y)<.2 and -4.5<z<-4.25))
        nominal=dict(min=[-1.65,-1.65,-4.1],max=[2.05,1.65,-1.5])
        self.assertEqual(query_aabb(self.grid,nominal)['status'],'free_sampled')
        with self.assertRaisesRegex(ValueError,'swept corridor'):self.build()

    def test_horizontal_extension_requires_complete_grid_coverage(self):
        self.set_grid(lambda x,y,z:z>=.25,dict(min=[-3.,-3.,-4.5],max=[2.,3.,2.]))
        with self.assertRaisesRegex(ValueError,'incompletely sampled'):self.build()

    def test_nonzero_global_to_vehicle_registration_keeps_route_and_queries_local(self):
        self.origin=dict(x=10.,y=20.,z=30.)
        self.base['origin']=copy.deepcopy(self.origin)
        registration=self.grid['request']['frameRegistration']
        registration['vehicleBodyPose']=copy.deepcopy(registration['vehicleBodyPose'])
        registration['vehicleBodyPose']['pose']=copy.deepcopy(self.origin)
        self.base['homeFrame']['registration']=copy.deepcopy(registration)
        self.base['worldGrid']['request']=copy.deepcopy(self.grid['request'])
        self.base['worldGrid']['requestSha256']=admission._hash(admission._canonical(self.grid['request']))
        profile=self.build()
        self.assertEqual(profile['airborneRoute'][0],dict(x=10.,y=20.,z=27.2))
        self.assertEqual(profile['airborneRoute'][1],dict(x=10.4,y=20.,z=27.2))
        self.assertEqual(profile['completeSweptVolume']['result']['frame'],'vehicle_local_ned')
        self.assertEqual(profile['completeSweptVolume']['result']['status'],'free_sampled')
        self.assertEqual(profile['referenceRegion']['coordinateReference'],'vehicle_local_ned')

    def test_all_explicit_registered_restrictions_cover_tracking_budget(self):
        for group in ('obstacleVolumes','noEntryVolumes','unknownVolumes'):
            original=copy.deepcopy(self.region)
            self.region[group]=[dict(id='hard-restriction',min=[1.95,-.1,-3.1],max=[2.1,.1,-2.5])]
            self.write_region()
            with self.subTest(group=group),self.assertRaisesRegex(ValueError,group):self.build()
            self.region=original;self.write_region()

    def test_nonintersecting_explicit_restrictions_are_preserved(self):
        self.region['noEntryVolumes']=[dict(id='far-zone',min=[5.,5.,-3.],max=[5.5,5.5,-2.5])]
        self.write_region();profile=self.build()
        self.assertEqual(profile['referenceRegion']['noEntryVolumes'],self.region['noEntryVolumes'])
        self.assertEqual(profile['pathCheck']['geometryState'],'clear')

    def test_invalid_reference_is_rejected_before_loading(self):
        for bid,sha in (('../outside',self.sha),(self.bid,'bad'),('admission-'+'f'*31,self.sha)):
            with self.subTest(bid=bid),self.assertRaises(ValueError):admission.build_profile(self.workspace,bid,sha)
        self.loader.assert_not_called()

    def test_changed_raw_B_bytes_or_declared_cells_are_rejected(self):
        raw=(self.folder/'B.binvox').read_bytes();(self.folder/'B.binvox').write_bytes(raw+b'bad')
        with self.assertRaisesRegex(ValueError,'SHA256'):self.build()
        (self.folder/'B.binvox').write_bytes(raw);self.base['worldGrid']['cells']+=1
        with self.assertRaisesRegex(ValueError,'grid size'):self.build()

    def test_wrong_frame_registration_request_hash_or_envelope_never_compiles(self):
        original=copy.deepcopy(self.base)
        for change in ('home-frame','request-frame','registration','request-hash','envelope','permission','validity'):
            self.base=copy.deepcopy(original)
            if change=='home-frame':self.base['homeFrame']['frame']='global'
            elif change=='request-frame':
                self.base['worldGrid']['request']['frame']='vehicle_local_ned'
                self.base['worldGrid']['requestSha256']=admission._hash(admission._canonical(self.base['worldGrid']['request']))
            elif change=='registration':self.base['worldGrid']['request']['frameRegistration']['state']='unknown'
            elif change=='request-hash':self.base['worldGrid']['requestSha256']='0'*64
            elif change=='envelope':self.base['envelope']['bodyRadiusMeters']=.5
            elif change=='permission':self.base['executionEligible']=True
            else:self.base['validitySeconds']=True
            with self.subTest(change=change),self.assertRaises(ValueError):self.build()

    def test_published_forgery_is_rebuilt_even_with_new_matching_file_sha(self):
        profile=self.build();reference=admission.publish_profile(self.workspace,profile)
        path=admission.profile_root(self.workspace)/reference['id']/'profile.json'
        changed=copy.deepcopy(profile);changed['airborneRoute'][1]['x']=2.
        raw=json.dumps(changed).encode();path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError,'SHA256'):admission.load_profile(self.workspace,reference['id'],reference['artifactSha256'])
        with self.assertRaisesRegex(ValueError,'independently rebuilt'):
            admission.load_profile(self.workspace,reference['id'],hashlib.sha256(raw).hexdigest())
        with self.assertRaisesRegex(ValueError,'Immutable horizontal'):admission.publish_profile(self.workspace,profile)

    def test_client_cannot_extend_allowance_or_claim_execution_on_publish(self):
        profile=self.build()
        for field,value in (('executionEligible',True),('validitySeconds',3600),('horizontalOffsetMeters',2.)):
            changed=copy.deepcopy(profile);changed[field]=value
            with self.subTest(field=field),self.assertRaisesRegex(ValueError,'independently rebuilt'):
                admission.publish_profile(self.workspace,changed)


if __name__=='__main__':unittest.main()
