"""Offline semantic-data protocol. This module never produces runtime evidence.

Labels, scores and frozen thresholds have separate provenance. Insufficient data
is a blocked diagnostic, rather than an invented calibration result.
"""
import copy
from datetime import datetime
import hashlib
import json
import math
import re


_HASH = re.compile(r'[a-f0-9]{64}')
_SPLITS = {'unassigned', 'reference', 'train', 'calibration', 'test'}
_PARTITIONS = {'train', 'calibration', 'test'}
_FLAGS = dict(offlineOnly=True, acceptedAsCompletionEvidence=False)


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
        ensure_ascii=False, allow_nan=False).encode('utf-8')).hexdigest()


def _fields(value, required, optional=()):
    if type(value) is not dict or not set(required) <= set(value) or set(value)-set(required)-set(optional):
        raise ValueError('Invalid or unknown protocol fields')


def _text(value, nullable=False):
    if nullable and value is None:
        return
    if type(value) is not str or not value.strip() or len(value) > 256:
        raise ValueError('Expected a nonempty protocol identifier')


def _hash(value, nullable=False):
    if nullable and value is None:
        return
    if type(value) is not str or not _HASH.fullmatch(value):
        raise ValueError('Expected a SHA256 digest')


def _items(value, maximum):
    if type(value) is not list or len(value) > maximum:
        raise ValueError('Invalid or oversized protocol list')


def _stamp(value):
    if type(value) is not str or len(value) > 80 or 'T' not in value:
        raise ValueError('Review time requires an explicit timezone')
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        raise ValueError('Invalid review time') from None
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError('Review time requires an explicit timezone')


def validate_manifest(manifest):
    """Validate the complete manifest and derive transitive leakage components.

    Null provenance is allowed for inventory, but such components cannot be
    assigned to train/calibration/test. Reference rows use a separate split.
    """
    _fields(manifest, {'schemaVersion', 'targetSpecHash', 'labelVersion', 'conditions', 'rows'})
    if manifest['schemaVersion'] != '1.0':
        raise ValueError('Unsupported semantic dataset schema')
    _hash(manifest['targetSpecHash']); _text(manifest['labelVersion'])
    _items(manifest['conditions'], 32); _items(manifest['rows'], 4096)
    if not manifest['conditions']:
        raise ValueError('At least one explicit condition is required')
    for condition in manifest['conditions']:
        _text(condition)
    if len(set(manifest['conditions'])) != len(manifest['conditions']):
        raise ValueError('Duplicate condition')
    rows = manifest['rows']; by_id = {}; parent = {}; tokens = {}
    required = {'rowId', 'source', 'routeGroup', 'templateFamily', 'nearDuplicateGroup',
        'imageSha256', 'originImageSha256', 'role', 'split', 'groupReview'}
    for row in rows:
        _fields(row, required); _text(row['rowId'])
        key = row['rowId']
        if key in by_id:
            raise ValueError('Duplicate manifest row')
        by_id[key] = row; parent[key] = key
        _fields(row['source'], {'kind', 'id', 'runId'})
        _text(row['source']['kind'])
        for field in ('id', 'runId'):
            _text(row['source'][field], nullable=True)
        for field in ('routeGroup', 'templateFamily', 'nearDuplicateGroup'):
            _text(row[field], nullable=True)
        for field in ('imageSha256', 'originImageSha256'):
            _hash(row[field], nullable=True)
        if (type(row['role']) is not str or type(row['split']) is not str or type(row['groupReview']) is not str or
                row['role'] not in ('sample', 'reference') or row['split'] not in _SPLITS or
                row['groupReview'] not in ('approved', 'pending')):
            raise ValueError('Invalid role, split or group review')
        if row['role'] == 'reference' and row['split'] not in ('reference', 'unassigned'):
            raise ValueError('Reference rows must remain separate')
        if row['role'] == 'sample' and row['split'] == 'reference':
            raise ValueError('Only reference rows can use the reference split')

    def find(key):
        while parent[key] != key:
            parent[key] = parent[parent[key]]; key = parent[key]
        return key

    def share(token, key):
        if token in tokens:
            parent[find(key)] = find(tokens[token])
        else:
            tokens[token] = key

    for row in rows:
        key = row['rowId']; source = row['source']
        if source['id'] is not None:
            share(('source', source['kind'], source['id']), key)
        if source['runId'] is not None:
            share(('run', source['runId']), key)
        for field in ('routeGroup', 'templateFamily', 'nearDuplicateGroup'):
            if row[field] is not None:
                share((field, row[field]), key)
        # Original and augmented images deliberately share one hash namespace.
        for field in ('imageSha256', 'originImageSha256'):
            if row[field] is not None:
                share(('image', row[field]), key)
    grouped = {}
    for row in rows:
        grouped.setdefault(find(row['rowId']), []).append(row)
    components = []
    for group in grouped.values():
        ids = sorted(row['rowId'] for row in group)
        incomplete = any(row['groupReview'] != 'approved' or
            any(row[field] is None for field in ('routeGroup', 'templateFamily',
                'nearDuplicateGroup', 'imageSha256', 'originImageSha256')) or
            any(row['source'][field] is None for field in ('id', 'runId')) for row in group)
        partitions = {row['split'] for row in group if row['split'] in _PARTITIONS}
        has_reference = any(row['role'] == 'reference' for row in group)
        if len(partitions) > 1:
            raise ValueError('Cross-split leakage in a connected component')
        if partitions and incomplete:
            raise ValueError('Incomplete or unreviewed component cannot be partitioned')
        if has_reference and partitions & {'calibration', 'test'}:
            raise ValueError('Reference component cannot enter calibration or test')
        components.append(dict(componentId='group-'+_digest(ids)[:24], rowIds=ids,
            reviewComplete=not incomplete, hasReference=has_reference,
            partition=next(iter(partitions)) if partitions else 'unassigned'))
    normalized = copy.deepcopy(manifest)
    normalized['rows'].sort(key=lambda row: row['rowId'])
    reference = [row for row in normalized['rows'] if row['role'] == 'reference']
    return dict(_FLAGS, manifest=normalized,
        components=sorted(components, key=lambda group: group['componentId']),
        partitionHash=_digest(normalized),
        referenceHash=_digest(dict(targetSpecHash=manifest['targetSpecHash'], rows=reference)))


def review_labels(manifest, labels):
    """Project reviewed labels to three values; drafts cannot become truth."""
    validated = validate_manifest(manifest); _items(labels, 32768)
    rows = {row['rowId']: row for row in validated['manifest']['rows']}
    grouped = {}; seen = set()
    required = {'labelId', 'rowId', 'imageSha256', 'targetSpecHash', 'labelVersion',
        'condition', 'verdict', 'reviewStatus', 'reviewerKind', 'reviewerId',
        'reviewedAt', 'evidenceSufficient'}
    for label in labels:
        _fields(label, required)
        for field in ('labelId', 'rowId', 'labelVersion', 'condition'):
            _text(label[field])
        if label['labelId'] in seen:
            raise ValueError('Duplicate label identity')
        seen.add(label['labelId'])
        if label['rowId'] not in rows or label['condition'] not in manifest['conditions']:
            raise ValueError('Label refers to an unknown row or condition')
        _hash(label['imageSha256']); _hash(label['targetSpecHash'])
        if (label['imageSha256'] != rows[label['rowId']]['imageSha256'] or
                label['targetSpecHash'] != manifest['targetSpecHash'] or
                label['labelVersion'] != manifest['labelVersion']):
            raise ValueError('Label source, target or version differs')
        if (any(type(label[field]) is not str for field in ('verdict', 'reviewStatus', 'reviewerKind')) or
                label['verdict'] not in ('satisfied', 'violated', 'unknown') or
                label['reviewStatus'] not in ('approved', 'pending', 'conflict') or
                label['reviewerKind'] not in ('human', 'assistant', 'audited_simulator') or
                type(label['evidenceSufficient']) is not bool):
            raise ValueError('Invalid label review')
        _text(label['reviewerId'], nullable=True)
        if label['reviewedAt'] is not None:
            _stamp(label['reviewedAt'])
        grouped.setdefault((label['rowId'], label['condition']), []).append(label)
    result = []
    for row in validated['manifest']['rows']:
        for condition in manifest['conditions']:
            values = grouped.get((row['rowId'], condition), [])
            binary = set(); reasons = set(); accepted = []
            conflict = any(value['reviewStatus'] == 'conflict' for value in values)
            for label in values:
                if (label['reviewStatus'] != 'approved' or label['reviewerKind'] == 'assistant' or
                        label['reviewerId'] is None or label['reviewedAt'] is None):
                    reasons.add('review_not_authoritative')
                elif not label['evidenceSufficient']:
                    reasons.add('conditions_insufficient')
                elif label['verdict'] == 'unknown':
                    reasons.add('reviewed_unknown')
                else:
                    binary.add(label['verdict']); accepted.append(label['labelId'])
            if conflict or len(binary) > 1:
                state = 'unknown'; reasons.add('review_conflict')
            elif binary:
                state = next(iter(binary))
            else:
                state = 'unknown'
                if not values:
                    reasons.add('not_reviewed')
            result.append(dict(rowId=row['rowId'], condition=condition, state=state,
                reasons=sorted(reasons), supportingLabelIds=sorted(accepted)))
    return dict(_FLAGS, labels=result, labelsHash=_digest(sorted(copy.deepcopy(labels), key=lambda label: label['labelId'])))


def _scores(manifest, validated, scores, split):
    _fields(scores, {'schemaVersion', 'scoreVersion', 'targetSpecHash', 'referenceHash', 'partitionHash', 'rows'})
    _text(scores['scoreVersion'])
    if (scores['schemaVersion'] != '1.0' or scores['targetSpecHash'] != manifest['targetSpecHash'] or
            scores['referenceHash'] != validated['referenceHash'] or scores['partitionHash'] != validated['partitionHash']):
        raise ValueError('Scores do not match the frozen dataset and reference bank')
    _items(scores['rows'], 32768)
    by_id = {row['rowId']: row for row in manifest['rows']}; result = {}
    for score in scores['rows']:
        _fields(score, {'rowId', 'condition', 'score'})
        _text(score['rowId']); _text(score['condition'])
        key = (score['rowId'], score['condition'])
        if (score['rowId'] not in by_id or by_id[score['rowId']]['role'] != 'sample' or
                by_id[score['rowId']]['split'] != split or score['condition'] not in manifest['conditions']):
            raise ValueError('Score is outside the requested partition')
        if key in result:
            raise ValueError('Duplicate score')
        value = score['score']
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1):
            raise ValueError('Scores must be finite values in [0,1] or null')
        result[key] = value
    return result


def _labels_for_split(manifest, labels, split):
    _items(labels, 32768)
    if any(type(label) is not dict or type(label.get('rowId')) is not str for label in labels):
        raise ValueError('Invalid label record')
    rows = {row['rowId']: row for row in manifest['rows']}
    if any(label.get('rowId') not in rows or rows[label['rowId']]['split'] != split for label in labels):
        raise ValueError('Labels are outside the requested partition')
    return review_labels(manifest, labels)


def _thresholds(thresholds):
    _fields(thresholds, {'negative', 'positive'})
    if any(type(value) not in (int, float) or not math.isfinite(value) for value in thresholds.values()) or not 0 <= thresholds['negative'] < thresholds['positive'] <= 1:
        raise ValueError('Invalid negative/positive thresholds')


def _metrics(manifest, validated, truth, scores, thresholds, split):
    rows = [row for row in manifest['rows'] if row['role'] == 'sample' and row['split'] == split]
    groups = {row_id: group['componentId'] for group in validated['components'] for row_id in group['rowIds']}
    labels = {(label['rowId'], label['condition']): label['state'] for label in truth['labels']}
    counters = ('total', 'truthPositive', 'truthNegative', 'truthUnknown', 'accepted', 'rejected',
        'unknown', 'falseAccept', 'falseReject', 'acceptedUnknownTruth')
    def empty(): return {key: 0 for key in counters}
    total = empty(); by_condition = {condition: empty() for condition in manifest['conditions']}; by_group = {}
    for row in rows:
        group = by_group.setdefault(groups[row['rowId']], empty())
        for condition in manifest['conditions']:
            actual = labels[(row['rowId'], condition)]; value = scores.get((row['rowId'], condition))
            prediction = ('unknown' if value is None else 'accepted' if value >= thresholds['positive']
                else 'rejected' if value <= thresholds['negative'] else 'unknown')
            for target in (total, by_condition[condition], group):
                target['total'] += 1; target[prediction] += 1
                target[{'satisfied': 'truthPositive', 'violated': 'truthNegative', 'unknown': 'truthUnknown'}[actual]] += 1
                target['falseAccept'] += int(prediction == 'accepted' and actual == 'violated')
                target['falseReject'] += int(prediction == 'rejected' and actual == 'satisfied')
                target['acceptedUnknownTruth'] += int(prediction == 'accepted' and actual == 'unknown')
    return dict(totalRows=len(rows), totalGroups=len(by_group), counts=total,
        byCondition=by_condition, byGroup=by_group)


def freeze_calibration(manifest, labels, scores, thresholds):
    """Validate explicitly chosen thresholds on calibration data only.

    This is a diagnostic freeze, with no claim of statistical sufficiency or
    permission for online completion. No threshold search reads test data.
    """
    validated = validate_manifest(manifest); _thresholds(thresholds)
    truth = _labels_for_split(manifest, labels, 'calibration')
    values = _scores(manifest, validated, scores, 'calibration')
    metrics = _metrics(manifest, validated, truth, values, thresholds, 'calibration')
    reasons = []
    if any(row['role'] == 'reference' and (row['split'] != 'reference' or row['groupReview'] != 'approved') for row in manifest['rows']):
        reasons.append('reference_bank_not_reviewed')
    groups = {row_id: group['componentId'] for group in validated['components'] for row_id in group['rowIds']}
    metrics['reviewedScoredGroupsByCondition'] = {}
    for condition in manifest['conditions']:
        reviewed = [label for label in truth['labels'] if label['condition'] == condition and
            label['state'] in ('satisfied', 'violated') and values.get((label['rowId'], condition)) is not None]
        covered = {label['state'] for label in reviewed}
        count = len({groups[label['rowId']] for label in reviewed})
        metrics['reviewedScoredGroupsByCondition'][condition] = count
        # This is a software diagnostic gate, not a statistical guarantee.
        # Unknown/draft labels and absent scores cannot supply independence.
        if count < 2:
            if 'insufficient_independent_calibration_groups' not in reasons:
                reasons.append('insufficient_independent_calibration_groups')
            reasons.append('insufficient_independent_calibration_groups:' + condition)
        if not {'satisfied', 'violated'} <= covered:
            reasons.append('insufficient_reviewed_scored_classes:' + condition)
    result = dict(_FLAGS, schemaVersion='1.0', status='blocked' if reasons else 'frozen',
        diagnosticOnly=True, method='explicit_thresholds', thresholds=copy.deepcopy(thresholds),
        scoreVersion=scores['scoreVersion'], targetSpecHash=manifest['targetSpecHash'],
        referenceHash=validated['referenceHash'], partitionHash=validated['partitionHash'],
        labelsHash=truth['labelsHash'], calibrationMetrics=metrics, blockingReasons=reasons)
    result['calibrationHash'] = _digest(result)
    return result


def evaluate_scores(manifest, labels, scores, calibration, split='test'):
    """Evaluate a frozen diagnostic without selecting or modifying thresholds."""
    if split != 'test':
        raise ValueError('Frozen evaluation is reserved for the independent test split')
    validated = validate_manifest(manifest)
    required = set(_FLAGS) | {'schemaVersion', 'status', 'diagnosticOnly', 'method', 'thresholds', 'scoreVersion',
        'targetSpecHash', 'referenceHash', 'partitionHash', 'labelsHash', 'calibrationMetrics', 'blockingReasons', 'calibrationHash'}
    _fields(calibration, required)
    payload = {key: value for key, value in calibration.items() if key != 'calibrationHash'}
    if (calibration['calibrationHash'] != _digest(payload) or calibration['schemaVersion'] != '1.0' or
            calibration['diagnosticOnly'] is not True or calibration['offlineOnly'] is not True or
            calibration['acceptedAsCompletionEvidence'] is not False):
        raise ValueError('Frozen calibration was modified or is not offline-only')
    _thresholds(calibration['thresholds'])
    values = _scores(manifest, validated, scores, 'test')
    for field in ('scoreVersion', 'targetSpecHash', 'referenceHash', 'partitionHash'):
        if calibration[field] != scores[field]:
            raise ValueError('Calibration is not applicable to these scores')
    truth = _labels_for_split(manifest, labels, 'test')
    reasons = list(calibration['blockingReasons'])
    if calibration['status'] != 'frozen':
        reasons.append('calibration_not_frozen')
    # A blocked calibration cannot appear to make decisions using its supplied
    # thresholds. Scores remain input diagnostics; every prediction is unknown.
    usable = calibration['status'] == 'frozen' and not reasons
    metrics = _metrics(manifest, validated, truth, values if usable else {}, calibration['thresholds'], 'test')
    if not metrics['totalRows']:
        reasons.append('no_independent_test_rows')
    return dict(_FLAGS, schemaVersion='1.0', diagnosticOnly=True,
        status='blocked' if reasons else 'evaluated', calibrationHash=calibration['calibrationHash'],
        partitionHash=validated['partitionHash'], labelsHash=truth['labelsHash'],
        metrics=metrics, blockingReasons=reasons,
        scoreInterpretation='frozen_thresholds' if usable else 'disabled_calibration_blocked')
