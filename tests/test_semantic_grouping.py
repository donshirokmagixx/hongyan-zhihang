"""Synthetic conservative-overlap audits, not independent image-test evidence."""
import copy
import unittest

from autms_runtime.semantic_grouping import audit_groups


def sha(number):return format(number,'064x')
def row(number,split='unassigned',role='sample',approved=False):
    return dict(rowId='row-'+str(number),source=dict(kind='synthetic',id='source-'+str(number),runId='run-'+str(number)),
        imageSha256=sha(number),originImageSha256=sha(number),routeGroup='route-'+str(number) if approved else None,
        templateFamily='template-'+str(number) if approved else None,nearDuplicateGroup='near-'+str(number) if approved else None,
        role=role,split=split,groupReview='approved' if approved else 'pending')
def manifest(rows=None):
    return dict(schemaVersion='1.0',targetSpecHash=sha(100),labelVersion='synthetic-label-v1',
        conditions=['target_identity'],rows=rows if rows is not None else [row(1),row(2),row(3)])
def observations(data):
    return [dict(rowId=value['rowId'],imageSha256=value['imageSha256'],source=copy.deepcopy(value['source']),
        sceneVersion='scene-v1',coordinateContext=dict(frame='camera_ned',contextId='scene-home-v1'),
        position=dict(x=float(index),y=0.,z=-80.)) for index,value in enumerate(data['rows'])]
def link(data,a,b,number=1,kind='conservative_visual_overlap'):
    rows={value['rowId']:value for value in data['rows']}
    return dict(linkId='link-'+str(number),kind=kind,
        a=dict(rowId='row-'+str(a),imageSha256=rows['row-'+str(a)]['imageSha256']),
        b=dict(rowId='row-'+str(b),imageSha256=rows['row-'+str(b)]['imageSha256']),
        basis=[dict(sourceRef='synthetic-visual-proof.json',sha256=sha(200))],reason='Synthetic observed-overlap basis, not identity truth.')


class SemanticGroupingTests(unittest.TestCase):
    def test_complete_inventory_preserves_all_rows_and_authority_boundaries(self):
        data=manifest();result=audit_groups(data,observations(data),[])
        self.assertEqual(result['summary']['totalRows'],3)
        self.assertEqual(result['summary']['conservativeComponents'],3)
        self.assertTrue(result['offlineOnly']);self.assertFalse(result['formalTestEligible'])
        for field in ('acceptedAsCompletionEvidence','executionEligible','groupsModified','labelsModified','partitionsModified','runtimeEvidenceProduced'):
            self.assertFalse(result[field])
        self.assertTrue(result['sourceBasisVerificationRequired'])

    def test_observation_coverage_cannot_omit_duplicate_or_add_rows(self):
        data=manifest();items=observations(data)
        for bad in (items[:-1],items+[copy.deepcopy(items[0])],items+[dict(items[0],rowId='unknown')]):
            with self.subTest(items=len(bad)),self.assertRaises(ValueError):audit_groups(data,bad,[])

    def test_exact_source_and_image_binding_is_required(self):
        data=manifest()
        for key,value in [('imageSha256',sha(999)),('source',dict(kind='synthetic',id='source-9',runId='run-9'))]:
            items=observations(data);items[0][key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):audit_groups(data,items,[])

    def test_positions_reject_nonfinite_bool_text_and_extra_fields(self):
        data=manifest()
        for value in (dict(x=float('nan'),y=0,z=0),dict(x=float('inf'),y=0,z=0),dict(x=True,y=0,z=0),
                      dict(x='1',y=0,z=0),dict(x=1,y=0,z=0,yaw=0)):
            items=observations(data);items[0]['position']=value
            with self.subTest(value=value),self.assertRaises(ValueError):audit_groups(data,items,[])

    def test_unknown_position_scene_and_context_remain_explicit(self):
        data=manifest();items=observations(data)
        items[0].update(position=None,sceneVersion=None,coordinateContext=None)
        component=next(value for value in audit_groups(data,items,[])['components'] if 'row-1' in value['rowIds'])
        self.assertFalse(component['geometryComparable']);self.assertFalse(component['formalTestEligible'])
        self.assertTrue({'position_missing','scene_version_missing','coordinate_context_missing'}<=set(component['unknownReasons']))

    def test_partial_or_untyped_coordinate_context_is_rejected(self):
        data=manifest()
        for value in ('camera_ned',dict(frame='camera_ned'),dict(frame='camera_ned',contextId=None),dict(frame='camera_ned',contextId='x',unit='m')):
            items=observations(data);items[0]['coordinateContext']=value
            with self.subTest(value=value),self.assertRaises(ValueError):audit_groups(data,items,[])

    def test_same_complete_run_is_one_hard_association_component(self):
        data=manifest();data['rows'][1]['source']['runId']=data['rows'][0]['source']['runId']
        result=audit_groups(data,observations(data),[])
        self.assertEqual(result['summary']['hardAssociationComponents'],2)
        self.assertTrue(any(value['rowIds']==['row-1','row-2'] for value in result['components']))

    def test_same_source_original_and_augmentation_ancestor_are_hard_links(self):
        for field in ('source','imageSha256','originImageSha256','augmentation'):
            data=manifest()
            if field=='source':data['rows'][1]['source']['id']=data['rows'][0]['source']['id']
            elif field=='augmentation':data['rows'][1]['originImageSha256']=data['rows'][0]['imageSha256']
            else:data['rows'][1][field]=data['rows'][0][field]
            with self.subTest(field=field):
                self.assertEqual(audit_groups(data,observations(data),[])['summary']['conservativeComponents'],2)

    def test_declared_route_template_and_near_duplicate_relations_are_preserved(self):
        for field in ('routeGroup','templateFamily','nearDuplicateGroup'):
            data=manifest();data['rows'][0][field]=data['rows'][1][field]='shared-'+field
            with self.subTest(field=field):
                self.assertEqual(audit_groups(data,observations(data),[])['summary']['hardAssociationComponents'],2)

    def test_visual_links_merge_transitively_and_exclude_reference_neighbors(self):
        data=manifest([row(1,'reference','reference'),row(2),row(3)])
        result=audit_groups(data,observations(data),[link(data,1,2),link(data,2,3,2)])
        self.assertEqual(len(result['components']),1)
        group=result['components'][0]
        self.assertTrue(group['referenceContamination']);self.assertTrue(group['excludedFromIndependentEvaluation'])
        self.assertEqual(group['referenceRowIds'],['row-1']);self.assertEqual(group['sampleRowIds'],['row-2','row-3'])
        self.assertEqual(result['summary']['referenceContaminatedSamples'],2)
        self.assertEqual(group['overlapLinkIds'],['link-1','link-2'])

    def test_visual_overlap_can_merge_unknown_or_different_coordinates_without_geometry(self):
        data=manifest();items=observations(data)
        items[1].update(sceneVersion='other-scene',coordinateContext=None,position=None)
        result=audit_groups(data,items,[link(data,1,2)])
        self.assertEqual(result['summary']['conservativeComponents'],2)
        self.assertFalse(result['links'][0]['geometryComparable']);self.assertFalse(result['links'][0]['labelAuthorityGranted'])
        self.assertFalse(result['links'][0]['basisContentVerified'])
        self.assertNotIn('distance',result['links'][0])

    def test_geometric_link_requires_same_nonempty_scene_context_and_known_positions(self):
        data=manifest()
        for changes in (dict(sceneVersion='scene-v2'),dict(sceneVersion=None),dict(coordinateContext=None),
                        dict(coordinateContext=dict(frame='camera_ned',contextId='different-home')),
                        dict(coordinateContext=dict(frame='world_enu',contextId='scene-home-v1')),dict(position=None)):
            items=observations(data);items[1].update(changes)
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                audit_groups(data,items,[link(data,1,2,kind='geometric_overlap')])

    def test_comparable_geometric_link_remains_only_a_conservative_merge(self):
        data=manifest();result=audit_groups(data,observations(data),[link(data,1,2,kind='geometric_overlap')])
        self.assertTrue(result['links'][0]['geometryComparable'])
        self.assertFalse(result['formalTestEligible']);self.assertFalse(result['links'][0]['basisContentVerified'])

    def test_link_endpoints_need_exact_hash_known_rows_and_no_self_link(self):
        data=manifest()
        for mode in ('hash','row','self'):
            value=link(data,1,2)
            if mode=='hash':value['b']['imageSha256']=sha(900)
            elif mode=='row':value['b']['rowId']='unknown'
            else:value['b']=copy.deepcopy(value['a'])
            with self.subTest(mode=mode),self.assertRaises(ValueError):audit_groups(data,observations(data),[value])

    def test_link_basis_is_required_version_bound_and_not_a_free_form_authority(self):
        data=manifest()
        for basis in ([],[dict(sourceRef='proof',sha256='invalid')],[dict(sourceRef='proof',sha256=sha(200),approved=True)],
                      [dict(sourceRef='proof',sha256=sha(200)),dict(sourceRef='proof',sha256=sha(200))]):
            value=link(data,1,2);value['basis']=basis
            with self.subTest(basis=basis),self.assertRaises(ValueError):audit_groups(data,observations(data),[value])
        a=link(data,1,2);b=link(data,2,3,2);b['basis'][0]['sha256']=sha(201)
        with self.assertRaises(ValueError):audit_groups(data,observations(data),[a,b])

    def test_duplicate_ids_and_reversed_duplicate_links_are_rejected(self):
        data=manifest();a=link(data,1,2)
        same_id=link(data,2,3)
        reverse=link(data,2,1,2)
        for value in (same_id,reverse):
            with self.subTest(value=value),self.assertRaises(ValueError):audit_groups(data,observations(data),[a,value])

    def test_new_overlap_reports_split_and_reference_contamination_without_mutating_rows(self):
        data=manifest([row(1,'reference','reference',True),row(2,'train',approved=True),row(3,'test',approved=True)])
        before=copy.deepcopy(data)
        result=audit_groups(data,observations(data),[link(data,1,2),link(data,2,3,2)])
        group=result['components'][0]
        self.assertTrue(group['crossSplitLeakage']);self.assertTrue(group['referencePartitionLeakage'])
        self.assertEqual(group['declaredPartitions'],['test','train']);self.assertEqual(group['splitCounts']['test'],1)
        self.assertEqual(data,before);self.assertFalse(result['partitionsModified'])

    def test_even_declared_complete_test_groups_have_no_automatic_formal_admission(self):
        data=manifest([row(1,'test',approved=True),row(2,'test',approved=True)])
        result=audit_groups(data,observations(data),[])
        self.assertTrue(all(group['declaredGroupReviewComplete'] for group in result['components']))
        self.assertTrue(all(not group['formalTestEligible'] for group in result['components']))
        self.assertEqual(result['summary']['declaredTestRows'],2);self.assertEqual(result['summary']['formalTestEligibleRows'],0)

    def test_far_separation_does_not_claim_independence(self):
        data=manifest();items=observations(data);items[1]['position']['x']=1e7
        result=audit_groups(data,items,[])
        self.assertFalse(result['formalTestEligible'])
        self.assertTrue(all('independent_test_approval_not_provided' in group['unknownReasons'] for group in result['components']))

    def test_inputs_are_immutable_and_reordering_is_deterministic(self):
        data=manifest();items=observations(data);links=[link(data,1,2),link(data,2,3,2)]
        before=copy.deepcopy((data,items,links));result=audit_groups(data,items,links)
        reversed_manifest=copy.deepcopy(data);reversed_manifest['rows'].reverse()
        self.assertEqual(result,audit_groups(reversed_manifest,list(reversed(items)),list(reversed(links))))
        self.assertEqual((data,items,links),before)
        self.assertEqual(result['manifestHash'],result['partitionHash'])

    def test_empty_inventory_is_an_empty_diagnostic_not_a_formal_test(self):
        result=audit_groups(manifest([]),[],[])
        self.assertEqual(result['summary']['totalRows'],0);self.assertEqual(result['components'],[])
        self.assertFalse(result['formalTestEligible'])

    def test_unknown_fields_and_link_kinds_cannot_add_labels_or_splits(self):
        data=manifest()
        for field in ('label','split','approved','formalTestEligible'):
            value=link(data,1,2);value[field]=True
            with self.subTest(field=field),self.assertRaises(ValueError):audit_groups(data,observations(data),[value])
        value=link(data,1,2);value['kind']='independent_by_distance'
        with self.assertRaises(ValueError):audit_groups(data,observations(data),[value])


if __name__=='__main__':unittest.main()
