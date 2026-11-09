"""Pure development report for uncalibrated, preselected visual diagnostics.

Raw geometric support and independently reviewed labels are separate channels.
Neither matching counts nor label values produce a model completion decision.
"""
import copy
from datetime import datetime
import math

from .semantic_dataset import _digest, _fields, _hash, _items, _text, review_labels, validate_manifest


_FLAGS = dict(offlineOnly=True, acceptedAsCompletionEvidence=False, calibrated=False)


def _flag(value, name, expected):
    if value.get(name) is not expected:
        raise ValueError('Unsafe diagnostic flag: '+name)


def _count(value):
    if type(value) is not int or value < 0:
        raise ValueError('Diagnostic count must be a nonnegative integer')


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError('Diagnostic measurement must be finite and nonnegative')


def _time(value):
    _text(value)
    if 'T' not in value:
        raise ValueError('Diagnostic time requires an explicit timezone')
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        raise ValueError('Invalid diagnostic time') from None
    if stamp.utcoffset() is None:
        raise ValueError('Diagnostic time requires an explicit timezone')
    return stamp


def _path(value):
    _text(value)
    parts = value.replace('\\', '/').split('/')
    if value.startswith(('/', '\\')) or ':' in value or any(part in ('', '.', '..') for part in parts):
        raise ValueError('Expected a contained relative diagnostic source reference')


def _group_components(manifest, audit, checked):
    required = {'schemaVersion', 'methodVersion', 'targetSpecHash', 'manifestHash', 'partitionHash',
        'observationInventoryHash', 'overlapLinksHash', 'components', 'links', 'summary',
        'groupsModified', 'labelsModified', 'partitionsModified', 'runtimeEvidenceProduced',
        'formalTestEligible', 'sourceBasisVerificationRequired', 'note', 'auditHash',
        'offlineOnly', 'acceptedAsCompletionEvidence', 'executionEligible'}
    _fields(audit, required)
    for name, expected in [('offlineOnly', True), ('acceptedAsCompletionEvidence', False),
            ('executionEligible', False), ('formalTestEligible', False), ('groupsModified', False),
            ('labelsModified', False), ('partitionsModified', False), ('runtimeEvidenceProduced', False),
            ('sourceBasisVerificationRequired', True)]:
        _flag(audit, name, expected)
    if (audit['schemaVersion'] != '1.0' or audit['targetSpecHash'] != manifest['targetSpecHash'] or
            audit['partitionHash'] != checked['partitionHash'] or audit['manifestHash'] != checked['partitionHash'] or
            audit['auditHash'] != _digest({key: value for key, value in audit.items() if key != 'auditHash'})):
        raise ValueError('Group audit differs from the exact manifest or saved audit')
    _items(audit['components'], 4096)
    rows = {row['rowId']: row for row in manifest['rows']}; by_row = {}; component_ids = set()
    for component in audit['components']:
        if type(component) is not dict:
            raise ValueError('Invalid group component')
        _text(component.get('componentId'))
        if component['componentId'] in component_ids:
            raise ValueError('Duplicate group component identity')
        component_ids.add(component['componentId'])
        _items(component.get('rowIds'), 4096)
        if not component['rowIds']:
            raise ValueError('Empty group component')
        for key in component['rowIds']:
            if type(key) is not str or key not in rows or key in by_row:
                raise ValueError('Grouping coverage is duplicated or belongs to another source')
            by_row[key] = component
        references = sorted(key for key in component['rowIds'] if rows[key]['role'] == 'reference')
        samples = sorted(key for key in component['rowIds'] if rows[key]['role'] == 'sample')
        if (component.get('referenceRowIds') != references or component.get('sampleRowIds') != samples or
                component.get('hasReference') is not bool(references) or
                component.get('referenceContamination') is not bool(references and samples) or
                component.get('excludedFromIndependentEvaluation') is not bool(references) or
                component.get('formalTestEligible') is not False):
            raise ValueError('Group reference isolation differs from immutable roles')
        _items(component.get('unknownReasons'), 128)
        for reason in component['unknownReasons']:
            _text(reason)
    if set(by_row) != set(rows):
        raise ValueError('Group audit must cover the entire manifest')
    return by_row


def _raw_images(raw, selected):
    _items(raw['images'], 7)
    images = {}
    required = {'rowId', 'role', 'source', 'imagePath', 'imageSha256', 'metadataPath', 'metadataSha256', 'width', 'height'}
    for image in raw['images']:
        _fields(image, required); _text(image['rowId'])
        key = image['rowId']
        if key not in selected or key in images:
            raise ValueError('Raw matching images must cover the exact pre-human selection')
        row = selected[key]
        if (image['role'] != row['role'] or image['imageSha256'] != row['imageSha256'] or
                _digest(image['source']) != _digest(row['source'])):
            raise ValueError('Raw image role, source or original hash differs')
        _hash(image['imageSha256']); _hash(image['metadataSha256'])
        _path(image['imagePath']); _path(image['metadataPath'])
        for field in ('width', 'height'):
            if type(image[field]) is not int or not 1 <= image[field] <= 32768:
                raise ValueError('Raw image dimensions must be positive integers')
        images[key] = image
    if set(images) != set(selected):
        raise ValueError('Missing preselected image, including potential hard negative')
    return images


def _pairs(raw, images, queries, references):
    expected = {(query, reference) for query in queries for reference in references}
    seen = {}; quality_by_query = {}
    _items(raw['pairs'], 12); _items(raw['rejectedPairs'], 12)
    for rejected, entries in [(False, raw['pairs']), (True, raw['rejectedPairs'])]:
        for pair in entries:
            _fields(pair, {'queryId', 'referenceId', 'reason'} if rejected else
                {'queryId', 'referenceId', 'queryImageSha256', 'referenceImageSha256', 'raw', 'sourceImagesUnchangedAfterComparison'})
            _text(pair['queryId']); _text(pair['referenceId']); key = pair['queryId'], pair['referenceId']
            if key not in expected or key in seen:
                raise ValueError('Duplicate, cross-role or missing pair association')
            query, reference = images[key[0]], images[key[1]]
            reason = ('missing_run' if query['source']['runId'] is None or reference['source']['runId'] is None else
                'same_run' if query['source']['runId'] == reference['source']['runId'] else
                'same_image' if query['imageSha256'] == reference['imageSha256'] else None)
            if rejected:
                if reason is None or pair['reason'] != reason:
                    raise ValueError('Pair rejection is not justified by source provenance')
            else:
                if (reason is not None or pair['queryImageSha256'] != query['imageSha256'] or
                        pair['referenceImageSha256'] != reference['imageSha256']):
                    raise ValueError('Matched pair source or image hash differs')
                _flag(pair, 'sourceImagesUnchangedAfterComparison', True)
                values = pair['raw']; _fields(values, {'inliers', 'goodMatches', 'inlierRatio', 'quality'})
                _count(values['inliers']); _count(values['goodMatches']); _number(values['inlierRatio'])
                ratio = values['inliers'] / max(1, values['goodMatches'])
                if (values['inliers'] > values['goodMatches'] or values['inlierRatio'] > 1 or
                        not math.isclose(values['inlierRatio'], ratio, rel_tol=1e-12, abs_tol=1e-12)):
                    raise ValueError('Inlier counts and ratio are inconsistent')
                quality = values['quality']; _fields(quality, {'width', 'height', 'keypoints', 'laplacianVariance'})
                _count(quality['keypoints']); _number(quality['laplacianVariance'])
                for field in ('width', 'height'):
                    if type(quality[field]) is not int or quality[field] != query[field]:
                        raise ValueError('Quality measurements refer to another query size')
                if key[0] in quality_by_query and _digest(quality_by_query[key[0]]) != _digest(quality):
                    raise ValueError('Same query image has inconsistent quality records')
                quality_by_query[key[0]] = quality
            seen[key] = pair
    if set(seen) != expected:
        raise ValueError('Every preselected query/reference pair must be matched or explicitly rejected')
    _count(raw['comparisonCap']); _count(raw['comparisons'])
    if raw['comparisonCap'] != 12 or raw['comparisons'] != len(raw['pairs']):
        raise ValueError('Diagnostic comparison accounting differs')
    return seen


def build_development_report(manifest, labels, group_audit, raw_results, selection_ids,
                             receipt_sha256, selector_sha256):
    """Validate pre-human selected raw scores and display labels independently."""
    checked = validate_manifest(manifest); truth = review_labels(manifest, labels)
    _hash(receipt_sha256); _hash(selector_sha256)
    _items(selection_ids, 7)
    if len(selection_ids) != 7 or any(type(key) is not str for key in selection_ids) or len(set(selection_ids)) != 7:
        raise ValueError('Expected seven distinct IDs from the immutable pre-human selector')
    rows = {row['rowId']: row for row in manifest['rows']}
    if any(key not in rows for key in selection_ids):
        raise ValueError('Selector names an unknown image')
    selected = {key: rows[key] for key in selection_ids}
    queries = sorted(key for key, row in selected.items() if row['role'] == 'sample')
    references = sorted(key for key, row in selected.items() if row['role'] == 'reference')
    if len(queries) != 4 or len(references) != 3:
        raise ValueError('Pre-human selection must contain four queries and three immutable references')
    groups = _group_components(manifest, group_audit, checked)
    raw = raw_results
    _fields(raw, {'offlineOnly', 'acceptedAsCompletionEvidence', 'calibrated', 'schemaVersion', 'status',
        'startedAt', 'finishedAt', 'elapsedSeconds', 'sourceVersion', 'sourceVersionReceiptSha256',
        'selection', 'matcher', 'environment', 'images', 'comparisonCap', 'comparisons', 'rejectedPairs',
        'pairs', 'scoreMeaning', 'thresholdFitted', 'automaticCompletion', 'humanLabelValuesUsedByMatcher', 'failureInterpretation'})
    for name, expected in list(_FLAGS.items()) + [('thresholdFitted', False), ('automaticCompletion', False), ('humanLabelValuesUsedByMatcher', False)]:
        _flag(raw, name, expected)
    if raw['schemaVersion'] != '1.0' or raw['status'] != 'raw_matching_complete' or raw['sourceVersionReceiptSha256'] != receipt_sha256:
        raise ValueError('Raw results use a different source version receipt')
    if _time(raw['finishedAt']) < _time(raw['startedAt']):
        raise ValueError('Raw matching completion precedes its start')
    _number(raw['elapsedSeconds']); _path(raw['sourceVersion'])
    selection = raw['selection']; _fields(selection, {'source', 'sourceSha256', 'policy', 'queries', 'references'})
    _path(selection['source']); _text(selection['policy'])
    if (selection['sourceSha256'] != selector_sha256 or type(selection['queries']) is not int or selection['queries'] != 4 or
            type(selection['references']) is not int or selection['references'] != 3):
        raise ValueError('Raw matching selection differs from its pre-human source')
    matcher = raw['matcher']; _fields(matcher, {'backend', 'script', 'scriptSha256', 'loadedFunctions', 'loadedDefinitionSha256',
        'referencePreprocessing', 'queryPreprocessing', 'rngSeedEachPair', 'opencvThreads', 'openclEnabled', 'fixedExistingParameters'})
    _hash(matcher['scriptSha256']); _hash(matcher['loadedDefinitionSha256']); _path(matcher['script'])
    if (matcher['backend'] != 'orb_hamming_ransac_v1_full_frame' or matcher['loadedFunctions'] != ['features', 'compare_images'] or
            type(matcher['rngSeedEachPair']) is not int or matcher['rngSeedEachPair'] != 0 or
            type(matcher['opencvThreads']) is not int or matcher['opencvThreads'] != 1 or matcher['openclEnabled'] is not False):
        raise ValueError('Matcher is outside the frozen full-frame diagnostic configuration')
    for field in ('referencePreprocessing', 'queryPreprocessing', 'fixedExistingParameters'):
        _text(matcher[field])
    _fields(raw['environment'], {'executable', 'python', 'opencv', 'numpy'})
    for value in raw['environment'].values():
        _text(value)
    images = _raw_images(raw, selected); pairs = _pairs(raw, images, queries, references)
    labels_by_row = {key: {} for key in rows}
    for item in truth['labels']:
        labels_by_row[item['rowId']][item['condition']] = item['state']
    reports = []
    for key in queries:
        matches = [copy.deepcopy(pairs[key, ref]) for ref in references if 'raw' in pairs[key, ref]]
        rejected = [copy.deepcopy(pairs[key, ref]) for ref in references if 'reason' in pairs[key, ref]]
        best = max(matches, key=lambda pair: (pair['raw']['inliers'], pair['raw']['goodMatches'], pair['referenceId'])) if matches else None
        group = groups[key]
        reports.append(dict(queryId=key, source=copy.deepcopy(rows[key]['source']), imageSha256=rows[key]['imageSha256'],
            rawComparisons=matches, rejectedComparisons=rejected,
            bestRawGeometricSupport=copy.deepcopy(best),
            modelConditionVerdicts={condition: 'unknown' for condition in manifest['conditions']},
            modelReason='uncalibrated_raw_geometric_diagnostic',
            independentHumanReview=copy.deepcopy(labels_by_row[key]),
            groupIsolation=dict(componentId=group['componentId'], sharesReferenceComponent=group['hasReference'],
                excludedFromIndependentEvaluation=group['excludedFromIndependentEvaluation'],
                formalTestEligible=False, unknownReasons=copy.deepcopy(group['unknownReasons']))))
    def counts(ids):
        result = dict(satisfied=0, violated=0, unknown=0)
        for key in ids:
            for state in labels_by_row[key].values():
                result[state] += 1
        return result
    query_runs = sorted({rows[key]['source']['runId'] for key in queries if rows[key]['source']['runId'] is not None})
    return dict(_FLAGS, schemaVersion='1.0', status='development_diagnostic_only',
        formalTestEligible=False, formalErrorRates=None, runtimeEvidenceProduced=False,
        sourceVersionReceiptSha256=receipt_sha256, selectorSha256=selector_sha256,
        targetSpecHash=manifest['targetSpecHash'], partitionHash=checked['partitionHash'],
        groupAuditSha256=group_audit['auditHash'], rawResultsSha256=_digest(raw), labelsSha256=truth['labelsHash'],
        selection=dict(queryIds=queries, referenceIds=references, selectedRows=7,
            policy='Immutable pre-human IDs and manifest roles; labels never select or rank frames'),
        queries=reports, truthCounts=dict(allManifest=counts(rows), selectedRows=counts(selected), queries=counts(queries)),
        grouping=dict(selectedComponents=sorted({groups[key]['componentId'] for key in selected}),
            queryRunIds=query_runs, queryRunCount=len(query_runs), framesAreIndependentRepeats=False,
            independentRepeatCount=None),
        readiness=dict(calibrationStatus='blocked', reasons=['uncalibrated_full_frame_matcher',
            'development_selection_not_independent_calibration_or_test', 'group_review_and_independent_coverage_required'],
            selectedQueriesSharingReferenceComponent=sum(groups[key]['hasReference'] for key in queries)),
        interpretation='Human review is a separate reference channel; raw match counts and frame counts are neither model accuracy nor independent repeats.')
