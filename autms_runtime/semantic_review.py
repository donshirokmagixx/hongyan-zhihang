"""Pure offline image-review import; no filesystem, model or control access.

The caller owns the explicitly declared human submission and immutable parent-package
audit. A draft can never approve labels. Rebinding a prior label to a revised
target specification never carries its old approval forward automatically.
"""
import copy
from datetime import datetime
import re

from .semantic_dataset import _digest, _fields, _hash, _items, review_labels, validate_manifest


_FLAGS = dict(offlineOnly=True, acceptedAsCompletionEvidence=False)
_CONDITIONS = {'target_identity', 'required_region', 'image_quality'}


def _text(value, maximum=256, nullable=False):
    if nullable and value is None:
        return
    if type(value) is not str or not value.strip() or len(value) > maximum:
        raise ValueError('A nonempty review field is required')


def _time(value):
    _text(value, 80)
    if 'T' not in value:
        raise ValueError('Review time requires an explicit timezone')
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        raise ValueError('Invalid review time') from None
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError('Review time requires an explicit timezone')
    return stamp


def _target(target_spec, manifest, criterion, now):
    required = {'schemaVersion', 'targetId', 'targetVersion', 'scope', 'conditions',
        'conditionDefinitions', 'taskLevelConditionsNotInImageClassifier', 'confirmationSource',
        'confirmationScope', 'referenceIds', 'status', 'offlineOnly', 'acceptedAsCompletionEvidence'}
    _fields(target_spec, required, {'regionCriterion'})
    if (target_spec['schemaVersion'] != '1.0' or target_spec['offlineOnly'] is not True or
            target_spec['acceptedAsCompletionEvidence'] is not False or
            target_spec['scope'] != 'single_image_evidence_sufficiency_only' or
            target_spec['status'] != 'offline_review_specification' or
            target_spec['conditions'] != manifest['conditions'] or
            set(manifest['conditions']) != _CONDITIONS):
        raise ValueError('Target specification is outside this offline image review')
    for key in ('targetId', 'targetVersion', 'confirmationSource', 'confirmationScope'):
        _text(target_spec[key])
    _fields(target_spec['conditionDefinitions'], _CONDITIONS)
    for definition in target_spec['conditionDefinitions'].values():
        _text(definition, 2000)
    for key in ('taskLevelConditionsNotInImageClassifier', 'referenceIds'):
        _items(target_spec[key], 128)
        for value in target_spec[key]:
            _text(value)
        if len(set(target_spec[key])) != len(target_spec[key]):
            raise ValueError('Duplicate target specification identifier')
    if _digest(target_spec) != manifest['targetSpecHash']:
        raise ValueError('Parent target specification does not match the manifest')
    _fields(criterion, {'schemaVersion', 'criterionVersion', 'targetId', 'definition',
        'authority', 'confirmedAt', 'scope'})
    if (criterion['schemaVersion'] != '1.0' or criterion['authority'] != 'user_confirmed' or
            criterion['scope'] != 'required_region_only' or criterion['targetId'] != target_spec['targetId']):
        raise ValueError('Criterion is not a user-confirmed region requirement for this target')
    _text(criterion['criterionVersion']); _text(criterion['definition'], 2000)
    if type(criterion['confirmedAt']) is not str or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', criterion['confirmedAt']):
        raise ValueError('Criterion confirmation date is required')
    try:
        date = datetime.strptime(criterion['confirmedAt'], '%Y-%m-%d').date()
    except ValueError:
        raise ValueError('Invalid criterion confirmation date') from None
    if date > now.date():
        raise ValueError('Criterion confirmation is in the future')


def _dimensions(dimensions, rows):
    if type(dimensions) is not dict or len(dimensions) > 4096:
        raise ValueError('Invalid image dimensions')
    for key, value in dimensions.items():
        if type(key) is not str or key not in rows:
            raise ValueError('Image dimensions refer to an unknown row')
        _fields(value, {'width', 'height'})
        if any(type(value[field]) is not int or not 1 <= value[field] <= 32768 for field in ('width', 'height')):
            raise ValueError('Image dimensions must be positive integers')


def _roi(value, size):
    if type(value) is not list or len(value) != 4 or any(type(item) is not int for item in value):
        raise ValueError('ROI requires integer x, y, width and height')
    x, y, width, height = value
    if (size is None or x < 0 or y < 0 or width <= 0 or height <= 0 or
            x + width > size['width'] or y + height > size['height']):
        raise ValueError('ROI is outside the original image dimensions')


def build_review_version(manifest, labels, target_spec, dimensions, payload,
                         parent_package_sha256, criterion, now):
    """Return a new offline version without selecting groups or partitions.

    The payload cannot supply labels, approval flags, grouping, actions or
    thresholds. The wrapper must verify actual source files and parent package
    bytes before calling this pure importer and must preserve the old package.
    """
    before = validate_manifest(manifest)
    old_labels = review_labels(manifest, labels)
    stamp = _time(now); _hash(parent_package_sha256)
    _target(target_spec, manifest, criterion, stamp)
    rows = {row['rowId']: row for row in manifest['rows']}
    _dimensions(dimensions, rows)
    _fields(payload, {'schemaVersion', 'requestId', 'parentPackageSha256', 'parentTargetSpecHash',
        'criterionSha256', 'mode', 'reviewer', 'reviewAcknowledged', 'annotations'})
    if (payload['schemaVersion'] != '1.0' or type(payload['requestId']) is not str or
            not re.fullmatch(r'review-[a-f0-9]{32}', payload['requestId'])):
        raise ValueError('Invalid review request identity or schema')
    for key in ('parentPackageSha256', 'parentTargetSpecHash', 'criterionSha256'):
        _hash(payload[key])
    if (payload['parentPackageSha256'] != parent_package_sha256 or
            payload['parentTargetSpecHash'] != manifest['targetSpecHash'] or
            payload['criterionSha256'] != _digest(criterion)):
        raise ValueError('Review request belongs to another parent or criterion')
    if (type(payload['mode']) is not str or payload['mode'] not in ('draft', 'human_review') or
            type(payload['reviewAcknowledged']) is not bool):
        raise ValueError('Invalid review mode or acknowledgment')
    reviewer = payload['reviewer']; _fields(reviewer, {'kind', 'id', 'reviewedAt'})
    _text(reviewer['id'], nullable=True)
    if reviewer['reviewedAt'] is not None and _time(reviewer['reviewedAt']) > stamp:
        raise ValueError('Review time is in the future')
    human = payload['mode'] == 'human_review'
    if human:
        if (reviewer['kind'] != 'human' or reviewer['id'] is None or reviewer['reviewedAt'] is None or
                payload['reviewAcknowledged'] is not True):
            raise ValueError('Human review requires explicit identity, time and acknowledgment')
    elif reviewer['kind'] != 'assistant' or payload['reviewAcknowledged'] is not False:
        raise ValueError('A draft must identify the assistant and cannot claim human acknowledgment')
    _items(payload['annotations'], 12288)
    if not payload['annotations']:
        raise ValueError('A review request requires at least one annotation')
    seen = set()
    for annotation in payload['annotations']:
        _fields(annotation, {'rowId', 'imageSha256', 'condition', 'verdict', 'reason', 'evidenceSufficient', 'roi'})
        _text(annotation['rowId']); _hash(annotation['imageSha256']); _text(annotation['reason'], 2000)
        if (annotation['rowId'] not in rows or annotation['imageSha256'] != rows[annotation['rowId']]['imageSha256']):
            raise ValueError('Annotation does not match its source image')
        if (type(annotation['condition']) is not str or annotation['condition'] not in _CONDITIONS or
                type(annotation['verdict']) is not str or annotation['verdict'] not in ('satisfied', 'violated', 'unknown') or
                type(annotation['evidenceSufficient']) is not bool):
            raise ValueError('Invalid annotation condition, verdict or sufficiency')
        key = (annotation['rowId'], annotation['condition'])
        if key in seen:
            raise ValueError('Duplicate row and condition in one review request')
        seen.add(key)
        if human and annotation['verdict'] != 'unknown' and not annotation['evidenceSufficient']:
            raise ValueError('A binary human label requires sufficient evidence')
        if annotation['roi'] is not None:
            _roi(annotation['roi'], dimensions.get(annotation['rowId']))
        elif human and annotation['condition'] == 'required_region' and annotation['verdict'] == 'satisfied':
            raise ValueError('A positive human region review requires an original-image ROI')

    payload_sha = _digest(payload)
    specification = copy.deepcopy(target_spec)
    specification['targetVersion'] += '.region1'
    specification['regionCriterion'] = copy.deepcopy(criterion)
    specification['conditionDefinitions']['required_region'] = criterion['definition']
    specification_sha = _digest(specification)
    label_version = 'p21-review-' + payload_sha[:16]
    new_manifest = copy.deepcopy(manifest)
    new_manifest.update(targetSpecHash=specification_sha, labelVersion=label_version)
    new_labels = copy.deepcopy(labels)
    # Every inherited label is a proposal under the changed specification.
    for item in new_labels:
        item.update(targetSpecHash=specification_sha, labelVersion=label_version,
            reviewStatus='pending', reviewerId=None, reviewedAt=None, evidenceSufficient=False)
    reviewed_ids = []
    for index, annotation in enumerate(payload['annotations']):
        candidates = [item for item in new_labels if item['rowId'] == annotation['rowId'] and
            item['condition'] == annotation['condition']]
        if candidates:
            item = min(candidates, key=lambda value: value['labelId'])
        else:
            item = dict(labelId='review-label-'+payload_sha[:16]+'-'+str(index), rowId=annotation['rowId'],
                imageSha256=annotation['imageSha256'], condition=annotation['condition'],
                targetSpecHash=specification_sha, labelVersion=label_version)
            new_labels.append(item)
        item.update(verdict=annotation['verdict'], reviewStatus='approved' if human else 'pending',
            reviewerKind='human' if human else 'assistant', reviewerId=reviewer['id'],
            reviewedAt=reviewer['reviewedAt'], evidenceSufficient=annotation['evidenceSufficient'])
        reviewed_ids.append(item['labelId'])
    partition_audit = validate_manifest(new_manifest)
    # Row-level provenance and every partition/group field are invariant.
    if partition_audit['manifest']['rows'] != before['manifest']['rows'] or partition_audit['components'] != before['components']:
        raise ValueError('Review cannot change dataset grouping or partitions')
    label_audit = review_labels(new_manifest, new_labels)
    record = dict(_FLAGS, schemaVersion='1.0', requestId=payload['requestId'], mode=payload['mode'],
        reviewedAt=reviewer['reviewedAt'], parentPackageSha256=parent_package_sha256,
        parentTargetSpecHash=manifest['targetSpecHash'], parentLabelsSha256=old_labels['labelsHash'],
        criterionSha256=payload['criterionSha256'], payloadSha256=payload_sha,
        payload=copy.deepcopy(payload), targetSpecHash=specification_sha, labelVersion=label_version,
        reviewedLabelIds=reviewed_ids, inheritedApprovalRetained=False,
        groupsAndPartitionsChanged=False, runtimeEvidenceProduced=False)
    return dict(_FLAGS, manifest=new_manifest, labels=new_labels, target_spec=specification,
        partition_audit=partition_audit, label_audit=label_audit, review_record=record)
