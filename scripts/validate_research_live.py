"""Read-only AirSim integration check. Requires START_RESEARCH; never moves the UAV."""
import json
import hashlib
from pathlib import Path
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:5174'
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api(route, data=None):
    req = urllib.request.Request(BASE + route,
        data=None if data is None else json.dumps(data).encode('utf-8'),
        headers={'Content-Type': 'application/json'})
    with HTTP.open(req, timeout=20) as response:
        return json.load(response)


def main():
    assert api('/api/runtime/bridge')['researchMode'] is True
    health = api('/api/runtime/health')
    assert health['capabilities']['flight'] is False
    if health['activeMissionId']:
        raise RuntimeError('已有运行任务，验证未启动新采集。')
    mission = api('/api/runtime/missions', dict(text='检查施工路口，不要降落', parser='offline',
                  mode='shadow', budget=dict(maxObservations=3, maxSeconds=60)))
    mid = mission['id']
    first = api('/api/runtime/missions/' + mid + '/start', {})
    again = api('/api/runtime/missions/' + mid + '/start', {})
    assert first['runId'] == again['runId']
    deadline = time.monotonic() + 70
    while time.monotonic() < deadline:
        record = api('/api/runtime/missions/' + mid)
        if record['state'] not in ('running', 'paused'):
            break
        time.sleep(.5)
    else:
        raise RuntimeError('等待只读采集超时；请读取任务状态，不自动中止其他工作。')
    events = api('/api/runtime/missions/' + mid + '/events')['events']
    packets = [e['payload'] for e in events if e['eventType'] == 'observation_captured']
    assert record['state'] == 'unconfirmed', record
    assert len(packets) == record['observationCount'] == 3
    assert all(p['sourceMode'] == 'airsim_live' and p['missionId'] == mid and p['runId'] == first['runId'] for p in packets)
    for packet in packets:
        assert hashlib.sha256(Path(packet['imageRef']).read_bytes()).hexdigest() == packet['sha256']
        assert packet['depth']['available']
        image_url = BASE + '/api/runtime/missions/' + mid + '/observations/' + packet['observationId'] + '/image'
        with HTTP.open(image_url) as image:
            assert hashlib.sha256(image.read()).hexdigest() == packet['sha256']
    report = api('/api/runtime/missions/' + mid + '/report')
    assert report['result']['mission_success'] == 'unknown'
    assert report['costs']['modelUsage'] is None
    assert len({p['sensorTimestampNs'] for p in packets}) == len(packets)
    result = dict(passed=True, missionId=mid, runId=first['runId'], observations=len(packets),
                  frameSizes=[[p['intrinsics']['width'],p['intrinsics']['height']] for p in packets],
                  depthSizes=[[p['depth']['width'],p['depth']['height']] for p in packets],
                  sensorSkewNs=[p['sensorSkewNs'] for p in packets],
                  landedStates=[p['landedState'] for p in packets],
                  navigationAndInspection='not_executed', modelRequests=0,
                  scope='same-session read-only collection, not independent flight trials')
    output = ROOT / 'research/mainline_20261020/validation_20261023'
    output.mkdir(exist_ok=True)
    (output / 'live-readonly.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
