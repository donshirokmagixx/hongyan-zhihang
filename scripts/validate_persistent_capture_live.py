"""Bounded foreground validation using an isolated store and the existing ground scene."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from autms_runtime import __version__
from autms_runtime.engine import Runtime
from autms_runtime.replay import audit


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output',required=True)
    args = parser.parse_args()
    folder = Path(args.output).resolve()
    folder.mkdir(parents=True,exist_ok=False)
    http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def read(route):
        with http.open('http://127.0.0.1:5180/api/runtime/'+route,timeout=4) as response:
            return json.load(response)
    progress = dict(stage='precheck',runtimeVersion=__version__,controlRequests=0,modelRequests=0)
    def save():
        (folder/'progress.json').write_text(json.dumps(progress,ensure_ascii=False,indent=2),encoding='utf-8')
    save()
    runtime = None
    try:
        baseline = read('health')
        before = read('executor')
        if (baseline.get('activeMissionId') or before.get('activeDiagnosticId') or
            before['executor'].get('quarantined') or not before['executor'].get('telemetry',{}).get('landed') or
            before['executor']['telemetry'].get('apiControl')):
            raise RuntimeError('Existing main runtime and vehicle must be idle, grounded and released')
        main_missions = read('missions')
        runtime = Runtime(ROOT,folder/'runtime_data')
        records = []
        for name,budget in [('three_frame_stream',dict(maxSensorFrames=3,maxSeconds=30)),
                            ('storage_guard',dict(maxSensorFrames=3,maxSeconds=30,maxArtifactBytes=1))]:
            mission = runtime.create(dict(text='检查施工路口，不要降落',parser='offline',mode='shadow',budget=budget))
            progress.update(stage=name,missionId=mission['id'],dataRoot=str(runtime.store.root))
            save()
            started = time.monotonic()
            runtime.start(mission['id'])
            deadline = started+40
            while runtime.store.active() and time.monotonic()<deadline:
                progress['observations'] = runtime.store.get(mission['id'])['observationCount']
                save()
                time.sleep(.1)
            if runtime.store.active():
                raise RuntimeError('Isolated capture did not release its slot')
            report = runtime.report(mission['id'])
            current = report['mission']
            packets = [e['payload'] for e in runtime.store.events(mission['id']) if e['eventType']=='observation_captured']
            common = dict(unconfirmed=current['result']['mission_success']=='unknown',
                oneProcess=current['captureSession']['processStarts']==1,
                bounded=current['captureSession']['queueCapacity']==1 and current['captureSession']['queueOverflows']==0,
                exited=current['captureSession']['exitConfirmed'],causalAudit=audit(runtime.store,mission['id'])['passed'])
            if name=='three_frame_stream':
                common.update(threeAccepted=len(packets)==3 and current['usage']['acceptedObservations']==3,
                    threeRequests=current['usage']['sensorFrameRequests']==3,
                    rgbd640=all(p['intrinsics']['width']==640 and p['intrinsics']['height']==360 for p in packets),
                    bodyAvailable=all(p['bodyEstimateBefore']['available'] and p['bodyEstimateAfter']['available'] for p in packets),
                    byteAccounting=current['usage']['artifactBytes']==sum(p['artifactBytes'] for p in packets),
                    hashes=all(hashlib.sha256(Path(p['imageRef']).read_bytes()).hexdigest()==p['sha256'] and
                        hashlib.sha256(Path(p['depthRef']).read_bytes()).hexdigest()==p['depthSha256'] for p in packets))
            else:
                common.update(noArtifact=current['usage']['artifactBytes']==0 and len(packets)==0,
                    stoppedAtOneRequest=current['usage']['sensorFrameRequests']==1 and current['usage']['captureFailures']==1,
                    budgetStop=current['state']=='unconfirmed')
            result = dict(case=name,passed=all(common.values()),checks=common,report=report,
                elapsedSeconds=time.monotonic()-started,requestDurationMs=[p['requestDurationNs']/1e6 for p in packets])
            (folder/(name+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            records.append(result)
            if not result['passed']:
                raise RuntimeError('Live case failed: '+name)
        after = read('executor')
        checks = dict(casesPassed=all(r['passed'] for r in records),
            mainServiceSameInstance=read('health')['instanceId']==baseline['instanceId'],
            mainRecordsUnchanged=read('missions')==main_missions,
            vehicleStillGrounded=after['executor']['telemetry']['landed'] is True and
                after['executor']['telemetry']['apiControl'] is False)
        result = dict(passed=all(checks.values()),checks=checks,runtimeVersion=__version__,
            liveMainVersion=baseline['version'],cases=[dict(case=r['case'],elapsedSeconds=r['elapsedSeconds'],
                missionId=r['report']['mission']['id']) for r in records],beforeExecutor=before,afterExecutor=after,
            scope='isolated store; same-session ground RGBD only; no target recognition or flight evaluation')
        (folder/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        progress.update(stage='finished',passed=result['passed'])
        save()
        print(json.dumps({key:result[key] for key in ('passed','checks','runtimeVersion','liveMainVersion','cases')},ensure_ascii=False))
        return 0 if result['passed'] else 1
    except Exception as exc:
        progress.update(stage='failed',errorType=type(exc).__name__,error=str(exc))
        save()
        raise
    finally:
        if runtime:
            runtime.close()


if __name__=='__main__':
    raise SystemExit(main())
