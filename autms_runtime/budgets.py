"""Per-created-mission request and artifact budgets; no control permissions implied."""
LIMITS = {
    'maxObservations': (1,120,6), 'maxSensorFrames': (1,120,6),
    'maxSeconds': (1,900,120), 'maxModelCalls': (1,10,4),
    'maxFeatureEncodes': (0,10,2), 'maxDinoCalls': (0,10,2), 'maxLlmCalls': (0,10,1),
    'maxGeometryCalls': (0,20,10),
    'maxPathChecks': (0,100,20),
    'maxArtifactBytes': (1,268435456,67108864),
}


class BudgetExceeded(ValueError):
    pass


class StorageBudgetExceeded(BudgetExceeded):
    pass


def normalize_budget(overrides):
    if not isinstance(overrides, dict):
        raise ValueError('无效 budget')
    for key,value in overrides.items():
        if key not in LIMITS or type(value) is not int or not LIMITS[key][0] <= value <= LIMITS[key][1]:
            raise ValueError('无效预算：' + key)
    if ('maxObservations' in overrides and 'maxSensorFrames' in overrides and
        overrides['maxObservations'] != overrides['maxSensorFrames']):
        raise ValueError('maxObservations 兼容字段必须与 maxSensorFrames 一致')
    budget = {key:overrides.get(key,default) for key,(_,_,default) in LIMITS.items()}
    frames = overrides.get('maxSensorFrames', overrides.get('maxObservations',6))
    budget.update(maxObservations=frames, maxSensorFrames=frames)
    return budget


def initial_usage(online=False):
    return dict(sensorFrameRequests=0,sensorFramesPersisted=0,acceptedObservations=0,
        discardedObservations=0,captureFailures=0,featureEncodeRequests=0,dinoRequests=0,
        llmRequests=int(online),geometryRequests=0,pathCheckRequests=0,perceptionRequests=0,perceptionFailures=0,artifactBytes=0)


def reserve(usage, budget, resource):
    result = dict(usage)
    if resource == 'sensor':
        if result['sensorFrameRequests'] >= budget['maxSensorFrames']:
            raise BudgetExceeded('sensor_frame_budget_exhausted')
        if result['artifactBytes'] >= budget['maxArtifactBytes']:
            raise StorageBudgetExceeded('artifact_budget_exhausted')
        result['sensorFrameRequests'] += 1
    elif resource in ('openclip','grounding_dino'):
        field,limit = ('featureEncodeRequests','maxFeatureEncodes') if resource=='openclip' else ('dinoRequests','maxDinoCalls')
        if result[field] >= budget[limit]:
            raise BudgetExceeded(limit+'_exhausted')
        if sum(result[k] for k in ('featureEncodeRequests','dinoRequests','llmRequests')) >= budget['maxModelCalls']:
            raise BudgetExceeded('model_call_budget_exhausted')
        result[field] += 1
        result['perceptionRequests'] += 1
    elif resource == 'path_check':
        if result['pathCheckRequests']>=budget['maxPathChecks']:
            raise BudgetExceeded('maxPathChecks_exhausted')
        result['pathCheckRequests']+=1
    elif resource == 'geometry':
        if result['geometryRequests'] >= budget['maxGeometryCalls']:
            raise BudgetExceeded('maxGeometryCalls_exhausted')
        result['geometryRequests'] += 1
        result['perceptionRequests'] += 1
    else:
        raise ValueError('Unknown budget resource')
    return result
