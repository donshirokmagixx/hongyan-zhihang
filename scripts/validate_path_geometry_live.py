"""Read-only P1.4 preservation/evidence audit. Never starts capture, inference or motion."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from autms_runtime.process_identity import ProcessHandle
DATA=ROOT/'research/mainline_20261020/runtime_data'
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get(route,port=5180):
    with HTTP.open('http://127.0.0.1:'+str(port)+route,timeout=6) as response: return json.load(response)


def digest(value): return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode('utf-8')).hexdigest()


def snapshot():
    services=dict(runtime=get('/api/runtime/health'),executor=get('/api/executor/health',5182),
        perception=get('/api/perception/health',5181))
    if any(Path(value.get('workspace','')).resolve()!=ROOT for value in services.values()):
        raise RuntimeError('Audit service workspace identity mismatch')
    telemetry=services['executor']['telemetry']
    if (services['runtime'].get('activeMissionId') or services['runtime'].get('captureRecoveryPending') or
        services['executor'].get('diagnosticId') or services['executor'].get('quarantined') or
        telemetry.get('landed') is not True or telemetry.get('apiControl') is not False):
        raise RuntimeError('Only idle, grounded, released services may be audited')
    with sqlite3.connect((DATA/'runtime.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        missions={mid:digest(data) for mid,data in db.execute('SELECT id,data FROM missions')}
        events={str(row[0]):digest(row) for row in db.execute('SELECT seq,mission_id,time,kind,payload FROM events')}
        diagnostics={did:digest(data) for did,data in db.execute('SELECT id,data FROM execution_diagnostics')}
        leases=db.execute('SELECT COUNT(*) FROM control_lease').fetchone()[0]
    artifacts={str(file.relative_to(DATA)):hashlib.sha256(file.read_bytes()).hexdigest()
        for file in (DATA/'missions').glob('*/observations/**/*') if file.is_file()}
    command="$autmsConnection=Get-NetTCPConnection -State Listen -LocalPort 41451 -ErrorAction Stop | Select-Object -First 1; Get-CimInstance Win32_Process -Filter \"ProcessId=$($autmsConnection.OwningProcess)\" | Select-Object ProcessId,CreationDate,ExecutablePath | ConvertTo-Json -Compress"
    scene=json.loads(subprocess.check_output(['powershell.exe','-NoProfile','-Command',command],
        creationflags=subprocess.CREATE_NO_WINDOW,encoding='utf-8',errors='replace'))
    with ProcessHandle(services['perception']['pid']) as handle:
        perception_identity=handle.identity()
    return dict(services=services,scene=scene,perceptionProcessIdentity=perception_identity,missions=missions,events=events,diagnostics=diagnostics,
        artifactHashes=artifacts,leaseCount=leases,scope='read_only_sql_http_and_scene_process_identity')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',required=True)
    parser.add_argument('--baseline',action='store_true')
    parser.add_argument('--mission-id')
    args=parser.parse_args()
    folder=Path(args.output).resolve()
    folder.mkdir(parents=True,exist_ok=True)
    current=snapshot()
    if args.baseline:
        file=folder/'baseline.json'
        if file.exists(): raise RuntimeError('Refusing to overwrite preservation baseline')
        file.write_text(json.dumps(current,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(dict(baselineSaved=True,missions=len(current['missions']),events=len(current['events']),artifacts=len(current['artifactHashes']))))
        return
    before=json.loads((folder/'baseline.json').read_text(encoding='utf-8'))
    checks={key:all(current[key].get(k)==v for k,v in before[key].items()) for key in ('missions','events','diagnostics','artifactHashes')}
    checks.update(sceneUnchanged=current['scene']==before['scene'],perceptionPidUnchanged=
        current['services']['perception']['pid']==before['services']['perception']['pid'],
        perceptionPredatesBaseline=(int(current['perceptionProcessIdentity']['creationTicks'])-116444736000000000)/10_000_000 < (folder/'baseline.json').stat().st_mtime,
        versionsReady=all(current['services'][key]['version']=='0.4.4' for key in ('runtime','executor')),
        controlReleased=current['leaseCount']==0)
    if args.mission_id:
        report=get('/api/runtime/missions/'+args.mission_id+'/report')
        timeline=get('/api/runtime/missions/'+args.mission_id+'/events')['events']
        mission=report['mission']
        paths=[e['payload'] for e in timeline if e['eventType']=='path_check_completed']
        packets=[e['payload'] for e in timeline if e['eventType']=='observation_captured']
        checks.update(realFrames=len(packets)==3 and mission['usage']['sensorFrameRequests']==3,
            oneExitedWorker=mission['captureSession']['processStarts']==1 and mission['captureSession']['exitConfirmed'],
            unknownCandidate=any(p['startSource']=='hypothetical' and p['geometryState']=='unknown' for p in paths),
            groundBodyBlocked=any(p['startSource']=='recorded_body' and p['geometryState']=='blocked' for p in paths),
            pathCostMatches=len(paths)==mission['usage']['pathCheckRequests'],
            noMotionOrSuccess=all(p['controlApplied'] is False and p['executionEligible'] is False for p in paths) and report['result']['mission_success']=='unknown')
        (folder/'mission_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        (folder/'mission_events.json').write_text(json.dumps(timeline,ensure_ascii=False,indent=2),encoding='utf-8')
    result=dict(passed=all(checks.values()),checks=checks,after=current,counts=dict(missions=len(current['missions']),events=len(current['events']),artifacts=len(current['artifactHashes'])))
    (folder/'preservation_and_live_audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dict(passed=result['passed'],checks=checks,counts=result['counts'])))
    if not result['passed']: raise RuntimeError('Read-only preservation/evidence audit failed')


if __name__=='__main__': main()
