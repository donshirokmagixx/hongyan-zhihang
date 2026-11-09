"""Pure synthetic report checks, not visual performance or new model calls."""
import copy
import unittest

from autms_runtime.semantic_dataset import _digest
from autms_runtime.semantic_diagnostics import build_development_report
from autms_runtime.semantic_grouping import audit_groups


def sha(number):
    return format(number, '064x')


def fixture():
    rows = [dict(rowId='row-'+str(number), source=dict(kind='synthetic_fixture', id='source-'+str(number),
        runId='query-run' if number <= 4 else 'reference-run'), routeGroup=None,
        templateFamily=None, nearDuplicateGroup=None, imageSha256=sha(number), originImageSha256=sha(number),
        role='sample' if number <= 4 else 'reference', split='unassigned' if number <= 4 else 'reference',
        groupReview='pending') for number in range(1, 8)]
    manifest = dict(schemaVersion='1.0', targetSpecHash=sha(100), labelVersion='synthetic-labels',
        conditions=['target_identity', 'required_region', 'image_quality'], rows=rows)
    observations = [dict(rowId=row['rowId'], imageSha256=row['imageSha256'], source=row['source'],
        sceneVersion='synthetic-scene', coordinateContext=None, position=None) for row in rows]
    link = dict(linkId='visual-link', kind='conservative_visual_overlap', reason='Synthetic shared appearance, no independence assertion',
        a=dict(rowId=rows[0]['rowId'], imageSha256=rows[0]['imageSha256']),
        b=dict(rowId=rows[4]['rowId'], imageSha256=rows[4]['imageSha256']),
        basis=[dict(sourceRef='synthetic-visual-review.json', sha256=sha(200))])
    group_audit = audit_groups(manifest, observations, [link])
    images = [dict(rowId=row['rowId'], role=row['role'], source=copy.deepcopy(row['source']),
        imagePath='synthetic/'+row['rowId']+'/image.png', imageSha256=row['imageSha256'],
        metadataPath='synthetic/'+row['rowId']+'/metadata.json', metadataSha256=sha(300+index),
        width=256, height=144) for index, row in enumerate(rows)]
    pairs = []
    for query in images[:4]:
        for reference in images[4:]:
            inliers = 0 if query['rowId'] == 'row-3' else 1
            pairs.append(dict(queryId=query['rowId'], referenceId=reference['rowId'],
                queryImageSha256=query['imageSha256'], referenceImageSha256=reference['imageSha256'],
                raw=dict(inliers=inliers, goodMatches=2, inlierRatio=inliers/2,
                    quality=dict(width=256, height=144, keypoints=12, laplacianVariance=250.0)),
                sourceImagesUnchangedAfterComparison=True))
    raw = dict(offlineOnly=True, acceptedAsCompletionEvidence=False, calibrated=False,
        schemaVersion='1.0', status='raw_matching_complete', startedAt='2026-11-08T00:00:00+00:00',
        finishedAt='2026-11-08T00:00:01+00:00', elapsedSeconds=1.0,
        sourceVersion='research/synthetic/version', sourceVersionReceiptSha256=sha(400),
        selection=dict(source='synthetic/pre-human-selector.json', sourceSha256=sha(401),
            policy='Pre-human immutable IDs', queries=4, references=3),
        matcher=dict(backend='orb_hamming_ransac_v1_full_frame', script='synthetic/matcher.py',
            scriptSha256=sha(402), loadedFunctions=['features', 'compare_images'], loadedDefinitionSha256=sha(403),
            referencePreprocessing='Full original image', queryPreprocessing='Full original image',
            rngSeedEachPair=0, opencvThreads=1, openclEnabled=False, fixedExistingParameters='Unchanged parameters'),
        environment=dict(executable='synthetic-python', python='3.8', opencv='synthetic', numpy='synthetic'),
        images=images, comparisonCap=12, comparisons=12, rejectedPairs=[], pairs=pairs,
        scoreMeaning='Raw geometric support only', thresholdFitted=False, automaticCompletion=False,
        humanLabelValuesUsedByMatcher=False, failureInterpretation='No matches do not prove object absence')
    label = dict(labelId='reviewed-one-condition', rowId='row-1', imageSha256=sha(1),
        targetSpecHash=sha(100), labelVersion='synthetic-labels', condition='target_identity',
        verdict='satisfied', reviewStatus='approved', reviewerKind='human', reviewerId='synthetic-reviewer',
        reviewedAt='2026-11-08T00:00:00+00:00', evidenceSufficient=True)
    return manifest, [label], group_audit, raw, [row['rowId'] for row in rows], sha(400), sha(401)


class SemanticDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.args = list(fixture())

    def report(self):
        return build_development_report(*self.args)

    def reject(self):
        with self.assertRaises(ValueError):
            self.report()

    def test_report_keeps_truth_separate_from_model_unknown(self):
        report = self.report(); first = report['queries'][0]
        self.assertEqual(first['independentHumanReview']['target_identity'], 'satisfied')
        self.assertTrue(all(value == 'unknown' for query in report['queries'] for value in query['modelConditionVerdicts'].values()))
        self.assertIsNone(report['formalErrorRates']); self.assertFalse(report['formalTestEligible'])
        self.assertEqual(report['truthCounts']['selectedRows'], dict(satisfied=1, violated=0, unknown=20))

    def test_labeled_unknown_and_missing_labels_stay_unknown(self):
        self.args[1][0]['verdict'] = 'unknown'
        report = self.report()
        self.assertEqual(report['truthCounts']['selectedRows']['unknown'], 21)
        self.assertEqual(report['queries'][0]['independentHumanReview']['target_identity'], 'unknown')

    def test_reference_contamination_is_explicit_and_frames_are_not_repeats(self):
        report = self.report()
        self.assertEqual(report['readiness']['selectedQueriesSharingReferenceComponent'], 4)
        self.assertTrue(all(query['groupIsolation']['excludedFromIndependentEvaluation'] for query in report['queries']))
        self.assertEqual(report['grouping']['queryRunCount'], 1)
        self.assertFalse(report['grouping']['framesAreIndependentRepeats'])
        self.assertIsNone(report['grouping']['independentRepeatCount'])

    def test_source_receipt_and_pre_human_selector_are_bound(self):
        for field in ('sourceVersionReceiptSha256', 'selection'):
            with self.subTest(field=field):
                self.args = list(fixture())
                if field == 'selection': self.args[3][field]['sourceSha256'] = sha(999)
                else: self.args[3][field] = sha(999)
                self.reject()

    def test_missing_hard_negative_or_its_pairs_cannot_disappear(self):
        self.args[3]['images'] = [image for image in self.args[3]['images'] if image['rowId'] != 'row-3']
        self.reject()
        self.args = list(fixture()); self.args[3]['pairs'] = [pair for pair in self.args[3]['pairs'] if pair['queryId'] != 'row-3']
        self.args[3]['comparisons'] = len(self.args[3]['pairs']); self.reject()

    def test_selector_cardinality_and_immutable_roles_are_enforced(self):
        for change in ('duplicate', 'unknown', 'roles'):
            with self.subTest(change=change):
                self.args = list(fixture())
                if change == 'duplicate': self.args[4][-1] = self.args[4][0]
                elif change == 'unknown': self.args[4][-1] = 'other-row'
                else: self.args[0]['rows'][0]['role'] = 'reference'; self.args[0]['rows'][0]['split'] = 'reference'
                self.reject()

    def test_raw_image_hash_source_and_role_must_match_manifest(self):
        for change in ('imageSha256', 'source', 'role'):
            with self.subTest(change=change):
                self.args = list(fixture()); image = self.args[3]['images'][0]
                if change == 'source': image['source']['runId'] = 'another-run'
                elif change == 'role': image['role'] = 'reference'
                else: image[change] = sha(999)
                self.reject()

    def test_duplicate_and_cross_role_pair_associations_are_rejected(self):
        self.args[3]['pairs'][-1] = copy.deepcopy(self.args[3]['pairs'][0]); self.reject()
        self.args = list(fixture()); self.args[3]['pairs'][0]['queryId'] = 'row-5'; self.reject()

    def test_pair_counts_ratios_booleans_and_nonfinite_values_are_rejected(self):
        for field, value in [('inliers', True), ('inliers', 3), ('goodMatches', -1), ('inlierRatio', .75),
                             ('inlierRatio', float('nan')), ('inlierRatio', float('inf'))]:
            with self.subTest(field=field, value=value):
                self.args = list(fixture()); self.args[3]['pairs'][0]['raw'][field] = value; self.reject()

    def test_quality_dimensions_counts_and_nonfinite_values_are_checked(self):
        for field, value in [('width', True), ('width', 255), ('keypoints', False), ('laplacianVariance', float('nan'))]:
            with self.subTest(field=field, value=value):
                self.args = list(fixture()); self.args[3]['pairs'][0]['raw']['quality'][field] = value; self.reject()

    def test_comparison_source_images_and_safety_flags_are_strict(self):
        for field, value in [('offlineOnly', 1), ('calibrated', True), ('acceptedAsCompletionEvidence', True),
                             ('humanLabelValuesUsedByMatcher', True), ('thresholdFitted', True), ('comparisons', True)]:
            with self.subTest(field=field):
                self.args = list(fixture()); self.args[3][field] = value; self.reject()
        self.args = list(fixture()); self.args[3]['pairs'][0]['sourceImagesUnchangedAfterComparison'] = 1; self.reject()

    def test_illegal_skipped_comparison_is_not_an_easy_way_to_drop_negative(self):
        pair = self.args[3]['pairs'].pop(6); self.args[3]['comparisons'] -= 1
        self.args[3]['rejectedPairs'].append(dict(queryId=pair['queryId'], referenceId=pair['referenceId'], reason='same_run'))
        self.reject()

    def test_same_run_and_same_image_are_accounted_for_as_rejections(self):
        # Reconstruct the audit after a legitimate provenance change. All three
        # rejected edges remain present, and the query is retained in the report.
        for change in ('same_run', 'same_image'):
            with self.subTest(change=change):
                self.args = list(fixture()); row = self.args[0]['rows'][2]
                if change == 'same_run': row['source']['runId'] = 'reference-run'
                else: row['imageSha256'] = self.args[0]['rows'][4]['imageSha256']
                images = self.args[3]['images']; images[2]['source'] = copy.deepcopy(row['source']); images[2]['imageSha256'] = row['imageSha256']
                observations = [dict(rowId=item['rowId'], imageSha256=item['imageSha256'], source=item['source'], sceneVersion='scene', coordinateContext=None, position=None) for item in self.args[0]['rows']]
                self.args[2] = audit_groups(self.args[0], observations, [])
                allowed = []
                for pair in self.args[3]['pairs']:
                    if pair['queryId'] == 'row-3' and (change == 'same_run' or pair['referenceId'] == 'row-5'):
                        self.args[3]['rejectedPairs'].append(dict(queryId=pair['queryId'], referenceId=pair['referenceId'], reason=change))
                    else:
                        if pair['queryId'] == 'row-3': pair['queryImageSha256'] = row['imageSha256']
                        allowed.append(pair)
                self.args[3]['pairs'] = allowed; self.args[3]['comparisons'] = len(allowed)
                result = self.report(); query = next(item for item in result['queries'] if item['queryId'] == 'row-3')
                self.assertTrue(query['rejectedComparisons'])
                self.assertTrue(all(value == 'unknown' for value in query['modelConditionVerdicts'].values()))

    def test_group_hash_partition_coverage_and_reference_flags_are_verified(self):
        for change in ('hash', 'partition', 'coverage', 'reference'):
            with self.subTest(change=change):
                self.args = list(fixture()); audit = self.args[2]
                if change == 'hash': audit['auditHash'] = sha(999)
                elif change == 'partition': audit['partitionHash'] = sha(999)
                elif change == 'coverage': audit['components'][0]['rowIds'].pop()
                else: audit['components'][0]['excludedFromIndependentEvaluation'] = False
                if change != 'hash': audit['auditHash'] = _digest({key:value for key,value in audit.items() if key != 'auditHash'})
                self.reject()

    def test_pure_report_does_not_mutate_inputs_or_invent_model_truth(self):
        before = copy.deepcopy(self.args); report = self.report()
        self.assertEqual(self.args, before)
        self.assertTrue(report['offlineOnly']); self.assertFalse(report['acceptedAsCompletionEvidence'])
        self.assertFalse(report['calibrated']); self.assertFalse(report['runtimeEvidenceProduced'])


if __name__ == '__main__':
    unittest.main()
