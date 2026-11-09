"""Pure conservative overlap audit; no labels, partitions or test admission.

Observed overlap may merge leakage components. Absence of an overlap link or
separation in a coordinate space is never evidence of independent test coverage.
Callers verify basis-file bytes; this module checks exact identities and hashes.
"""
import copy
import math

from .semantic_dataset import _digest, _fields, _hash, _items, _text, validate_manifest


_PARTITIONS={'train','calibration','test'}
_FLAGS=dict(offlineOnly=True,acceptedAsCompletionEvidence=False,executionEligible=False)


def _source(source):
    _fields(source,{'kind','id','runId'})
    _text(source['kind'])
    for field in ('id','runId'):_text(source[field],nullable=True)


def _observation(value,row):
    _fields(value,{'rowId','imageSha256','source','sceneVersion','coordinateContext','position'})
    _text(value['rowId']);_hash(value['imageSha256'],nullable=True);_source(value['source'])
    if (value['rowId']!=row['rowId'] or value['imageSha256']!=row['imageSha256'] or
            _digest(value['source'])!=_digest(row['source'])):
        raise ValueError('Grouping observation source, row or image differs from manifest')
    _text(value['sceneVersion'],nullable=True)
    if value['coordinateContext'] is not None:
        _fields(value['coordinateContext'],{'frame','contextId'})
        _text(value['coordinateContext']['frame']);_text(value['coordinateContext']['contextId'])
    if value['position'] is not None:
        _fields(value['position'],{'x','y','z'})
        if any(type(number) not in (int,float) or not math.isfinite(number) for number in value['position'].values()):
            raise ValueError('Grouping position requires finite numeric coordinates')


def _comparable(a,b):
    return (a['sceneVersion'] is not None and a['sceneVersion']==b['sceneVersion'] and
        a['coordinateContext'] is not None and _digest(a['coordinateContext'])==_digest(b['coordinateContext']) and
        a['position'] is not None and b['position'] is not None)


def audit_groups(manifest,observations,overlap_links):
    """Return immutable diagnostic components from hard associations and links.

    A geometric overlap assertion needs matching scene and coordinate contexts.
    A visual overlap assertion merges conservatively without making a distance,
    identity or independence assertion. Neither kind approves human group review.
    """
    before=validate_manifest(manifest);rows={row['rowId']:row for row in before['manifest']['rows']}
    _items(observations,4096);_items(overlap_links,8192)
    observed={}
    for value in observations:
        if type(value) is not dict or type(value.get('rowId')) is not str or value['rowId'] not in rows:
            raise ValueError('Grouping observation names an unknown row')
        if value['rowId'] in observed:raise ValueError('Duplicate grouping observation')
        _observation(value,rows[value['rowId']]);observed[value['rowId']]=copy.deepcopy(value)
    if set(observed)!=set(rows):raise ValueError('Grouping observations must cover the complete manifest')
    parent={key:key for key in rows}
    def find(key):
        while parent[key]!=key:
            parent[key]=parent[parent[key]];key=parent[key]
        return key
    def union(a,b):parent[find(a)]=find(b)
    for component in before['components']:
        for key in component['rowIds'][1:]:union(component['rowIds'][0],key)
    ids=set();pairs=set();basis_hashes={};links=[]
    for value in overlap_links:
        _fields(value,{'linkId','kind','a','b','basis','reason'})
        _text(value['linkId']);_text(value['reason'])
        if value['linkId'] in ids:raise ValueError('Duplicate overlap link identity')
        ids.add(value['linkId'])
        if type(value['kind']) is not str or value['kind'] not in ('conservative_visual_overlap','geometric_overlap'):
            raise ValueError('Unsupported overlap link kind')
        endpoints=[]
        for name in ('a','b'):
            endpoint=value[name];_fields(endpoint,{'rowId','imageSha256'})
            _text(endpoint['rowId']);_hash(endpoint['imageSha256'])
            key=endpoint['rowId']
            if key not in rows or endpoint['imageSha256']!=rows[key]['imageSha256']:
                raise ValueError('Overlap endpoint does not match its exact original image')
            endpoints.append(key)
        if endpoints[0]==endpoints[1]:raise ValueError('Self-overlap is not a grouping link')
        pair=(value['kind'],)+tuple(sorted(endpoints))
        if pair in pairs:raise ValueError('Duplicate undirected overlap link')
        pairs.add(pair)
        _items(value['basis'],16)
        if not value['basis']:raise ValueError('An overlap link requires source basis hashes')
        source_refs=set()
        for basis in value['basis']:
            _fields(basis,{'sourceRef','sha256'});_text(basis['sourceRef']);_hash(basis['sha256'])
            if basis['sourceRef'] in source_refs:raise ValueError('Duplicate link basis source')
            source_refs.add(basis['sourceRef'])
            if basis['sourceRef'] in basis_hashes and basis_hashes[basis['sourceRef']]!=basis['sha256']:
                raise ValueError('One overlap audit cannot mix versions of a basis source')
            basis_hashes[basis['sourceRef']]=basis['sha256']
        comparable=_comparable(observed[endpoints[0]],observed[endpoints[1]])
        if value['kind']=='geometric_overlap' and not comparable:
            raise ValueError('Geometric overlap requires the same known scene and coordinate context')
        union(*endpoints)
        link=copy.deepcopy(value)
        link['basis'].sort(key=lambda item:item['sourceRef'])
        if link['a']['rowId']>link['b']['rowId']:link['a'],link['b']=link['b'],link['a']
        link.update(geometryComparable=comparable,basisContentVerified=False,labelAuthorityGranted=False)
        links.append(link)
    links.sort(key=lambda link:link['linkId'])
    grouped={}
    for key in sorted(rows):grouped.setdefault(find(key),[]).append(key)
    components=[]
    for keys in grouped.values():
        group=[rows[key] for key in keys];packets=[observed[key] for key in keys]
        references=[row['rowId'] for row in group if row['role']=='reference']
        samples=[row['rowId'] for row in group if row['role']=='sample']
        partitions=sorted({row['split'] for row in group if row['split'] in _PARTITIONS})
        counts={split:sum(row['split']==split for row in group) for split in ('reference','unassigned','train','calibration','test')}
        unknown=set()
        if any(row['groupReview']!='approved' for row in group):unknown.add('group_review_pending')
        for field in ('routeGroup','templateFamily','nearDuplicateGroup','imageSha256','originImageSha256'):
            if any(row[field] is None for row in group):unknown.add(field+'_missing')
        if any(row['source']['id'] is None or row['source']['runId'] is None for row in group):unknown.add('source_identity_missing')
        if any(packet['sceneVersion'] is None for packet in packets):unknown.add('scene_version_missing')
        if any(packet['coordinateContext'] is None for packet in packets):unknown.add('coordinate_context_missing')
        if any(packet['position'] is None for packet in packets):unknown.add('position_missing')
        scenes=sorted({packet['sceneVersion'] for packet in packets if packet['sceneVersion'] is not None})
        contexts={_digest(packet['coordinateContext']) for packet in packets if packet['coordinateContext'] is not None}
        if len(scenes)>1:unknown.add('mixed_scene_versions')
        if len(contexts)>1:unknown.add('mixed_coordinate_contexts')
        if counts['unassigned']:unknown.add('unassigned_rows')
        if references:unknown.add('reference_prior_in_component')
        if references and samples:unknown.add('sample_reference_overlap')
        if len(partitions)>1:unknown.add('cross_split_component')
        if references and set(partitions)&{'calibration','test'}:unknown.add('reference_in_calibration_or_test')
        unknown.add('independent_test_approval_not_provided')
        complete=all(row['groupReview']=='approved' and
            all(row[field] is not None for field in ('routeGroup','templateFamily','nearDuplicateGroup','imageSha256','originImageSha256')) and
            row['source']['id'] is not None and row['source']['runId'] is not None for row in group)
        components.append(dict(componentId='overlap-'+_digest(keys)[:24],rowIds=keys,
            sourceRunIds=sorted({row['source']['runId'] for row in group if row['source']['runId'] is not None}),
            referenceRowIds=references,sampleRowIds=samples,hasReference=bool(references),
            referenceContamination=bool(references and samples),excludedFromIndependentEvaluation=bool(references),
            splitCounts=counts,declaredPartitions=partitions,crossSplitLeakage=len(partitions)>1,
            referencePartitionLeakage=bool(references and set(partitions)&{'calibration','test'}),
            declaredGroupReviewComplete=complete,formalTestEligible=False,
            geometryComparable=bool(packets) and all(_comparable(packets[0],packet) for packet in packets),
            sceneVersions=scenes,unknownReasons=sorted(unknown),
            overlapLinkIds=[link['linkId'] for link in links if link['a']['rowId'] in keys]))
    components.sort(key=lambda component:component['componentId'])
    summary=dict(totalRows=len(rows),hardAssociationComponents=len(before['components']),
        conservativeComponents=len(components),overlapLinks=len(links),
        referenceComponents=sum(component['hasReference'] for component in components),
        referenceContaminatedSamples=sum(len(component['sampleRowIds']) for component in components if component['referenceContamination']),
        crossSplitComponents=sum(component['crossSplitLeakage'] for component in components),
        formalTestEligibleRows=0,unassignedRows=sum(row['split']=='unassigned' for row in rows.values()),
        declaredTestRows=sum(row['split']=='test' for row in rows.values()))
    result=dict(_FLAGS,schemaVersion='1.0',methodVersion='p21-conservative-overlap-v1',
        targetSpecHash=manifest['targetSpecHash'],manifestHash=before['partitionHash'],partitionHash=before['partitionHash'],
        observationInventoryHash=_digest([observed[key] for key in sorted(observed)]),
        overlapLinksHash=_digest(links),components=components,links=links,summary=summary,
        groupsModified=False,labelsModified=False,partitionsModified=False,runtimeEvidenceProduced=False,
        formalTestEligible=False,sourceBasisVerificationRequired=True,
        note='Conservative merging detects contamination; it neither approves labels nor proves independent coverage.')
    result['auditHash']=_digest(result)
    return result
