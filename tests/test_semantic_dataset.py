"""Synthetic offline protocol tests, not image truth or flight validation."""
import copy
import unittest

from autms_runtime.semantic_dataset import (validate_manifest, review_labels,
    freeze_calibration, evaluate_scores)


def digest(number):
    return format(number, '064x')


def row(number, split='unassigned', role='sample'):
    return dict(rowId='row-'+str(number), source=dict(kind='synthetic_fixture',
        id='source-'+str(number), runId='run-'+str(number)),
        routeGroup='route-'+str(number), templateFamily='template-'+str(number),
        nearDuplicateGroup='near-'+str(number), imageSha256=digest(number),
        originImageSha256=digest(number), role=role, split=split, groupReview='approved')


def manifest(rows=None):
    return dict(schemaVersion='1.0', targetSpecHash=digest(100), labelVersion='label-v1',
        conditions=['identity'], rows=rows if rows is not None else [
            row(1, 'calibration'), row(2, 'calibration'), row(3, 'test'),
            row(4, 'test'), row(5, 'reference', 'reference')])


def label(number, verdict='satisfied', **changes):
    value = dict(labelId='label-'+str(number), rowId='row-'+str(number),
        imageSha256=digest(number), targetSpecHash=digest(100), labelVersion='label-v1',
        condition='identity', verdict=verdict, reviewStatus='approved', reviewerKind='human',
        reviewerId='synthetic-reviewer', reviewedAt='2026-11-06T00:00:00+00:00', evidenceSufficient=True)
    value.update(changes)
    return value


def scores(data, values, version='synthetic-scores-v1'):
    checked = validate_manifest(data)
    return dict(schemaVersion='1.0', scoreVersion=version, targetSpecHash=data['targetSpecHash'],
        referenceHash=checked['referenceHash'], partitionHash=checked['partitionHash'],
        rows=[dict(rowId='row-'+str(number), condition='identity', score=value)
              for number, value in values])


THRESHOLDS = dict(negative=.2, positive=.8)


class SemanticDatasetTests(unittest.TestCase):
    def frozen(self, data=None):
        data = data or manifest()
        return freeze_calibration(data, [label(1), label(2, 'violated')],
            scores(data, [(1, .9), (2, .1)]), THRESHOLDS)

    def test_each_shared_provenance_relationship_prevents_cross_split_leakage(self):
        for field in ('source', 'run', 'routeGroup', 'templateFamily', 'nearDuplicateGroup',
                      'imageSha256', 'originImageSha256', 'augmentation_origin'):
            a = row(1, 'train'); b = row(2, 'test')
            if field == 'source':
                b['source']['id'] = a['source']['id']
            elif field == 'run':
                b['source']['runId'] = a['source']['runId']
            elif field == 'augmentation_origin':
                b['originImageSha256'] = a['imageSha256']
            else:
                b[field] = a[field]
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_manifest(manifest([a, b]))

    def test_leakage_components_are_transitive_and_order_independent(self):
        a = row(1); b = row(2); c = row(3)
        b['routeGroup'] = a['routeGroup']; c['nearDuplicateGroup'] = b['nearDuplicateGroup']
        first = validate_manifest(manifest([a, b, c]))
        second = validate_manifest(manifest([c, a, b]))
        self.assertEqual(first, second)
        self.assertEqual(first['components'][0]['rowIds'], ['row-1', 'row-2', 'row-3'])
        self.assertEqual(len(first['components']), 1)

    def test_pending_or_incomplete_member_blocks_its_entire_assigned_component(self):
        for field in ('groupReview', 'source', 'routeGroup', 'templateFamily', 'nearDuplicateGroup',
                      'imageSha256', 'originImageSha256'):
            assigned = row(1, 'train'); pending = row(2)
            pending['routeGroup'] = assigned['routeGroup']
            if field == 'groupReview':
                pending[field] = 'pending'
            elif field == 'source':
                pending['source']['runId'] = None
            else:
                pending[field] = None
            # Retain a second linkage when the missing field is routeGroup.
            pending['nearDuplicateGroup'] = assigned['nearDuplicateGroup'] if field == 'routeGroup' else pending['nearDuplicateGroup']
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_manifest(manifest([assigned, pending]))

    def test_incomplete_inventory_is_allowed_only_unassigned(self):
        item = row(1); item['source']['runId'] = None; item['imageSha256'] = None
        result = validate_manifest(manifest([item]))
        self.assertFalse(result['components'][0]['reviewComplete'])
        self.assertEqual(result['manifest']['rows'][0]['split'], 'unassigned')

    def test_reference_and_related_components_do_not_enter_calibration_or_test(self):
        for partition in ('calibration', 'test'):
            reference = row(1, 'reference', 'reference'); sample = row(2, partition)
            sample['templateFamily'] = reference['templateFamily']
            with self.subTest(partition=partition), self.assertRaises(ValueError):
                validate_manifest(manifest([reference, sample]))
        bad = row(1, 'train', 'reference')
        with self.assertRaises(ValueError):
            validate_manifest(manifest([bad]))

    def test_strict_manifest_rejects_duplicate_rows_unknown_fields_and_invalid_hash(self):
        base = manifest()
        for change in ('duplicate', 'extra-field', 'hash', 'split', 'source-field'):
            value = copy.deepcopy(base)
            if change == 'duplicate':
                value['rows'].append(copy.deepcopy(value['rows'][0]))
            elif change == 'extra-field':
                value['rows'][0]['truth'] = True
            elif change == 'hash':
                value['rows'][0]['imageSha256'] = 'not-a-digest'
            elif change == 'split':
                value['rows'][0]['split'] = 'validation'
            else:
                value['rows'][0]['source']['hiddenTruth'] = True
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_manifest(value)

    def test_only_sufficient_authoritative_review_becomes_binary_truth(self):
        for change in (dict(reviewStatus='pending'), dict(reviewerKind='assistant'),
                       dict(reviewerId=None), dict(reviewedAt=None),
                       dict(evidenceSufficient=False), dict(verdict='unknown')):
            with self.subTest(change=change):
                value = review_labels(manifest(), [label(1, **change)])
                self.assertTrue(all(item['state'] == 'unknown' for item in value['labels']))
        result = review_labels(manifest(), [label(1), label(2, 'violated')])
        self.assertEqual([item['state'] for item in result['labels']][:2], ['satisfied', 'violated'])

    def test_conflicting_review_or_opposite_labels_remain_unknown(self):
        opposite = label(1, 'violated', labelId='other-review')
        explicit = label(1, reviewStatus='conflict', labelId='conflict-review')
        for other in (opposite, explicit):
            with self.subTest(other=other):
                result = review_labels(manifest(), [label(1), other])
                self.assertEqual(result['labels'][0]['state'], 'unknown')
                self.assertIn('review_conflict', result['labels'][0]['reasons'])

    def test_label_hash_target_version_and_time_cannot_be_silently_rebound(self):
        for change in (dict(imageSha256=digest(777)), dict(targetSpecHash=digest(778)),
                       dict(labelVersion='other'), dict(condition='unregistered'),
                       dict(reviewedAt='2026-11-06T00:00:00')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                review_labels(manifest(), [label(1, **change)])
        with self.assertRaises(ValueError):
            review_labels(manifest(), [label(1), label(1)])

    def test_frozen_thresholds_are_offline_diagnostic_only(self):
        result = self.frozen()
        self.assertEqual(result['status'], 'frozen')
        self.assertEqual(result['calibrationMetrics']['totalGroups'], 2)
        self.assertTrue(result['offlineOnly']); self.assertTrue(result['diagnosticOnly'])
        self.assertFalse(result['acceptedAsCompletionEvidence'])

    def test_calibration_never_reads_test_scores_or_test_labels(self):
        data = manifest()
        for labels_, scores_ in (
            ([label(1), label(2, 'violated')], scores(data, [(1, .9), (3, .1)])),
            ([label(1), label(3, 'violated')], scores(data, [(1, .9), (2, .1)]))):
            with self.subTest(labels=labels_), self.assertRaises(ValueError):
                freeze_calibration(data, labels_, scores_, THRESHOLDS)

    def test_insufficient_classes_scores_or_independent_groups_block_calibration(self):
        data = manifest()
        cases = [([label(1)], scores(data, [(1, .9)])),
                 ([label(1), label(2, 'violated')], scores(data, [(1, .9), (2, None)])),
                 ([], scores(data, []))]
        for labels_, scores_ in cases:
            with self.subTest(labels=labels_):
                self.assertEqual(freeze_calibration(data, labels_, scores_, THRESHOLDS)['status'], 'blocked')
        data['rows'][1]['templateFamily'] = data['rows'][0]['templateFamily']
        result = self.frozen(data)
        self.assertEqual(result['status'], 'blocked')
        self.assertIn('insufficient_independent_calibration_groups', result['blockingReasons'])

    def test_unassigned_data_and_pending_reference_do_not_fake_calibration(self):
        data = manifest([row(1)])
        result = freeze_calibration(data, [], scores(data, []), THRESHOLDS)
        self.assertEqual(result['status'], 'blocked')
        data = manifest(); data['rows'][-1]['groupReview'] = 'pending'
        result = self.frozen(data)
        self.assertIn('reference_bank_not_reviewed', result['blockingReasons'])

    def test_unreviewed_or_unscored_padding_does_not_supply_an_independent_calibration_group(self):
        data = manifest(); data['rows'][1]['templateFamily'] = data['rows'][0]['templateFamily']
        data['rows'].append(row(6, 'calibration'))
        for change, score in ((dict(reviewStatus='pending'), .99), (dict(verdict='unknown'), .99),
                              (dict(reviewerKind='assistant'), .99), (dict(), None)):
            with self.subTest(change=change, score=score):
                labels_ = [label(1), label(2, 'violated'), label(6, **change)]
                calibrated = freeze_calibration(data, labels_, scores(data, [(1, .9), (2, .1), (6, score)]), THRESHOLDS)
                self.assertEqual(calibrated['status'], 'blocked')
                self.assertEqual(calibrated['calibrationMetrics']['reviewedScoredGroupsByCondition']['identity'], 1)
                evaluated = evaluate_scores(data, [label(3)], scores(data, [(3, 1)]), calibrated)
                self.assertEqual(evaluated['metrics']['counts']['accepted'], 0)
                self.assertEqual(evaluated['metrics']['counts']['rejected'], 0)
                self.assertEqual(evaluated['metrics']['counts']['unknown'], 2)

    def test_independent_reviewed_scored_groups_are_required_for_each_condition(self):
        data = manifest(); data['conditions'].append('visible')
        data['rows'][1]['templateFamily'] = data['rows'][0]['templateFamily']
        data['rows'].append(row(6, 'calibration'))
        labels_ = [label(1), label(2, 'violated'), label(6),
            label(1, condition='visible', labelId='visible-1'),
            label(2, 'violated', condition='visible', labelId='visible-2'),
            label(6, condition='visible', labelId='visible-6', reviewStatus='pending')]
        bundle = scores(data, [(1, .9), (2, .1), (6, .9)])
        bundle['rows'].extend(dict(rowId='row-'+str(number), condition='visible', score=value)
            for number, value in ((1, .9), (2, .1), (6, .99)))
        result = freeze_calibration(data, labels_, bundle, THRESHOLDS)
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual(result['calibrationMetrics']['reviewedScoredGroupsByCondition'], dict(identity=2, visible=1))
        self.assertIn('insufficient_independent_calibration_groups:visible', result['blockingReasons'])

    def test_evaluation_reports_errors_unknown_truth_and_complete_group_denominators(self):
        data = manifest(); data['rows'].append(row(6, 'test'))
        labels_ = [label(3), label(4, 'violated')]
        result = evaluate_scores(data, labels_, scores(data, [(3, .1), (4, .9), (6, .9)]), self.frozen(data))
        counts = result['metrics']['counts']
        self.assertEqual(result['status'], 'evaluated')
        self.assertEqual(counts['total'], 3)
        self.assertEqual(counts['falseAccept'], 1); self.assertEqual(counts['falseReject'], 1)
        self.assertEqual(counts['truthUnknown'], 1); self.assertEqual(counts['acceptedUnknownTruth'], 1)
        self.assertEqual(result['metrics']['totalGroups'], 3)
        self.assertEqual(sum(group['total'] for group in result['metrics']['byGroup'].values()), 3)

    def test_missing_or_uncertain_scores_remain_in_evaluation_denominator(self):
        data = manifest()
        result = evaluate_scores(data, [], scores(data, [(3, .5)]), self.frozen())
        self.assertEqual(result['metrics']['counts']['total'], 2)
        self.assertEqual(result['metrics']['counts']['unknown'], 2)
        self.assertEqual(result['metrics']['counts']['truthUnknown'], 2)

    def test_frozen_configuration_and_score_versions_are_bound_and_tamper_checked(self):
        data = manifest(); frozen = self.frozen()
        for field, value in (('thresholds', dict(negative=.1, positive=.95)),
                             ('scoreVersion', 'other'), ('offlineOnly', False)):
            changed = copy.deepcopy(frozen); changed[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                evaluate_scores(data, [], scores(data, []), changed)
        for field in ('scoreVersion', 'targetSpecHash', 'referenceHash', 'partitionHash'):
            changed = scores(data, []); changed[field] = 'different'
            with self.subTest(field=field), self.assertRaises(ValueError):
                evaluate_scores(data, [], changed, frozen)

    def test_reference_or_partition_change_requires_new_calibration(self):
        frozen = self.frozen()
        for field, value in (('imageSha256', digest(555)), ('routeGroup', 'changed-reference-group')):
            data = manifest(); data['rows'][-1][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                evaluate_scores(data, [], scores(data, []), frozen)

    def test_score_schema_duplicate_and_nonfinite_or_boolean_scores_are_rejected(self):
        data = manifest()
        for value in (float('nan'), float('inf'), True, -1, 1.1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                freeze_calibration(data, [], scores(data, [(1, value)]), THRESHOLDS)
        duplicate = scores(data, [(1, .9), (1, .1)])
        with self.assertRaises(ValueError):
            freeze_calibration(data, [], duplicate, THRESHOLDS)

    def test_evaluation_does_not_accept_calibration_rows_or_recalibrate(self):
        data = manifest()
        with self.assertRaises(ValueError):
            evaluate_scores(data, [], scores(data, [(1, .9)]), self.frozen())
        with self.assertRaises(ValueError):
            evaluate_scores(data, [], scores(data, []), self.frozen(), split='calibration')
        blocked = freeze_calibration(data, [], scores(data, []), THRESHOLDS)
        result = evaluate_scores(data, [label(3), label(4, 'violated')], scores(data, [(3, 1), (4, 0)]), blocked)
        self.assertEqual(result['status'], 'blocked')
        self.assertIn('calibration_not_frozen', result['blockingReasons'])
        self.assertEqual(result['metrics']['counts']['accepted'], 0)
        self.assertEqual(result['metrics']['counts']['rejected'], 0)
        self.assertEqual(result['metrics']['counts']['unknown'], 2)
        self.assertEqual(result['scoreInterpretation'], 'disabled_calibration_blocked')

    def test_all_operations_are_pure_and_keep_offline_flags(self):
        data = manifest(); labels_ = [label(1), label(2, 'violated')]
        scores_ = scores(data, [(1, .9), (2, .1)])
        before = copy.deepcopy((data, labels_, scores_, THRESHOLDS))
        outputs = [validate_manifest(data), review_labels(data, labels_),
            freeze_calibration(data, labels_, scores_, THRESHOLDS)]
        outputs.append(evaluate_scores(data, [], scores(data, []), outputs[-1]))
        self.assertEqual((data, labels_, scores_, THRESHOLDS), before)
        for output in outputs:
            self.assertTrue(output['offlineOnly'])
            self.assertFalse(output['acceptedAsCompletionEvidence'])


if __name__ == '__main__':
    unittest.main()
