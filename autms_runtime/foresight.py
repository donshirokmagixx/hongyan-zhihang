"""Causal forecast ledger. Only observed, version-matched futures can settle a forecast."""
import math
import uuid
import copy


def feature_error(expected, actual):
    if not expected or len(expected) != len(actual):
        raise ValueError('Feature shape mismatch')
    if not all(math.isfinite(v) for v in expected + actual):
        raise ValueError('Non-finite feature')
    scale = max(math.sqrt(sum(v*v for v in actual)), 1e-6)
    return math.sqrt(sum((x-y)**2 for x, y in zip(expected, actual))) / scale


class ForecastLedger:
    def __init__(self):
        self.pending = []
        self.realized_errors = []

    def issue(self, observation, predicted, target_timestamp_ns, encoder_version, event_type=None, event_id=None):
        cutoff = int(observation['sensorTimestampNs'])
        if target_timestamp_ns <= cutoff:
            raise ValueError('Forecast target must follow the input cutoff')
        feature_error(predicted, predicted)
        if not encoder_version or not observation.get('clockSessionId') or not observation.get('planVersion'):
            raise ValueError('Missing encoder / clock / plan version')
        if event_type and not event_id:
            raise ValueError('Event forecasts require a planned event identity')
        item = dict(forecastId='forecast-' + uuid.uuid4().hex, missionId=observation['missionId'],
                    runId=observation['runId'], taskVersion=observation['taskVersion'],
                    sceneVersion=observation['sceneVersion'], mapVersion=observation['mapVersion'],
                    planVersion=observation['planVersion'], clockSessionId=observation['clockSessionId'],
                    inputObservationId=observation['observationId'], inputCutoffSensorTimestamp=str(cutoff),
                    targetSensorTimestamp=str(target_timestamp_ns), encoderVersion=encoder_version,
                    predictedFeature=list(predicted), eventType=event_type, eventId=event_id, status='pending')
        for key in ('sensorVersion', 'homeVersion', 'runConfigId', 'runConfigDigest', 'commandVersion', 'taskIndex'):
            if key in observation:
                item[key] = observation[key]
        if len(self.pending) >= 128:
            raise ValueError('Forecast queue full; settle or invalidate older forecasts first')
        self.pending.append(item)
        return copy.deepcopy(item)

    def settle(self, observation, feature, encoder_version, event_type=None, event_id=None):
        results = []
        for forecast in self.pending:
            if forecast['status'] != 'pending':
                continue
            fields = ('missionId', 'runId', 'taskVersion', 'sceneVersion', 'mapVersion', 'planVersion', 'clockSessionId')
            if any(forecast[k] != observation.get(k) for k in fields) or forecast['encoderVersion'] != encoder_version:
                continue
            if any(forecast.get(k) != observation.get(k) for k in
                   ('sensorVersion', 'homeVersion', 'runConfigId', 'runConfigDigest', 'commandVersion', 'taskIndex')):
                continue
            timestamp = int(observation['sensorTimestampNs'])
            target = int(forecast['targetSensorTimestamp'])
            if timestamp < target or forecast['eventType'] and forecast['eventType'] != event_type:
                continue
            if forecast['eventType'] and forecast['eventId'] != event_id:
                continue
            if not forecast['eventType'] and timestamp > target + 1_000_000_000:
                forecast['status'] = 'missing_window'
                results.append(dict(forecast, actualObservationId=observation['observationId']))
                continue
            error = feature_error(forecast['predictedFeature'], feature)
            forecast.update(status='realized', error=error, actualObservationId=observation['observationId'])
            self.realized_errors.append(error)
            results.append(dict(forecast))
        self.pending = [f for f in self.pending if f['status'] == 'pending']
        self.realized_errors = self.realized_errors[-32:]
        return results

    def reliability(self):
        if len(self.realized_errors) < 5:
            return dict(state='unknown', count=len(self.realized_errors))
        return dict(state='diagnostic_only', count=len(self.realized_errors),
                    meanRealizedError=sum(self.realized_errors)/len(self.realized_errors))
