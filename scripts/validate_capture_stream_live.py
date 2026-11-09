"""Explicit read-only RGBD validation against an already running AUTMS service."""
import argparse
import hashlib
import json
from pathlib import Path
import time
import urllib.request


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base', default='http://127.0.0.1:5180')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    folder = Path(args.output)
    folder.mkdir(parents=True, exist_ok=False)
    http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def request(route, data=None):
        req = urllib.request.Request(args.base + '/api/runtime/' + route,
            data=None if data is None else json.dumps(data).encode(), headers={'Content-Type': 'application/json'})
        with http.open(req, timeout=10) as response:
            return json.load(response)
    progress = {'stage': 'precheck', 'mode': 'read_only', 'modelRequests': 0, 'controlRequests': 0}
    def save():
        (folder/'progress.json').write_text(json.dumps(progress, ensure_ascii=False, indent=2), encoding='utf-8')
    save()
    mission = None
    try:
        health = request('health')
        executor = request('executor')
        if (health.get('service') != 'autms-research-runtime' or health.get('activeMissionId') or
            executor.get('activeDiagnosticId') or not executor.get('executor',{}).get('telemetry',{}).get('landed')):
            raise RuntimeError('Runtime/executor is not idle and grounded')
        progress.update(runtimeVersion=health['version'], beforeExecutor=executor['executor'])
        mission = request('missions', dict(text='检查施工路口，不要降落', parser='offline',
            mode='shadow', budget=dict(maxObservations=3, maxSeconds=90)))
        progress.update(missionId=mission['id'], stage='mission_created')
        save()
        started = time.monotonic()
        request('missions/'+mission['id']+'/start', {})
        progress.update(stage='collecting')
        save()
        while time.monotonic()-started < 110:
            mission = request('missions/'+mission['id'])
            progress.update(state=mission['state'], observations=mission['observationCount'])
            save()
            if mission['state'] not in ('running','paused') and request('health').get('activeMissionId') is None:
                break
            time.sleep(.25)
        else:
            raise RuntimeError('Capture did not terminate in time')
        events = request('missions/'+mission['id']+'/events')['events']
        packets = [e['payload'] for e in events if e['eventType']=='observation_captured']
        after = request('executor')['executor']
        checks = dict(threeObservations=len(packets)==3, unconfirmed=mission['result']['mission_success']=='unknown',
            bodyAndCameraSeparate=all(p.get('poseSource')=='rgb_image_response' and
                p.get('bodyEstimateBefore',{}).get('available') and p.get('bodyEstimateAfter',{}).get('available') and
                p['bodyEstimateAfter'].get('synchronizedWithImage') is False for p in packets),
            rgbd640=all([p['intrinsics']['width'],p['intrinsics']['height']]==[640,360] and
                [p['depth']['width'],p['depth']['height']]==[640,360] for p in packets),
            configuration=all(p.get('runConfigDigest')==mission['contract']['runConfigDigest'] for p in packets),
            hashes=all(hashlib.sha256(Path(p['imageRef']).read_bytes()).hexdigest()==p['sha256'] and
                hashlib.sha256(Path(p['depthRef']).read_bytes()).hexdigest()==p['depthSha256'] for p in packets),
            groundedAndReleased=after.get('telemetry',{}).get('landed') is True and
                after['telemetry'].get('apiControl') is False)
        result=dict(passed=all(checks.values()),checks=checks,missionId=mission['id'],runId=mission['runId'],
            runtimeVersion=health['version'],elapsedSeconds=time.monotonic()-started,observationCount=len(packets),
            requestDurationMs=[p['requestDurationNs']/1e6 for p in packets],
            stateToImageDeltaMs=[p['bodyEstimateAfter']['timestampDeltaToRgbNs']/1e6 for p in packets],
            report=request('missions/'+mission['id']+'/report'),afterExecutor=after,
            scope='same-session ground read-only RGBD; not target recognition or flight performance')
        (folder/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        progress.update(stage='finished',passed=result['passed'])
        save()
        print(json.dumps({k:result[k] for k in ('passed','missionId','runtimeVersion','elapsedSeconds','checks')},ensure_ascii=False))
        return 0 if result['passed'] else 1
    except Exception as exc:
        progress.update(stage='failed',errorType=type(exc).__name__,error=str(exc))
        if mission and mission.get('state') in ('draft','running','paused'):
            try:
                request('missions/'+mission['id']+'/commands', {'command':'abort'})
                progress['abortRequested']=True
            except Exception:
                progress['abortRequested']=False
        save()
        raise


if __name__=='__main__':
    raise SystemExit(main())
