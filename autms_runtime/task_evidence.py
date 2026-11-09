"""Pure, bounded evidence/dependency verification. No control or evidence authority.

Evidence is supplied by trusted adapters, never by this module's own inference.
Historical facts and expiring current-state claims have separate time semantics.
Even a satisfied projection does not authorize execution or settle a mission.
"""
import copy
from datetime import datetime, timezone
import math
import re


_ID = re.compile(r'[A-Za-z0-9_.:-]{1,160}')
_STAMP = re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})')
_AUTHORITIES = {'verified_execution', 'verified_artifact', 'calibrated_verifier', 'diagnostic', 'prediction'}
_VERDICTS = {'satisfied', 'violated', 'unknown'}


def _fields(value, required, optional, label):
    if type(value) is not dict or not required <= set(value) or set(value)-required-optional:
        raise ValueError('Invalid fields for '+label)


def _id(value, label):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError('Invalid '+label)


def _source(value):
    _fields(value, {'kind', 'id', 'runId'}, set(), 'source')
    _id(value['kind'], 'source kind');_id(value['id'], 'source ID')
    if value['runId'] is not None:_id(value['runId'], 'run ID')


def _time(value, label):
    if not isinstance(value, str) or not _STAMP.fullmatch(value):
        raise ValueError(label+' requires an explicit timezone-aware ISO timestamp')
    try:
        parsed=datetime.fromisoformat(value[:-1]+'+00:00' if value.endswith('Z') else value)
        if parsed.utcoffset() is None:raise ValueError('Missing timezone')
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise ValueError('Invalid '+label) from None


def _json(value, depth=0):
    if depth>8:raise ValueError('Binding or artifact reference is too deeply nested')
    if value is None or type(value) in (bool,int):return
    if type(value) is float:
        if not math.isfinite(value):raise ValueError('Non-finite binding value')
        return
    if type(value) is str:
        if len(value)>8192:raise ValueError('Binding or artifact reference is too long')
        return
    if type(value) is dict:
        if len(value)>128 or any(type(k) is not str or not k or len(k)>160 for k in value):
            raise ValueError('Invalid binding keys')
        for item in value.values():_json(item,depth+1)
        return
    if type(value) is list:
        if len(value)>128:raise ValueError('Binding array is too large')
        for item in value:_json(item,depth+1)
        return
    raise ValueError('Only JSON binding and artifact values are supported')


def _bindings(value):
    if type(value) is not dict:raise ValueError('Bindings must be an object')
    _json(value)


def _equal(a,b):
    """Python otherwise considers True equal to 1, including inside dictionaries."""
    if type(a) is not type(b):return False
    if type(a) is dict:return set(a)==set(b) and all(_equal(a[k],b[k]) for k in a)
    if type(a) is list:return len(a)==len(b) and all(_equal(x,y) for x,y in zip(a,b))
    return a==b


def _empty(value):
    return value is None or type(value) is str and not value.strip() or type(value) in (dict,list) and not value


def _topological(graph):
    degrees={n['nodeId']:0 for n in graph['nodes']}
    outgoing={key:[] for key in degrees}
    for edge in graph['edges']:
        degrees[edge['to']]+=1;outgoing[edge['from']].append(edge['to'])
    ready=[key for key in degrees if degrees[key]==0];ordered=[]
    while ready:
        node=ready.pop(0);ordered.append(node)
        for child in outgoing[node]:
            degrees[child]-=1
            if degrees[child]==0:ready.append(child)
    if len(ordered)!=len(degrees):raise ValueError('Task graph contains a cycle')
    return ordered


def validate_graph(graph):
    """Return a validated deep copy. The original contract is never mutated."""
    _fields(graph, {'schemaVersion','graphId','source','nodes','edges','requiredNodeIds'}, set(), 'graph')
    if graph['schemaVersion']!='1.0':raise ValueError('Unsupported task graph schema')
    _id(graph['graphId'],'graph ID');_source(graph['source'])
    if type(graph['nodes']) is not list or not 1<=len(graph['nodes'])<=64:
        raise ValueError('Task graph requires 1..64 nodes')
    if type(graph['edges']) is not list or len(graph['edges'])>256:
        raise ValueError('Task graph accepts at most 256 edges')
    nodes={}
    required_node_fields={'nodeId','label','predicate','temporalScope','requiresCalibration','requiredBindings','hardConstraint'}
    for node in graph['nodes']:
        _fields(node,required_node_fields,set(),'node');_id(node['nodeId'],'node ID')
        if node['nodeId'] in nodes:raise ValueError('Duplicate node ID')
        nodes[node['nodeId']]=node
        if not isinstance(node['label'],str) or not node['label'].strip() or len(node['label'])>512:
            raise ValueError('Invalid node label')
        _id(node['predicate'],'predicate')
        if node['temporalScope'] not in ('historical_fact','current_state'):
            raise ValueError('Invalid temporal scope')
        if type(node['requiresCalibration']) is not bool or type(node['hardConstraint']) is not bool:
            raise ValueError('Node capability flags must be booleans')
        bindings=node['requiredBindings']
        if type(bindings) is not list or len(bindings)>32:
            raise ValueError('Invalid required bindings')
        for key in bindings:_id(key,'required binding')
        if len(set(bindings))!=len(bindings):raise ValueError('Duplicate required binding')
    seen=set()
    for edge in graph['edges']:
        _fields(edge,{'from','to','kind'},set(),'edge')
        if (edge['kind'] not in ('evidence','order') or type(edge['from']) is not str or
                type(edge['to']) is not str or edge['from'] not in nodes or edge['to'] not in nodes):
            raise ValueError('Invalid or dangling graph edge')
        key=(edge['from'],edge['to'],edge['kind'])
        if key in seen:raise ValueError('Duplicate graph edge')
        seen.add(key)
        if edge['kind']=='order' and nodes[edge['from']]['temporalScope']!='historical_fact':
            raise ValueError('Order prerequisites must be historical facts')
    required=graph['requiredNodeIds']
    if type(required) is not list or not required or len(required)>64:
        raise ValueError('At least one required node is needed')
    if any(type(key) is not str or key not in nodes for key in required) or len(set(required))!=len(required):
        raise ValueError('Invalid or duplicate required node ID')
    _topological(graph)
    return copy.deepcopy(graph)


def _validate_evidence(evidence,nodes):
    if type(evidence) is not list or len(evidence)>512:
        raise ValueError('At most 512 evidence records are supported')
    seen=set();records=[]
    required={'evidenceId','nodeId','source','bindings','verdict','authority','availableAt','occurredAt'}
    optional={'validUntil','verifierVersion','calibrationVersion','artifactRefs'}
    for item in evidence:
        _fields(item,required,optional,'evidence')
        _id(item['evidenceId'],'evidence ID')
        if item['evidenceId'] in seen:raise ValueError('Duplicate evidence ID')
        seen.add(item['evidenceId'])
        if type(item['nodeId']) is not str or item['nodeId'] not in nodes:
            raise ValueError('Evidence refers to an unknown node')
        _source(item['source']);_bindings(item['bindings'])
        if (type(item['authority']) is not str or type(item['verdict']) is not str or
                item['authority'] not in _AUTHORITIES or item['verdict'] not in _VERDICTS):
            raise ValueError('Invalid evidence authority or verdict')
        times=dict(available=_time(item['availableAt'],'availableAt'),occurred=_time(item['occurredAt'],'occurredAt'))
        if 'validUntil' in item:times['until']=_time(item['validUntil'],'validUntil')
        for field in ('verifierVersion','calibrationVersion'):
            if field in item and item[field] is not None and (type(item[field]) is not str or len(item[field])>160):
                raise ValueError('Invalid '+field)
        if 'artifactRefs' in item:
            if type(item['artifactRefs']) is not list or len(item['artifactRefs'])>32:
                raise ValueError('Invalid artifact references')
            _json(item['artifactRefs'])
        records.append((copy.deepcopy(item),times))
    return records


def _applicability(node,item,times,source,bindings,as_of):
    reasons=[]
    if item['source']!=source:reasons.append('source_mismatch')
    if source['runId'] is None:reasons.append('run_not_assigned')
    for key in node['requiredBindings']:
        if key not in bindings or _empty(bindings[key]):reasons.append('context_binding_missing:'+key)
        elif key not in item['bindings'] or _empty(item['bindings'][key]):reasons.append('evidence_binding_missing:'+key)
        elif not _equal(item['bindings'][key],bindings[key]):reasons.append('binding_mismatch:'+key)
    if times['available']>as_of:reasons.append('not_available_at_as_of')
    if times['occurred']>as_of:reasons.append('future_occurrence')
    if times['occurred']>times['available']:reasons.append('occurrence_after_availability')
    if 'until' in times and times['until']<times['occurred']:reasons.append('invalid_validity_interval')
    if node['temporalScope']=='current_state':
        if 'until' not in times:reasons.append('valid_until_required')
        elif times['until']<=as_of:reasons.append('evidence_expired')
    if item['authority'] in ('prediction','diagnostic'):reasons.append('non_authoritative_evidence')
    calibrated=(item['authority']=='calibrated_verifier' and
                type(item.get('verifierVersion')) is str and bool(item['verifierVersion'].strip()) and
                type(item.get('calibrationVersion')) is str and bool(item['calibrationVersion'].strip()))
    if node['requiresCalibration'] and not calibrated:reasons.append('calibrated_verifier_required')
    elif item['authority']=='calibrated_verifier' and not calibrated:reasons.append('verifier_versions_required')
    if item['verdict']=='unknown':reasons.append('evidence_verdict_unknown')
    return reasons


def evaluate_graph(graph,evidence,context,as_of):
    """Evaluate only evidence actually available at as_of. Never reads the clock."""
    graph=validate_graph(graph)
    _fields(context,{'source','bindings'},set(),'context');_source(context['source']);_bindings(context['bindings'])
    if context['source']!=graph['source']:raise ValueError('Graph and evaluation context source differ')
    cutoff=_time(as_of,'as_of');nodes={n['nodeId']:n for n in graph['nodes']}
    records=_validate_evidence(evidence,nodes)
    grouped={key:[] for key in nodes}
    for item,times in records:grouped[item['nodeId']].append((item,times))
    incoming={key:[] for key in nodes}
    for edge in graph['edges']:incoming[edge['to']].append(edge)
    results={};completion_times={}
    for key in _topological(graph):
        node=nodes[key];accepted=[];rejected=[];positive=[];negative=[]
        for item,times in grouped[key]:
            reasons=_applicability(node,item,times,graph['source'],context['bindings'],cutoff)
            if reasons:rejected.append(dict(evidenceId=item['evidenceId'],reasons=reasons))
            else:
                accepted.append(item['evidenceId'])
                (positive if item['verdict']=='satisfied' else negative).append(times['occurred'])
        reasons=[]
        if node['hardConstraint'] and negative:
            fact='violated';reasons.append('hard_constraint_violated')
        elif positive and negative:
            fact='unknown';reasons.append('conflicting_evidence')
        elif negative:fact='violated'
        elif positive:fact='satisfied'
        else:
            fact='unknown';reasons.append('no_applicable_evidence')
        state=fact;earliest_order=None;dependency_blocked=False
        for edge in incoming[key]:
            parent=edge['from']
            if results[parent]['state']!='satisfied':
                reasons.append(edge['kind']+'_dependency_not_satisfied:'+parent);dependency_blocked=True
            elif edge['kind']=='order':
                if parent not in completion_times:
                    reasons.append('order_dependency_time_unknown:'+parent);dependency_blocked=True
                elif earliest_order is None or completion_times[parent]>earliest_order:
                    earliest_order=completion_times[parent]
        candidate_times=positive if fact=='satisfied' else negative if fact=='violated' else []
        occurred=min(candidate_times) if candidate_times else None
        if fact=='satisfied' and earliest_order is not None:
            ordered=[stamp for stamp in positive if stamp>=earliest_order]
            if ordered:occurred=min(ordered)
            else:reasons.append('order_not_satisfied');dependency_blocked=True
        if dependency_blocked and not (node['hardConstraint'] and fact=='violated'):
            state='blocked'
        result=dict(nodeId=key,state=state,factState=fact,reasons=reasons,
                    acceptedEvidenceIds=accepted,rejectedEvidence=rejected)
        if occurred is not None:result['occurredAt']=occurred.isoformat()
        if state=='satisfied' and occurred is not None:completion_times[key]=occurred
        results[key]=result
    # A caller cannot omit a declared hard constraint from its completion list.
    required=set(graph['requiredNodeIds'])|{n['nodeId'] for n in graph['nodes'] if n['hardConstraint']}
    violated=[n['nodeId'] for n in graph['nodes'] if results[n['nodeId']]['state']=='violated']
    missing=[n['nodeId'] for n in graph['nodes'] if n['nodeId'] in required and results[n['nodeId']]['state']!='satisfied']
    overall='violated' if any(key in required for key in violated) else 'unknown' if missing else 'satisfied'
    return dict(schemaVersion='1.0',source=copy.deepcopy(graph['source']),asOf=as_of,
                nodes=[results[n['nodeId']] for n in graph['nodes']],overallState=overall,
                missingNodeIds=missing,violatedNodeIds=violated,
                executionEligible=False,acceptedAsCompletionEvidence=False)


def repair_impact(graph,changed_node_ids):
    """Describe rechecks; select no action and never prescribe re-execution."""
    graph=validate_graph(graph);ids=[n['nodeId'] for n in graph['nodes']]
    if type(changed_node_ids) is not list or len(changed_node_ids)>64:
        raise ValueError('Changed node IDs must be a bounded list')
    if any(type(key) is not str or key not in ids for key in changed_node_ids) or len(set(changed_node_ids))!=len(changed_node_ids):
        raise ValueError('Invalid or duplicate changed node ID')
    outgoing={key:[] for key in ids}
    for edge in graph['edges']:outgoing[edge['from']].append(edge)
    evidence_affected=set(changed_node_ids);pending=list(changed_node_ids)
    while pending:
        for edge in outgoing[pending.pop(0)]:
            if edge['kind']=='evidence' and edge['to'] not in evidence_affected:
                evidence_affected.add(edge['to']);pending.append(edge['to'])
    order_recheck=set();pending=list(evidence_affected);seen=set(pending)
    while pending:
        current=pending.pop(0)
        for edge in outgoing[current]:
            child=edge['to']
            if edge['kind']=='order' or current in order_recheck:
                if child not in evidence_affected:order_recheck.add(child)
                if child not in seen:seen.add(child);pending.append(child)
            elif child in evidence_affected and child not in seen:
                seen.add(child);pending.append(child)
    return dict(changedNodeIds=[key for key in ids if key in changed_node_ids],
                evidenceAffectedNodeIds=[key for key in ids if key in evidence_affected],
                orderRecheckNodeIds=[key for key in ids if key in order_recheck],
                unaffectedNodeIds=[key for key in ids if key not in evidence_affected|order_recheck],
                executionEligible=False,actionsSelected=[])
