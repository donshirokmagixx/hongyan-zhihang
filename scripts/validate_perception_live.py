"""Real RGBD/model integration, read-only; no flight, LLM, training or accuracy claims."""
import hashlib
import json
from pathlib import Path
import sys
import time
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from autms_runtime.dataset import export_rows
from autms_runtime.geometry import project
from autms_runtime.replay import audit
from autms_runtime.store import Store

BASE='http://127.0.0.1:5174'
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api(route,data=None):
    req=urllib.request.Request(BASE+route,data=None if data is None else json.dumps(data).encode(),
                               headers={'Content-Type':'application/json'})
    with HTTP.open(req,timeout=110) as response:
        return json.load(response)


def main():
    health=api('/api/runtime/health')
    if health['activeMissionId']:
        raise RuntimeError('已有运行任务，未启动新采集。')
    vision=api('/api/runtime/perception')
    assert vision['available'] and {'openclip','grounding_dino'}<=set(vision['models'])
    m=api('/api/runtime/missions',dict(text='检查施工路口，不要降落',parser='offline',mode='shadow',
                                    budget=dict(maxObservations=3,maxSeconds=120)))
    mid=m['id']
    output=ROOT/'research/mainline_20261020/validation_20261023'/mid
    output.mkdir(parents=True,exist_ok=True)
    def progress(stage, **detail):
        (output/'progress.json').write_text(json.dumps(dict(missionId=mid,stage=stage,
            updatedAt=time.strftime('%Y-%m-%dT%H:%M:%S%z'),**detail),ensure_ascii=False,indent=2),encoding='utf-8')
    progress('starting_readonly_capture')
    api('/api/runtime/missions/'+mid+'/start',{})
    deadline=time.monotonic()+130
    while time.monotonic()<deadline:
        m=api('/api/runtime/missions/'+mid)
        if m['state'] not in ('running','paused'):
            break
        time.sleep(.5)
    assert m['state']=='unconfirmed',m
    events=api('/api/runtime/missions/'+mid+'/events')['events']
    packets=[e['payload'] for e in events if e['eventType']=='observation_captured']
    assert len(packets)==3
    progress('checking_sensor_profile',observations=len(packets))
    for packet in packets:
        assert [packet['intrinsics'][k] for k in ('width','height')]==[640,360]
        assert [packet['depth'][k] for k in ('width','height')]==[640,360]
        assert packet['geometryInputCheck']['eligible'],packet['geometryInputCheck']
        assert packet['landedState']==0
    latest=packets[-1]
    endpoint='/api/runtime/missions/'+mid+'/analyze'
    point=api(endpoint,dict(backend='geometry',pixel=[320,270],mode='historical'))
    reprojection=project(point['diagnosticWorldPointNed'],latest)
    assert abs(reprojection['u']-320)<1e-6 and abs(reprojection['v']-270)<1e-6
    encodings=[]
    for packet in packets:
        progress('openclip_inference',observationId=packet['observationId'],completed=len(encodings))
        result=api(endpoint,dict(backend='openclip',observationId=packet['observationId'],mode='historical',
                   queries=['a city street','a rooftop with solar panels','a fountain']))
        assert result['featureDimension']==512 and len(result['feature'])==512
        assert abs(sum(v*v for v in result['feature'])-1)<1e-4
        assert not result['controlEligible'] and result['visualGoalVerified']=='unknown'
        encodings.append(dict(observationId=result['observationId'],elapsedMs=result['elapsedMs'],
                              encoderVersion=result['encoderVersion'],ranking=result['rankedTextCandidates']))
        print(json.dumps({'backend':'openclip','observation':packet['observationId'],'elapsedMs':result['elapsedMs']}),flush=True)
    progress('grounding_dino_inference',completedEncodings=len(encodings))
    detected=api(endpoint,dict(backend='grounding_dino',mode='historical',queries=['building','tree']))
    assert isinstance(detected['detections'],list) and not detected['controlEligible']
    store=Store(ROOT/'research/mainline_20261020/runtime_data')
    replay=audit(store,mid)
    assert replay['passed'],replay
    rows=export_rows(store,mid,route_group='city-ground-session-20261023-rgbd640')
    assert len(rows)==3 and all(row['split']=='unassigned' and row['futureEvidenceLabel'] is None for row in rows)
    progress('exporting_and_auditing')
    (output/'features-unassigned.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
    settings=Path.home()/'Documents/AirSim/settings.json'
    launch=json.loads((ROOT/'demo_logs/latest.json').read_text(encoding='utf-8'))
    unchanged=hashlib.sha256(settings.read_bytes()).hexdigest()==launch['global_settings_sha256']
    assert unchanged
    report=api('/api/runtime/missions/'+mid+'/report')
    assert report['result']['mission_success']=='unknown'
    result=dict(passed=True,missionId=mid,runId=m['runId'],runtimeVersion=health['version'],
        observations=3,rgbAndDepth=[640,360],sensorSkewNs=[p['sensorSkewNs'] for p in packets],
        globalSettingsUnchanged=unchanged,geometryReprojection=reprojection,encodings=encodings,
        detector=dict(encoderVersion=detected['encoderVersion'],elapsedMs=detected['elapsedMs'],
                      count=len(detected['detections']),detections=detected['detections']),
        exportedFeatures=len(rows),datasetSplit='unassigned',futureLabels='not_reviewed',
        flightExecuted=False,onlineModelRequests=0,trainedModels=0,
        scope='same-session ground data and frozen-model plumbing, not recognition accuracy or mission success')
    (output/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    (output/'causal-audit.json').write_text(json.dumps(replay,ensure_ascii=False,indent=2),encoding='utf-8')
    progress('passed',runId=m['runId'])
    print(json.dumps(dict(passed=True,missionId=mid,detectedObjects=len(detected['detections']),output=str(output))),flush=True)


if __name__=='__main__':
    main()
