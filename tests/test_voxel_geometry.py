"""Synthetic collision snapshots only; no RPC, flights, or scene writes."""
import copy
import json
import unittest

from autms_runtime.voxel_geometry import decode_binvox,grid_summary,query_aabb,request_from_bounds,validate_request


def request(registration=None):
    return dict(schemaVersion='1.0',frame='airsim_global_ned',centerGlobalNed=dict(x=10.,y=20.,z=30.),
        sizeMeters=dict(x=1,y=2,z=3),resolutionMeters=.5,
        frameRegistration=registration or dict(state='unknown'))


def artifact(values,dimensions=(2,6,4),translate='999 888 777',scale='123'):
    data=bytearray()
    for value in values: data.extend((value,1))
    return ('#binvox 1\ndim %d %d %d\ntranslate %s\nscale %s\ndata\n'%(
        *dimensions,translate,scale)).encode()+bytes(data)


def pose(x,y,z):
    return dict(pose=dict(x=x,y=y,z=z),orientation=dict(w=1.,x=0.,y=0.,z=0.))


def registration():
    return dict(state='verified',method='paired_vehicle_actor_pose',actorName='SimpleFlight',
        sameActorConfirmed=True,stationaryVerified=True,globalBodyPose=pose(100,200,300),
        vehicleBodyPose=pose(0,0,1.6),evidenceRefs=['diagnostic:paired-static-readback'])


class VoxelGeometryTests(unittest.TestCase):
    def setUp(self):
        self.values=[0]*48
        # Native i=1,k=0,j=2 -> linear index 25 -> global (10,20,31.5).
        self.values[25]=1
        self.grid=decode_binvox(artifact(self.values),request())

    def global_query(self,low,high):
        return query_aabb(self.grid,dict(id='candidate',min=low,max=high),'airsim_global_ned')

    def test_non_cubic_storage_order_and_reversed_z(self):
        self.assertEqual(self.grid['dimensions'],dict(x=2,y=4,z=6))
        self.assertEqual(self.global_query([9.9,19.9,31.4],[10.1,20.1,31.6])['status'],'blocked')
        self.assertEqual(self.global_query([9.9,19.9,28.9],[10.1,20.1,29.1])['status'],'free_sampled')

    def test_native_half_cell_coverage_and_ignored_header_transform(self):
        self.assertEqual(self.grid['coverageGlobalNed'],dict(min=[9.25,18.75,28.75],max=[10.25,20.75,31.75]))
        self.assertTrue(self.grid['headerTransformIgnored'])
        self.assertEqual(self.grid['occupiedCellCount'],1)

    def test_request_builder_compensates_half_cell_shift_and_covers_bounds(self):
        bounds=dict(min=[-3.,-2.,-4.],max=[3.,2.,2.])
        req=request_from_bounds(bounds,.25)
        self.assertEqual(req['centerGlobalNed'],dict(x=.125,y=.125,z=-1.125))
        self.assertEqual(req['sizeMeters'],dict(x=6,y=4,z=6))
        self.assertEqual(req['requestedBoundsGlobalNed'],bounds)
        self.assertEqual(req['frameRegistration']['state'],'unknown')

    def test_odd_lattice_is_centered_and_mixed_axis_parity_is_preserved(self):
        bounds=dict(min=[-.5,-1.,-1.5],max=[.5,1.,1.5])
        req=request_from_bounds(bounds,.2)
        self.assertEqual(req['centerGlobalNed'],dict(x=0.,y=.1,z=0.))
        # nx=5 (odd), ny=10 (even), nz=15 (odd). Last native cell is
        # i=4,j=9,k=14 -> global (.4,.9,-1.4), not (.3,.9,-1.3).
        values=[0]*750;values[749]=1
        grid=decode_binvox(artifact(values,dimensions=(5,15,10)),req)
        self.assertEqual(grid['coverageGlobalNed'],bounds)
        result=query_aabb(grid,dict(min=[.39,.89,-1.41],max=[.41,.91,-1.39]),'airsim_global_ned')
        self.assertEqual(result['status'],'blocked')
        result=query_aabb(grid,dict(min=[.39,.89,1.39],max=[.41,.91,1.41]),'airsim_global_ned')
        self.assertEqual(result['status'],'free_sampled')

    def test_all_odd_dimensions_have_no_half_cell_translation(self):
        req=request_from_bounds(dict(min=[-.5,-.5,-.5],max=[.5,.5,.5]),.2)
        self.assertEqual(req['centerGlobalNed'],dict(x=0.,y=0.,z=0.))
        grid=decode_binvox(artifact([0]*125,dimensions=(5,5,5)),req)
        self.assertEqual(grid['coverageGlobalNed'],dict(min=[-.5,-.5,-.5],max=[.5,.5,.5]))

    def test_unknown_registration_prevents_local_space_claim(self):
        result=query_aabb(self.grid,dict(id='local',min=[9.9,19.9,31.4],max=[10.1,20.1,31.6]))
        self.assertEqual(result['status'],'unknown')
        self.assertFalse(result['coverageComplete'])
        self.assertEqual(result['intersectingCellCount'],0)

    def test_identified_pose_pair_derives_translation_without_assumed_zero_origin(self):
        grid=decode_binvox(artifact(self.values),request(registration()))
        self.assertEqual(grid['globalToVehicleNedTranslation'],[-100.,-200.,-298.4])
        result=query_aabb(grid,dict(id='local',min=[-90.1,-180.1,-267.],max=[-89.9,-179.9,-266.8]))
        self.assertEqual(result['status'],'blocked')
        self.assertTrue(result['coverageComplete'])

    def test_verified_registration_requires_identity_evidence_and_same_axes(self):
        for field,value in [('actorName',''),('sameActorConfirmed',False),('stationaryVerified',False),
                            ('evidenceRefs',[]),('method','assumed_zero_origin')]:
            with self.subTest(field=field):
                reg=registration();reg[field]=value
                with self.assertRaises(ValueError): decode_binvox(artifact(self.values),request(reg))
        reg=registration();reg['vehicleBodyPose']['orientation']=dict(w=0.,x=0.,y=0.,z=1.)
        with self.assertRaises(ValueError): decode_binvox(artifact(self.values),request(reg))

    def test_closed_boundary_touching_occupied_neighbour_is_blocked(self):
        self.assertEqual(self.global_query([9.3,19.8,31.3],[9.75,20.2,31.7])['status'],'blocked')
        self.assertEqual(self.global_query([9.3,19.8,31.3],[9.74,20.2,31.7])['status'],'free_sampled')

    def test_partial_free_coverage_is_unknown_but_known_collision_remains_blocked(self):
        result=self.global_query([9.,19.8,31.3],[9.5,20.2,31.7])
        self.assertEqual(result['status'],'unknown');self.assertFalse(result['coverageComplete'])
        result=self.global_query([10.,19.8,31.3],[10.5,20.2,31.7])
        self.assertEqual(result['status'],'blocked');self.assertFalse(result['coverageComplete'])

    def test_disjoint_query_has_no_inspected_cells(self):
        result=self.global_query([100,200,300],[101,201,301])
        self.assertEqual(result['status'],'unknown');self.assertEqual(result['intersectingCellCount'],0)

    def test_full_free_grid_never_authorizes_execution_or_completion(self):
        grid=decode_binvox(artifact([0]*48),request())
        result=query_aabb(grid,dict(id='all',**grid['coverageGlobalNed']),'airsim_global_ned')
        self.assertEqual(result['status'],'free_sampled')
        self.assertEqual(result['intersectingCellCount'],48)
        self.assertFalse(result['executionEligible']);self.assertFalse(result['acceptedAsCompletionEvidence'])

    def test_rle_zero_runs_from_native_255_boundary_are_accepted(self):
        raw=artifact([0]*48)
        header=raw[:raw.index(b'data\n')+5]
        grid=decode_binvox(header+bytes([0,0,0,47,1,1,1,0]),request())
        self.assertEqual(grid['occupiedCellCount'],1)

    def test_rle_partial_excess_odd_and_invalid_values_rejected(self):
        raw=artifact([0]*48);header=raw[:raw.index(b'data\n')+5]
        for payload in (b'',bytes([0,47]),bytes([0,49]),bytes([2,48]),bytes([0,48,0])):
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError): decode_binvox(header+payload,request())

    def test_dimensions_must_match_request_x_z_y_order(self):
        for dimensions in ((2,4,6),(3,6,4),(2,6,5)):
            with self.subTest(dimensions=dimensions):
                with self.assertRaises(ValueError): decode_binvox(artifact(self.values,dimensions),request())

    def test_duplicate_invalid_or_nonfinite_header_rejected(self):
        raw=artifact(self.values)
        for broken in (raw.replace(b'dim 2',b'dim nan'),raw.replace(b'data\n',b'scale 1\ndata\n'),
                       raw.replace(b'999 888 777',b'nan 888 777'),raw.replace(b'scale 123',b'scale 0'),
                       raw.replace(b'#binvox 1',b'#binvox 2')):
            with self.subTest(broken=broken[:100]):
                with self.assertRaises(ValueError): decode_binvox(broken,request())

    def test_finite_dimensions_resource_bound_and_truncation_guard(self):
        for change in (dict(resolutionMeters=.3),dict(resolutionMeters=False),
                       dict(sizeMeters=dict(x=True,y=2,z=3)),dict(sizeMeters=dict(x=64,y=64,z=64),resolutionMeters=.01),
                       dict(centerGlobalNed=dict(x=float('nan'),y=0,z=0)),dict(frame='airsim_ned')):
            with self.subTest(change=change):
                req=request();req.update(change)
                with self.assertRaises(ValueError): validate_request(req)

    def test_invalid_candidate_or_ambiguous_frame_rejected(self):
        for bounds in (dict(min=[0,0,0],max=[0,1,1]),dict(min=[0,0],max=[1,1,1]),
                       dict(min=[0,0,0],max=[1,float('inf'),1])):
            with self.subTest(bounds=bounds):
                with self.assertRaises(ValueError): query_aabb(self.grid,bounds,'airsim_global_ned')
        with self.assertRaises(ValueError): query_aabb(self.grid,dict(min=[0,0,0],max=[1,1,1]),'airsim_ned')

    def test_summary_is_json_serializable_without_payload_and_inputs_are_not_mutated(self):
        req=request();before=copy.deepcopy(req)
        grid=decode_binvox(artifact(self.values),req)
        summary=grid_summary(grid)
        self.assertNotIn('cellValues',summary);self.assertEqual(summary['cellCount'],48)
        json.dumps(summary,allow_nan=False)
        summary['request']['centerGlobalNed']['x']=99
        self.assertEqual(grid['request']['centerGlobalNed']['x'],10.)
        self.assertEqual(req,before)


if __name__=='__main__': unittest.main()
