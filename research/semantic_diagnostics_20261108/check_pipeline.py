"""Validate actual output completeness and adversarial copies in memory only."""
import copy
from datetime import datetime,timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1];sys.path.insert(0,str(ROOT))
from autms_runtime.semantic_diagnostics import build_development_report
from autms_runtime.semantic_grouping import audit_groups
spec=importlib.util.spec_from_file_location('p21c_actual_pipeline',FOLDER/'pipeline.py')
pipeline=importlib.util.module_from_spec(spec);spec.loader.exec_module(pipeline)
inputs=pipeline.trusted_inputs();audit=pipeline.read(FOLDER/'analysis_v1/group_audit.json')
raw=pipeline.read(FOLDER/'orb_native38_fullframe_v1/raw_results.json')
selector=ROOT/'research/semantic_review_20261106/assistant_review_draft.json'
selected=[row['rowId'] for row in pipeline.read(selector)['rows']]
args=[inputs['manifest'],inputs['labels'],audit,raw,selected,pipeline.sha(inputs['version']/'version.json'),pipeline.sha(selector)]
actual=build_development_report(*args);saved=pipeline.read(FOLDER/'analysis_v1/development_report.json')
assert pipeline.digest(actual)==pipeline.digest(saved)
checks={
    'actual_complete_pair_scope':sum(len(row['rawComparisons']) for row in actual['queries'])==12 and len(actual['queries'])==4,
    'human_labels_are_retained_separately':actual['truthCounts']['selectedRows']==dict(satisfied=18,violated=1,unknown=2),
    'all_model_conditions_remain_unknown':all(state=='unknown' for row in actual['queries'] for state in row['modelConditionVerdicts'].values()),
    'four_queries_not_independent_repeats':actual['grouping']['queryRunCount']==1 and actual['grouping']['framesAreIndependentRepeats'] is False,
    'reference_linked_queries_not_formal_test':all(row['groupIsolation']['sharesReferenceComponent'] and row['groupIsolation']['excludedFromIndependentEvaluation'] for row in actual['queries']),
    'no_fake_formal_zero_error':actual['formalErrorRates'] is None and actual['formalTestEligible'] is False,
    'conservative_group_merge':audit['summary']['hardAssociationComponents']==14 and audit['summary']['conservativeComponents']==13,
    'negative_target_region_does_not_label_blur':next(row for row in actual['queries'] if row['queryId']=='obs-53ff2eb7bc934b4db115c2d95d0cc651')['independentHumanReview']==dict(target_identity='unknown',required_region='violated',image_quality='unknown')}
bad=copy.deepcopy(args);bad[3]['pairs']=[pair for pair in bad[3]['pairs'] if pair['queryId']!='obs-53ff2eb7bc934b4db115c2d95d0cc651'];bad[3]['comparisons']=len(bad[3]['pairs'])
try:build_development_report(*bad)
except ValueError:checks['dropping_real_hard_negative_rejected']=True
else:checks['dropping_real_hard_negative_rejected']=False
bad=copy.deepcopy(args);bad[3]['pairs'][0]['queryImageSha256']='0'*64
try:build_development_report(*bad)
except ValueError:checks['wrong_image_link_rejected']=True
else:checks['wrong_image_link_rejected']=False
observed=copy.deepcopy(inputs['observations']);links=copy.deepcopy(inputs['links']);links[0]['kind']='geometric_overlap'
try:audit_groups(inputs['manifest'],observed,links)
except ValueError:checks['unregistered_cross_run_geometry_rejected']=True
else:checks['unregistered_cross_run_geometry_rejected']=False
assert all(checks.values()),checks
output=FOLDER/'validation';output.mkdir(exist_ok=True)
(output/'actual_pipeline_checks.json').write_text(json.dumps(dict(passed=True,recordedAt=datetime.now(timezone.utc).isoformat(),checks=checks,
    scope='Actual source reports plus corrupted in-memory copies; original files/labels unchanged'),indent=2),encoding='utf-8')
print(json.dumps(dict(passed=True,checks=len(checks))))
