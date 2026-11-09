"""Synthetic import boundaries; fixtures are not human image annotations."""
import copy
import unittest

from autms_runtime.semantic_dataset import _digest
from autms_runtime.semantic_review import build_review_version


NOW = '2026-11-06T12:00:00+08:00'
CONDITIONS = ['target_identity', 'required_region', 'image_quality']


class SemanticReviewTests(unittest.TestCase):
    def setUp(self):
        self.spec = dict(schemaVersion='1.0', targetId='poi_construction_intersection_01',
            targetVersion='synthetic-v1', scope='single_image_evidence_sufficiency_only',
            conditions=list(CONDITIONS), conditionDefinitions={key: 'Synthetic prior definition' for key in CONDITIONS},
            taskLevelConditionsNotInImageClassifier=['relation_support', 'capture_freshness', 'task_constraints'],
            confirmationSource='synthetic-parent-confirmation.json', confirmationScope='identity only',
            referenceIds=['row-1'], status='offline_review_specification', offlineOnly=True,
            acceptedAsCompletionEvidence=False)
        self.manifest = dict(schemaVersion='1.0', targetSpecHash=_digest(self.spec), labelVersion='labels-v1',
            conditions=list(CONDITIONS), rows=[dict(rowId='row-'+str(number),
                source=dict(kind='synthetic_fixture', id='source-'+str(number), runId='run-'+str(number)),
                routeGroup=None, templateFamily=None, nearDuplicateGroup=None,
                imageSha256=format(number, '064x'), originImageSha256=format(number, '064x'),
                role='reference' if number == 1 else 'sample', split='reference' if number == 1 else 'unassigned',
                groupReview='pending') for number in (1, 2)])
        self.labels = [dict(labelId='label-'+str(number)+'-'+condition, rowId='row-'+str(number),
            imageSha256=format(number, '064x'), targetSpecHash=self.manifest['targetSpecHash'], labelVersion='labels-v1',
            condition=condition, verdict='unknown', reviewStatus='pending', reviewerKind='human', reviewerId=None,
            reviewedAt=None, evidenceSufficient=False) for number in (1, 2) for condition in CONDITIONS]
        self.criterion = dict(schemaVersion='1.0', criterionVersion='construction-region-v1',
            targetId=self.spec['targetId'], definition='道路汇合核心、最近斑马线及相邻路缘结构清楚可辨',
            authority='user_confirmed', confirmedAt='2026-11-06', scope='required_region_only')
        self.dimensions = {key: dict(width=160, height=120) for key in ('row-1', 'row-2')}
        self.parent = 'a'*64
        self.payload = dict(schemaVersion='1.0', requestId='review-'+'1'*32,
            parentPackageSha256=self.parent, parentTargetSpecHash=self.manifest['targetSpecHash'],
            criterionSha256=_digest(self.criterion), mode='draft',
            reviewer=dict(kind='assistant', id='synthetic-assistant', reviewedAt=NOW), reviewAcknowledged=False,
            annotations=[dict(rowId='row-1', imageSha256=format(1, '064x'), condition='required_region',
                verdict='satisfied', reason='Synthetic candidate region, requiring human review.',
                evidenceSufficient=True, roi=[10, 5, 80, 90])])

    def build(self, **changes):
        args = dict(manifest=self.manifest, labels=self.labels, target_spec=self.spec,
            dimensions=self.dimensions, payload=self.payload, parent_package_sha256=self.parent,
            criterion=self.criterion, now=NOW)
        args.update(changes)
        return build_review_version(**args)

    def human(self):
        self.payload.update(mode='human_review', reviewer=dict(kind='human', id='synthetic-human', reviewedAt=NOW),
            reviewAcknowledged=True)

    def test_assistant_draft_stays_pending_and_preserves_full_reason_and_roi(self):
        result = self.build()
        self.assertTrue(all(label['reviewStatus'] == 'pending' for label in result['labels']))
        self.assertTrue(all(item['state'] == 'unknown' for item in result['label_audit']['labels']))
        self.assertEqual(result['review_record']['payload'], self.payload)
        self.assertEqual(result['review_record']['payloadSha256'], _digest(self.payload))
        self.assertFalse(result['review_record']['runtimeEvidenceProduced'])

    def test_explicit_human_submission_approves_only_the_submitted_condition(self):
        self.human(); result = self.build()
        approved = [label for label in result['labels'] if label['reviewStatus'] == 'approved']
        self.assertEqual(len(approved), 1)
        self.assertEqual((approved[0]['rowId'], approved[0]['condition']), ('row-1', 'required_region'))
        self.assertEqual(approved[0]['reviewerKind'], 'human')
        self.assertEqual(approved[0]['reviewerId'], 'synthetic-human')

    def test_new_spec_records_confirmed_criterion_without_approving_reference_images(self):
        result = self.build()
        spec = result['target_spec']
        self.assertEqual(spec['targetVersion'], 'synthetic-v1.region1')
        self.assertEqual(spec['regionCriterion'], self.criterion)
        self.assertEqual(spec['conditionDefinitions']['required_region'], self.criterion['definition'])
        self.assertEqual(result['manifest']['targetSpecHash'], _digest(spec))
        self.assertTrue(all(label['reviewStatus'] == 'pending' for label in result['labels']))

    def test_parent_approvals_and_conflicts_are_not_silently_reapproved_under_new_spec(self):
        for status in ('approved', 'conflict'):
            self.labels[0].update(reviewStatus=status, verdict='satisfied', reviewerId='prior-human',
                reviewedAt=NOW, evidenceSufficient=True)
            with self.subTest(status=status):
                result = self.build()
                inherited = next(label for label in result['labels'] if label['labelId'] == self.labels[0]['labelId'])
                self.assertEqual(inherited['reviewStatus'], 'pending')
                self.assertIsNone(inherited['reviewerId']); self.assertIsNone(inherited['reviewedAt'])
                self.assertFalse(inherited['evidenceSufficient'])
                self.assertFalse(result['review_record']['inheritedApprovalRetained'])

    def test_all_label_bindings_migrate_but_grouping_roles_and_partitions_are_unchanged(self):
        result = self.build()
        self.assertEqual(result['manifest']['rows'], self.manifest['rows'])
        self.assertEqual(result['manifest']['conditions'], self.manifest['conditions'])
        self.assertFalse(result['review_record']['groupsAndPartitionsChanged'])
        self.assertEqual(result['manifest']['labelVersion'], 'p21-review-'+_digest(self.payload)[:16])
        self.assertTrue(all(label['labelVersion'] == result['manifest']['labelVersion'] and
            label['targetSpecHash'] == result['manifest']['targetSpecHash'] for label in result['labels']))

    def test_draft_cannot_claim_human_reviewer_or_acknowledgment(self):
        for kind, acknowledged in (('human', False), ('assistant', True), ('human', True)):
            payload = copy.deepcopy(self.payload); payload['reviewer']['kind'] = kind
            payload['reviewAcknowledged'] = acknowledged
            with self.subTest(kind=kind, ack=acknowledged), self.assertRaises(ValueError):
                self.build(payload=payload)

    def test_human_mode_requires_identity_time_kind_and_explicit_boolean_ack(self):
        self.human()
        for field, value in (('kind', 'assistant'), ('id', None), ('id', ' '), ('reviewedAt', None),
                             ('reviewAcknowledged', False), ('reviewAcknowledged', 1)):
            payload = copy.deepcopy(self.payload)
            if field == 'reviewAcknowledged':
                payload[field] = value
            else:
                payload['reviewer'][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                self.build(payload=payload)

    def test_review_now_and_reviewer_times_require_aware_nonfuture_iso(self):
        for value in ('2026-11-06T12:00:00', 'not-a-time', '2026-11-07T12:00:00+08:00'):
            payload = copy.deepcopy(self.payload); payload['reviewer']['reviewedAt'] = value
            with self.subTest(time=value), self.assertRaises(ValueError):
                self.build(payload=payload)
        with self.assertRaises(ValueError):
            self.build(now='2026-11-06T12:00:00')

    def test_human_binary_labels_require_sufficient_evidence(self):
        self.human()
        for verdict in ('satisfied', 'violated'):
            self.payload['annotations'][0].update(verdict=verdict, evidenceSufficient=False)
            with self.subTest(verdict=verdict), self.assertRaises(ValueError):
                self.build()

    def test_human_unknown_remains_unknown_and_can_omit_roi(self):
        self.human(); self.payload['annotations'][0].update(verdict='unknown', evidenceSufficient=False, roi=None)
        result = self.build()
        self.assertEqual(sum(label['reviewStatus'] == 'approved' for label in result['labels']), 1)
        self.assertTrue(all(label['state'] == 'unknown' for label in result['label_audit']['labels']))

    def test_positive_human_region_requires_roi_and_known_original_dimensions(self):
        self.human(); self.payload['annotations'][0]['roi'] = None
        with self.assertRaises(ValueError):
            self.build()
        self.payload['annotations'][0]['roi'] = [0, 0, 160, 120]
        self.assertEqual(self.build()['label_audit']['labels'][1]['state'], 'satisfied')
        with self.assertRaises(ValueError):
            self.build(dimensions={})

    def test_roi_rejects_out_of_bounds_empty_float_bool_and_normalized_values(self):
        for roi in ([-1, 0, 10, 10], [0, 0, 161, 120], [159, 0, 2, 1], [0, 0, 1, 121],
                    [0, 0, 0, 1], [0, 0, 1, -1], [0., 0, 1, 1], [True, 0, 1, 1],
                    [0, 0, .5, .5], [0, 0, 10], {'x': 0}):
            self.payload['annotations'][0]['roi'] = roi
            with self.subTest(roi=roi), self.assertRaises(ValueError):
                self.build()

    def test_image_dimensions_are_strict_and_cannot_name_other_rows(self):
        for dimensions in ({'unknown': dict(width=160, height=120)},
            {'row-1': dict(width=True, height=120)}, {'row-1': dict(width=0, height=120)},
            {'row-1': dict(width=160, height=120, scale=2)}):
            with self.subTest(dimensions=dimensions), self.assertRaises(ValueError):
                self.build(dimensions=dimensions)

    def test_annotation_source_row_and_original_hash_are_exact(self):
        for field, value in (('rowId', 'unknown'), ('imageSha256', 'b'*64), ('imageSha256', 'not-a-hash')):
            payload = copy.deepcopy(self.payload); payload['annotations'][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.build(payload=payload)

    def test_parent_package_target_and_criterion_binding_are_exact(self):
        for field in ('parentPackageSha256', 'parentTargetSpecHash', 'criterionSha256'):
            payload = copy.deepcopy(self.payload); payload[field] = 'c'*64
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.build(payload=payload)
        target = copy.deepcopy(self.spec); target['targetVersion'] = 'tampered'
        with self.assertRaises(ValueError):
            self.build(target_spec=target)

    def test_criterion_must_be_user_confirmed_for_same_target_scope_and_date(self):
        for field, value in (('authority', 'assistant'), ('targetId', 'other-target'), ('scope', 'all_conditions'),
                             ('confirmedAt', '2026-11-07'), ('confirmedAt', '2026-02-31'), ('definition', ' ')):
            criterion = copy.deepcopy(self.criterion); criterion[field] = value
            payload = copy.deepcopy(self.payload); payload['criterionSha256'] = _digest(criterion)
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.build(criterion=criterion, payload=payload)

    def test_duplicate_unknown_and_task_level_conditions_are_rejected(self):
        payload = copy.deepcopy(self.payload); payload['annotations'].append(copy.deepcopy(payload['annotations'][0]))
        with self.assertRaises(ValueError):
            self.build(payload=payload)
        for condition in ('task_constraints', 'capture_freshness', 'not-a-condition'):
            payload = copy.deepcopy(self.payload); payload['annotations'][0]['condition'] = condition
            with self.subTest(condition=condition), self.assertRaises(ValueError):
                self.build(payload=payload)

    def test_extra_fields_cannot_inject_approval_grouping_thresholds_or_actions(self):
        for field in ('reviewStatus', 'split', 'groupReview', 'thresholds', 'actions', 'acceptedAsCompletionEvidence'):
            for location in ('payload', 'annotation'):
                payload = copy.deepcopy(self.payload)
                destination = payload if location == 'payload' else payload['annotations'][0]
                destination[field] = 'approved'
                with self.subTest(field=field, location=location), self.assertRaises(ValueError):
                    self.build(payload=payload)

    def test_reason_is_required_preserved_and_bounded(self):
        for value in ('', '  ', None, 'x'*2001):
            payload = copy.deepcopy(self.payload); payload['annotations'][0]['reason'] = value
            with self.subTest(reason=value), self.assertRaises(ValueError):
                self.build(payload=payload)
        payload = copy.deepcopy(self.payload); del payload['annotations'][0]['reason']
        with self.assertRaises(ValueError):
            self.build(payload=payload)

    def test_request_schema_and_annotations_are_bounded(self):
        for field, value in (('schemaVersion', '2.0'), ('requestId', 'other-request'), ('mode', 'auto_approve')):
            payload = copy.deepcopy(self.payload); payload[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.build(payload=payload)
        payload = copy.deepcopy(self.payload); payload['annotations'] *= 12289
        with self.assertRaises(ValueError):
            self.build(payload=payload)

    def test_empty_annotations_rejected_and_missing_prior_label_can_be_created(self):
        payload = copy.deepcopy(self.payload); payload['annotations'] = []
        with self.assertRaises(ValueError):
            self.build(payload=payload)
        result = self.build(labels=[])
        self.assertEqual(len(result['labels']), 1)
        self.assertEqual(result['labels'][0]['reviewStatus'], 'pending')

    def test_pure_deterministic_output_and_all_authority_flags_remain_offline(self):
        before = copy.deepcopy((self.manifest, self.labels, self.spec, self.dimensions, self.payload, self.criterion))
        result = self.build()
        self.assertEqual(result, self.build())
        self.assertEqual(result, self.build(now='2026-11-08T12:00:00+08:00'))
        self.assertEqual((self.manifest, self.labels, self.spec, self.dimensions, self.payload, self.criterion), before)
        for item in (result, result['target_spec'], result['review_record'], result['partition_audit'], result['label_audit']):
            self.assertTrue(item['offlineOnly']); self.assertFalse(item['acceptedAsCompletionEvidence'])


if __name__ == '__main__':
    unittest.main()
