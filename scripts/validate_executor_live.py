"""Explicit local AirSim flight diagnostic. heartbeat_loss terminates the owned runtime only."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from autms_runtime.store import Store
from autms_runtime.executor import TERMINAL

HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api(route,payload=None):
    req=urllib.request.Request('http://127.0.0.1:5174/api/runtime/'+route,
        data=None if payload is None else json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
    with HTTP.open(req,timeout=8) as response:
        return json.load(response)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--case',choices=('normal','heartbeat_loss'),default='normal')
    args=parser.parse_args()
    folder=ROOT/'research/mainline_20261020/validation_20261023'/('executor_'+args.case+'_'+time.strftime('%H%M%S'))
    folder.mkdir(parents=True,exist_ok=False)
    progress=dict(case=args.case,scope='local simulation in-place flight; not an inspection task')
    def save(stage,**fields):
        progress.update(stage=stage,updatedAt=time.strftime('%Y-%m-%dT%H:%M:%S%z'),**fields)
        (folder/'progress.json').write_text(json.dumps(progress,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(dict(stage=stage,**fields),ensure_ascii=False),flush=True)
    try:
        h=api('health')
        execution=api('executor')
        assert h['workspace']==str(ROOT) and h['version']=='0.4.0' and not h['activeMissionId']
        e=execution['executor']
        assert e['available'] and e['connected'] and not e['quarantined'] and not execution['activeDiagnosticId'],e
        assert e['telemetry']['landed'] and not e['telemetry']['apiControl']
        if args.case=='heartbeat_loss':
            # Inspect the invocation before takeoff; starting PowerShell during the
            # short hover can delay termination until descent has already started.
            pid=int(h['pid'])
            result=subprocess.run(['powershell.exe','-NoProfile','-Command',
                "(Get-CimInstance Win32_Process -Filter 'ProcessId="+str(pid)+"').CommandLine | ConvertTo-Json"],
                capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=8,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            command=json.loads(result.stdout)
            assert 'autms_runtime.server' in command and str(ROOT).lower() in command.lower()
        save('preflight_passed',runtimePid=h['pid'],runtimeInstance=h['instanceId'])
        record=api('executor/diagnostics',dict(kind='in_place_takeoff_hover_land_v1'))
        did=record['id']
        save('diagnostic_started',diagnosticId=did)
        store=Store(ROOT/'research/mainline_20261020/runtime_data')
        deadline=time.monotonic()+65
        killed=False
        last_phase=None
        while time.monotonic()<deadline:
            current=store.diagnostic(did)
            if current['state']!=last_phase:
                last_phase=current['state']
                save('observed_phase',phase=last_phase,reason=current.get('reason'))
            if args.case=='heartbeat_loss' and not killed and current['state']=='hovering':
                # Do not enumerate or terminate by name. Verify this exact PID and invocation first.
                current_health=api('health')
                assert current_health['pid']==h['pid'] and current_health['instanceId']==h['instanceId']
                assert current['ownerInstance']==h['instanceId']
                os.kill(pid,signal.SIGTERM)
                killed=True
                save('owned_runtime_terminated',pid=pid,terminatedAtMonotonicSeconds=time.monotonic())
            if current['state'] in TERMINAL or current['state']=='quarantined':
                break
            time.sleep(.15)
        current=store.diagnostic(did)
        event_file=store.root/'diagnostics'/did/'events.jsonl'
        events=[json.loads(line) for line in event_file.read_text(encoding='utf-8').splitlines()]
        commands=[event['action'] for event in events if event['kind']=='control_sent']
        samples=[event for event in events if event['kind']=='telemetry']
        assert current['state']==('passed' if args.case=='normal' else 'failed_landed'),current
        assert current['finalTelemetry']['landed'] and store.active_diagnostic() is None
        assert 2<=current['maxHeight']<=5 and current['maxHorizontalDrift']<=2.5
        assert commands.count('takeoff')==1 and commands[-1]=='release'
        assert not any(event.get('poseClamp') for event in events)
        if args.case=='heartbeat_loss':
            assert killed and current['reason']=='runtime_heartbeat_lost' and 'stop' in commands
        stopped=next((event['monotonicSeconds'] for event in events
                      if event['kind']=='control_sent' and event['action']=='stop'),None)
        loss_to_stop=None if not killed else stopped-progress['terminatedAtMonotonicSeconds']
        if killed:
            assert 0<=loss_to_stop<=5,loss_to_stop
        report=dict(passed=True,case=args.case,diagnostic=current,controlCommands=commands,
                    samples=len(samples),runtimeTerminatedForTest=killed,poseClampUsed=False,
                    runtimeLossToStopSeconds=loss_to_stop,
                    inspectionSuccess='unknown',eventFile=str(event_file),
                    scope='one local simulation diagnostic, not route navigation or inspection performance')
        (folder/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        save('passed',output=str(folder))
    except Exception as exc:
        save('failed',error=type(exc).__name__,detail=str(exc)[:1800])
        raise


if __name__=='__main__':
    main()
