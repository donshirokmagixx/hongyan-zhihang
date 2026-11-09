"""Synthetic evidence/dependency checks only: no real labels, simulator or models."""
import copy
import random
import unittest

from autms_runtime.task_evidence import validate_graph,evaluate_graph,repair_impact


SOURCE=dict(kind='synthetic_fixture',id='fixture-task',runId='fixture-run')
BINDINGS=dict(taskVersion=1,sensorVersion='sensor-one')
AS_OF='2026-11-06T00:00:10+00:00'


def node(identifier='target',scope='historical_fact',calibrated=False,hard=False,bindings=None):
    return dict(nodeId=identifier,label='Synthetic '+identifier,predicate='synthetic_predicate',
        temporalScope=scope,requiresCalibration=calibrated,hardConstraint=hard,
        requiredBindings=['taskVersion','sensorVersion'] if bindings is None else bindings)


def graph(nodes=None,edges=None,required=None):
    nodes=[node()] if nodes is None else nodes
    return dict(schemaVersion='1.0',graphId='synthetic-graph',source=copy.deepcopy(SOURCE),nodes=nodes,
        edges=[] if edges is None else edges,requiredNodeIds=[n['nodeId'] for n in nodes] if required is None else required)


def evidence(identifier='proof-one',target='target',**changes):
    value=dict(evidenceId=identifier,nodeId=target,source=copy.deepcopy(SOURCE),bindings=copy.deepcopy(BINDINGS),
        verdict='satisfied',authority='verified_execution',occurredAt='2026-11-06T00:00:01+00:00',
        availableAt='2026-11-06T00:00:02+00:00')
    value.update(changes)
    return value


def context(**changes):
    value=dict(source=copy.deepcopy(SOURCE),bindings=copy.deepcopy(BINDINGS));value.update(changes)
    return value


def evaluate(g=None,items=None,ctx=None,cutoff=AS_OF):
    return evaluate_graph(graph() if g is None else g,[evidence()] if items is None else items,
        context() if ctx is None else ctx,cutoff)


def by_id(value):return {n['nodeId']:n for n in value['nodes']}


class TaskEvidenceTests(unittest.TestCase):
    def test_verified_procedural_fact_can_be_satisfied_without_control_or_completion_authority(self):
        value=evaluate()
        self.assertEqual(value['overallState'],'satisfied');self.assertEqual(value['missingNodeIds'],[])
        self.assertFalse(value['executionEligible']);self.assertFalse(value['acceptedAsCompletionEvidence'])
        self.assertEqual(value['nodes'][0]['acceptedEvidenceIds'],['proof-one'])

    def test_historical_fact_survives_the_end_of_its_original_observation_window(self):
        item=evidence(validUntil='2026-11-06T00:00:03Z')
        value=evaluate(items=[item],cutoff='2026-11-07T12:00:00+08:00')
        self.assertEqual(value['nodes'][0]['state'],'satisfied')

    def test_current_state_expires_at_the_exact_boundary_and_requires_a_window(self):
        g=graph([node(scope='current_state')])
        for changes in ({},{'validUntil':AS_OF},{'validUntil':'2026-11-06T00:00:09Z'}):
            with self.subTest(changes=changes):self.assertEqual(evaluate(g,[evidence(**changes)])['overallState'],'unknown')
        self.assertEqual(evaluate(g,[evidence(validUntil='2026-11-06T00:00:11Z')])['overallState'],'satisfied')

    def test_same_instant_in_another_timezone_is_compared_correctly(self):
        g=graph([node(scope='current_state')])
        value=evaluate(g,[evidence(validUntil='2026-11-06T08:00:10+08:00')])
        self.assertEqual(value['overallState'],'unknown')
        self.assertIn('evidence_expired',value['nodes'][0]['rejectedEvidence'][0]['reasons'])

    def test_late_available_result_cannot_enter_an_earlier_prefix(self):
        value=evaluate(items=[evidence(availableAt='2026-11-06T00:00:11Z')])
        self.assertEqual(value['overallState'],'unknown')
        self.assertIn('not_available_at_as_of',value['nodes'][0]['rejectedEvidence'][0]['reasons'])

    def test_future_occurrence_and_reversed_availability_are_not_evidence(self):
        for item in [evidence(occurredAt='2026-11-06T00:00:11Z',availableAt='2026-11-06T00:00:12Z'),
                     evidence(occurredAt='2026-11-06T00:00:03Z',availableAt='2026-11-06T00:00:02Z')]:
            with self.subTest(item=item):self.assertEqual(evaluate(items=[item])['overallState'],'unknown')

    def test_prediction_and_diagnostic_cannot_assert_success_or_violation(self):
        for authority in ('prediction','diagnostic'):
            for verdict in ('satisfied','violated'):
                with self.subTest(authority=authority,verdict=verdict):
                    value=evaluate(graph([node(hard=True)]),[evidence(authority=authority,verdict=verdict)])
                    self.assertEqual(value['overallState'],'unknown');self.assertEqual(value['violatedNodeIds'],[])

    def test_semantic_positive_and_negative_both_require_calibration(self):
        g=graph([node(calibrated=True)])
        for verdict in ('satisfied','violated'):
            for changes in ({'authority':'verified_artifact'},
                            {'authority':'calibrated_verifier'},
                            {'authority':'calibrated_verifier','verifierVersion':'one','calibrationVersion':''},
                            {'authority':'calibrated_verifier','verifierVersion':None,'calibrationVersion':'one'}):
                with self.subTest(verdict=verdict,changes=changes):
                    self.assertEqual(evaluate(g,[evidence(verdict=verdict,**changes)])['overallState'],'unknown')

    def test_calibrated_source_versions_support_the_declared_predicate(self):
        g=graph([node(calibrated=True)])
        for verdict in ('satisfied','violated'):
            item=evidence(authority='calibrated_verifier',verdict=verdict,verifierVersion='verifier-v1',
                calibrationVersion='calibration-v1',artifactRefs=[dict(kind='synthetic',ref='fixture-only',sha256='a'*64)])
            with self.subTest(verdict=verdict):self.assertEqual(evaluate(g,[item])['overallState'],verdict)

    def test_a_claimed_calibrated_authority_cannot_omit_its_versions_even_for_procedural_nodes(self):
        value=evaluate(items=[evidence(authority='calibrated_verifier')])
        self.assertEqual(value['overallState'],'unknown')
        self.assertIn('verifier_versions_required',value['nodes'][0]['rejectedEvidence'][0]['reasons'])

    def test_exact_source_kind_id_and_run_are_required(self):
        for key in ('kind','id','runId'):
            item=evidence();item['source'][key]='other'
            with self.subTest(key=key):self.assertEqual(evaluate(items=[item])['overallState'],'unknown')
        wrong=context();wrong['source']['runId']='other'
        with self.assertRaises(ValueError):evaluate(ctx=wrong)

    def test_unassigned_run_does_not_gain_positive_evidence(self):
        g=graph();g['source']['runId']=None
        item=evidence();item['source']['runId']=None
        ctx=context();ctx['source']['runId']=None
        self.assertEqual(evaluate(g,[item],ctx)['overallState'],'unknown')

    def test_only_explicit_required_bindings_are_compared(self):
        item=evidence();item['bindings']['unrelatedPlan']=99
        ctx=context();ctx['bindings']['unrelatedPlan']=1
        self.assertEqual(evaluate(items=[item],ctx=ctx)['overallState'],'satisfied')

    def test_binding_values_are_type_sensitive_including_nested_values(self):
        for actual,expected in [(True,1),(1.0,1),({'epoch':True},{'epoch':1}),([True],[1])]:
            item=evidence(bindings=dict(taskVersion=actual,sensorVersion='sensor-one'))
            ctx=context(bindings=dict(taskVersion=expected,sensorVersion='sensor-one'))
            with self.subTest(actual=actual,expected=expected):self.assertEqual(evaluate(items=[item],ctx=ctx)['overallState'],'unknown')

    def test_missing_or_empty_required_binding_is_never_a_wildcard(self):
        for missing in (None,'',{},[], '   '):
            item=evidence();item['bindings']['sensorVersion']=missing
            with self.subTest(missing=missing):self.assertEqual(evaluate(items=[item])['overallState'],'unknown')
        item=evidence();item['bindings'].pop('sensorVersion')
        self.assertEqual(evaluate(items=[item])['overallState'],'unknown')
        self.assertEqual(evaluate(ctx=context(bindings={}))['overallState'],'unknown')

    def test_opposite_credible_facts_conflict_without_latest_wins(self):
        value=evaluate(items=[evidence(),evidence('later',verdict='violated',occurredAt='2026-11-06T00:00:03Z',availableAt='2026-11-06T00:00:04Z')])
        self.assertEqual(value['nodes'][0]['factState'],'unknown')
        self.assertIn('conflicting_evidence',value['nodes'][0]['reasons'])
        self.assertEqual(value['nodes'][0]['acceptedEvidenceIds'],['proof-one','later'])

    def test_hard_constraint_violation_cannot_be_erased_by_a_later_positive(self):
        g=graph([node(hard=True)])
        value=evaluate(g,[evidence(verdict='violated'),evidence('later',occurredAt='2026-11-06T00:00:03Z',availableAt='2026-11-06T00:00:04Z')])
        self.assertEqual(value['overallState'],'violated');self.assertEqual(value['violatedNodeIds'],['target'])

    def test_omitting_a_hard_constraint_from_required_ids_cannot_bypass_it(self):
        g=graph([node('goal'),node('constraint',hard=True)],required=['goal'])
        value=evaluate(g,[evidence(target='goal')])
        self.assertEqual(value['overallState'],'unknown');self.assertIn('constraint',value['missingNodeIds'])
        value=evaluate(g,[evidence(target='goal'),evidence('violation','constraint',verdict='violated')])
        self.assertEqual(value['overallState'],'violated')

    def test_hard_constraint_violation_remains_visible_when_its_dependency_is_unknown(self):
        g=graph([node('parent'),node('constraint',hard=True)],
            edges=[{'from':'parent','to':'constraint','kind':'evidence'}])
        value=evaluate(g,[evidence(target='constraint',verdict='violated')])
        self.assertEqual(by_id(value)['constraint']['state'],'violated')

    def test_evidence_dependency_blocks_promotion_but_keeps_independent_fact_state(self):
        g=graph([node('parent'),node('target')],edges=[{'from':'parent','to':'target','kind':'evidence'}])
        value=evaluate(g,[evidence()])
        self.assertEqual(by_id(value)['target']['state'],'blocked')
        self.assertEqual(by_id(value)['target']['factState'],'satisfied')
        self.assertEqual(evaluate(g,[evidence(),evidence('parent-proof','parent')])['overallState'],'satisfied')

    def test_order_dependency_uses_actual_occurrence_and_preserves_fact_on_bad_order(self):
        g=graph([node('parent'),node('target')],edges=[{'from':'parent','to':'target','kind':'order'}])
        parent=evidence('parent-proof','parent',occurredAt='2026-11-06T00:00:03Z',availableAt='2026-11-06T00:00:04Z')
        value=evaluate(g,[evidence(),parent])
        self.assertEqual(by_id(value)['target']['state'],'blocked');self.assertEqual(by_id(value)['target']['factState'],'satisfied')
        self.assertIn('order_not_satisfied',by_id(value)['target']['reasons'])

    def test_later_real_fact_can_satisfy_order_without_deleting_an_earlier_fact(self):
        g=graph([node('parent'),node('target')],edges=[{'from':'parent','to':'target','kind':'order'}])
        items=[evidence(),evidence('parent-proof','parent',occurredAt='2026-11-06T00:00:03Z',availableAt='2026-11-06T00:00:04Z'),
               evidence('ordered-proof',occurredAt='2026-11-06T00:00:05Z',availableAt='2026-11-06T00:00:06Z')]
        value=evaluate(g,items)
        self.assertEqual(value['overallState'],'satisfied')
        self.assertEqual(by_id(value)['target']['occurredAt'],'2026-11-06T00:00:05+00:00')
        self.assertEqual(by_id(value)['target']['acceptedEvidenceIds'],['proof-one','ordered-proof'])

    def test_equal_order_timestamps_are_allowed_and_unknown_parent_blocks(self):
        g=graph([node('parent'),node('target')],edges=[{'from':'parent','to':'target','kind':'order'}])
        self.assertEqual(evaluate(g,[evidence(),evidence('parent-proof','parent')])['overallState'],'satisfied')
        self.assertEqual(by_id(evaluate(g,[evidence()]))['target']['state'],'blocked')

    def test_output_order_is_stable_even_when_nodes_are_not_in_topological_order(self):
        g=graph([node('target'),node('parent')],edges=[{'from':'parent','to':'target','kind':'evidence'}])
        value=evaluate(g,[evidence(),evidence('parent-proof','parent')])
        self.assertEqual([n['nodeId'] for n in value['nodes']],['target','parent'])
        self.assertEqual(value['overallState'],'satisfied')

    def test_soft_optional_failure_does_not_fail_an_independent_required_goal(self):
        g=graph([node('goal'),node('optional')],required=['goal'])
        value=evaluate(g,[evidence(target='goal'),evidence('bad','optional',verdict='violated')])
        self.assertEqual(value['overallState'],'satisfied');self.assertEqual(value['violatedNodeIds'],['optional'])

    def test_unknown_verdict_is_not_an_accepted_positive(self):
        value=evaluate(items=[evidence(verdict='unknown')])
        self.assertEqual(value['overallState'],'unknown');self.assertEqual(value['nodes'][0]['acceptedEvidenceIds'],[])

    def test_repair_impact_separates_evidence_invalidation_and_order_recheck(self):
        g=graph([node(x) for x in ('a','b','c','d','independent')],edges=[
            {'from':'a','to':'b','kind':'evidence'}, {'from':'b','to':'c','kind':'order'},
            {'from':'c','to':'d','kind':'evidence'}])
        value=repair_impact(g,['a'])
        self.assertEqual(value['evidenceAffectedNodeIds'],['a','b'])
        self.assertEqual(value['orderRecheckNodeIds'],['c','d'])
        self.assertEqual(value['unaffectedNodeIds'],['independent'])
        self.assertFalse(value['executionEligible']);self.assertEqual(value['actionsSelected'],[])

    def test_repair_impact_merges_multiple_causes_and_handles_no_change(self):
        g=graph([node('a'),node('b'),node('c')],edges=[{'from':'a','to':'b','kind':'order'},{'from':'b','to':'c','kind':'evidence'}])
        value=repair_impact(g,['a','b'])
        self.assertEqual(value['evidenceAffectedNodeIds'],['a','b','c']);self.assertEqual(value['orderRecheckNodeIds'],[])
        self.assertEqual(repair_impact(g,[])['unaffectedNodeIds'],['a','b','c'])
        for changes in (['missing'],['a','a'],None):
            with self.subTest(changes=changes),self.assertRaises(ValueError):repair_impact(g,changes)

    def test_repair_closures_match_path_semantics_across_varied_dags(self):
        rng=random.Random(4021);names=['n'+str(i) for i in range(7)]
        for repeat in range(32):
            edges=[]
            for i,left in enumerate(names):
                for right in names[i+1:]:
                    if rng.random()<.35:edges.append({'from':left,'to':right,'kind':rng.choice(['evidence','order'])})
            g=graph([node(name) for name in names],edges=edges);changed=rng.sample(names,2)
            states={(name,False) for name in changed};pending=list(states)
            while pending:
                current,has_order=pending.pop()
                for edge in edges:
                    if edge['from']!=current:continue
                    state=(edge['to'],has_order or edge['kind']=='order')
                    if state not in states:states.add(state);pending.append(state)
            expected_evidence={key for key,ordered in states if not ordered}
            expected_order={key for key,ordered in states if ordered}-expected_evidence
            value=repair_impact(g,changed)
            with self.subTest(repeat=repeat):
                self.assertEqual(set(value['evidenceAffectedNodeIds']),expected_evidence)
                self.assertEqual(set(value['orderRecheckNodeIds']),expected_order)
                self.assertEqual(set(value['unaffectedNodeIds']),set(names)-expected_evidence-expected_order)

    def test_cycle_dangling_and_duplicate_graph_identities_are_rejected(self):
        values=[]
        g=graph([node('a'),node('b')]);g['edges']=[{'from':'a','to':'b','kind':'evidence'},{'from':'b','to':'a','kind':'order'}];values.append(g)
        g=graph();g['edges']=[{'from':'target','to':'missing','kind':'evidence'}];values.append(g)
        values.append(graph([node(),node()]))
        g=graph([node('a'),node('b')]);g['edges']=[{'from':'a','to':'b','kind':'evidence'}]*2;values.append(g)
        g=graph();g['requiredNodeIds']=['target','target'];values.append(g)
        for value in values:
            with self.subTest(value=value),self.assertRaises(ValueError):validate_graph(value)

    def test_order_cannot_start_from_an_expiring_current_state(self):
        g=graph([node('a',scope='current_state'),node('b')],edges=[{'from':'a','to':'b','kind':'order'}])
        with self.assertRaises(ValueError):validate_graph(g)

    def test_unknown_fields_boolean_flags_and_empty_binding_names_are_rejected(self):
        values=[]
        g=graph();g['executionEligible']=True;values.append(g)
        g=graph();g['nodes'][0]['requiresCalibration']=1;values.append(g)
        g=graph();g['nodes'][0]['requiredBindings']=[''];values.append(g)
        g=graph();g['nodes'][0]['requiredBindings']=['version','version'];values.append(g)
        g=graph();g['nodes'][0]['extra']='unsupported';values.append(g)
        for value in values:
            with self.subTest(value=value),self.assertRaises(ValueError):validate_graph(value)
        item=evidence();item['trusted']=True
        with self.assertRaises(ValueError):evaluate(items=[item])
        ctx=context();ctx['executionEligible']=True
        with self.assertRaises(ValueError):evaluate(ctx=ctx)

    def test_duplicate_evidence_and_unknown_node_reject_the_whole_input(self):
        with self.assertRaises(ValueError):evaluate(items=[evidence(),evidence()])
        with self.assertRaises(ValueError):evaluate(items=[evidence(target='unknown')])

    def test_malformed_nested_fields_fail_as_validation_errors(self):
        g=graph([node('a'),node('b')],edges=[{'from':[],'to':'b','kind':'evidence'}])
        with self.assertRaises(ValueError):validate_graph(g)
        for changes in ({'authority':[]},{'verdict':{}},{'artifactRefs':None},{'bindings':[]},
                        {'verifierVersion':True}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):evaluate(items=[evidence(**changes)])

    def test_illegal_or_naive_timestamps_are_rejected_without_reading_local_time(self):
        for stamp in ('2026-11-06T00:00:00','2026-13-06T00:00:00Z','2026-11-06T00:00:00+25:00',
                      '2026-11-06T00:00:60Z','2026-11-06T00:00:00.1234567Z',None):
            with self.subTest(stamp=stamp),self.assertRaises(ValueError):evaluate(cutoff=stamp)
            with self.subTest(field='availableAt',stamp=stamp),self.assertRaises(ValueError):evaluate(items=[evidence(availableAt=stamp)])

    def test_expiry_before_occurrence_is_not_a_valid_interval(self):
        value=evaluate(items=[evidence(validUntil='2026-11-06T00:00:00Z')])
        self.assertEqual(value['overallState'],'unknown')
        self.assertIn('invalid_validity_interval',value['nodes'][0]['rejectedEvidence'][0]['reasons'])

    def test_size_limits_apply_before_processing_large_inputs(self):
        with self.assertRaises(ValueError):validate_graph(graph([node('n'+str(i)) for i in range(65)]))
        g=graph([node('a'),node('b')]);g['edges']=[{'from':'a','to':'b','kind':'evidence'}]*257
        with self.assertRaises(ValueError):validate_graph(g)
        with self.assertRaises(ValueError):evaluate(items=[evidence('p'+str(i)) for i in range(513)])

    def test_non_json_or_nonfinite_bindings_are_rejected(self):
        for binding in (float('nan'),float('inf'),object(),{'nested':float('nan')}):
            item=evidence();item['bindings']['sensorVersion']=binding
            with self.subTest(binding=str(binding)),self.assertRaises(ValueError):evaluate(items=[item])

    def test_all_functions_are_pure_and_repeated_projection_is_deterministic(self):
        g=graph([node('a'),node('target')],edges=[{'from':'a','to':'target','kind':'evidence'}])
        items=[evidence(),evidence('parent','a')];ctx=context();before=copy.deepcopy((g,items,ctx))
        validated=validate_graph(g);validated['nodes'][0]['label']='Changed only in returned copy'
        a=evaluate(g,items,ctx);b=evaluate(g,items,ctx);repair_impact(g,['a'])
        self.assertEqual(a,b);self.assertEqual((g,items,ctx),before)


if __name__=='__main__':unittest.main()
