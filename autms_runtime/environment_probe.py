"""Bounded read-only environment collection; no sensor images or motion RPC.

Run with the existing AirSim Python. A maintenance barrier prevents new work;
the existing executor remains the sole controller. On hard interruption the
barrier remains until its generation-bound owner is proven exited.
"""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.request
import uuid

from .data_lock import DataLock
from .deployment_fingerprint import fingerprint_deployment
from .environment_evidence import evidence_root,publish,summarize,file_digest,SCOPE
from .maintenance import marker_path,write_marker
from .process_identity import identity,generation_alive
from .regions import load_region,region_digest
from . import __version__

HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))

def service_health(workspace):
    result={}
    for name,port in (('runtime',5180),('executor',5182)):
        with HTTP.open('http://127.0.0.1:'+str(port)+'/api/'+name+'/health',timeout=4) as response:
            h=json.load(response)
        expected='autms-research-runtime' if name=='runtime' else 'autms-executor'
        if Path(h.get('workspace','')).resolve()!=workspace or h.get('service')!=expected or h.get('version')!=__version__:
            raise ValueError('Foreign or unrecognized research service')
        result[name]=h
    rt,ex=result['runtime'],result['executor'];telemetry=ex.get('telemetry') or {}
    if (rt.get('activeMissionId') or rt.get('activeCameraJobId') or rt.get('captureRecoveryPending') or rt.get('surveyPending') or
        rt.get('motionCapturePending') or ex.get('motionCapturePending') or
        rt.get('observationTaskPending') or rt.get('observationTaskRecoveryPending') or ex.get('observationTaskPending') or
        ex.get('diagnosticId') or ex.get('activeCameraJobId') or ex.get('quarantined') or ex.get('cameraQuarantined') or
        not ex.get('connected') or ex.get('phase')!='idle' or telemetry.get('landed') is not True or
        telemetry.get('apiControl') is not False or type(telemetry.get('speed')) not in (int,float) or not 0<=telemetry['speed']<=.05):
        raise ValueError('Environment collection requires idle, grounded, released services')
    return result

def scene_process(workspace):
    if os.name=='nt':
        from .port_identity import listener_pid
        result=identity(listener_pid(41451))
        expected=workspace/'A_No_CNN 150K/CityEnviron/WindowsNoEditor/CityEnviron/Binaries/Win64/CityEnviron.exe'
        if Path(result['executable']).resolve()!=expected.resolve():raise ValueError('RPC listener is not the packaged scene')
        return result
    command='Get-NetTCPConnection -State Listen -LocalPort 41451 -ErrorAction Stop | Select-Object -ExpandProperty OwningProcess -Unique | ConvertTo-Json -Compress'
    raw=subprocess.check_output(['powershell.exe','-NoProfile','-Command',command],text=True,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).strip()
    pid=json.loads(raw)
    if type(pid) is not int: raise ValueError('RPC listener is not a unique process')
    result=identity(pid)
    expected=workspace/'A_No_CNN 150K/CityEnviron/WindowsNoEditor/CityEnviron/Binaries/Win64/CityEnviron.exe'
    if Path(result['executable']).resolve()!=expected.resolve(): raise ValueError('RPC listener is not the packaged scene')
    return result

def reconcile_interrupted(workspace):
    root=evidence_root(workspace)
    with DataLock(root/'probe.lock'):
        marker=marker_path(workspace)
        if not marker.exists(): return dict(cleared=False,reason='no_maintenance_record')
        data=json.loads(marker.read_text(encoding='utf-8'))
        if data.get('kind')!='readonly_environment_probe' or data.get('workspace')!=str(workspace):
            raise ValueError('Maintenance belongs to another operation')
        if generation_alive(data['ownerIdentity']): raise ValueError('Environment probe owner is still alive')
        marker.unlink()
        return dict(cleared=True,scope='stale read-only probe barrier only; no actions replayed')

def collect(workspace,client=None,vector_factory=None):
    workspace=Path(workspace).resolve()
    root=evidence_root(workspace);root.mkdir(parents=True,exist_ok=True)
    with DataLock(root/'probe.lock'):
        marker=marker_path(workspace)
        if marker.exists(): raise ValueError('Maintenance is already owned; reconcile its owner first')
        job=uuid.uuid4().hex
        state=dict(jobId=job,kind='readonly_environment_probe',workspace=str(workspace),phase='observing',ownerIdentity=identity(os.getpid()))
        write_marker(workspace,state)
        started=time.monotonic()
        rpc_started=False
        published=False
        folder=None
        try:
            before=service_health(workspace)
            if not before['runtime'].get('maintenance'): raise ValueError('Runtime maintenance barrier is not active')
            for name in ('execution_unresolved.json','camera_unresolved.json'):
                if (marker.parent/name).exists(): raise ValueError('Unresolved control marker exists')
            process=scene_process(workspace)
            identifier='environment-'+job
            folder=root/identifier;folder.mkdir(exist_ok=False)
            deployment=fingerprint_deployment(workspace)
            scene_entry=next((f for f in deployment['files'] if f['relativePath']=='CityEnviron/Binaries/Win64/CityEnviron.exe'),None)
            if not scene_entry: raise ValueError('Actual scene executable was not fingerprinted')
            if client is None:
                import airsim
                client=airsim.MultirotorClient(ip='127.0.0.1',port=41451,timeout_value=25)
                vector_factory=airsim.Vector3r
            from .environment_scene_probe import collect_scene_probe
            region=load_region(workspace,'city_spawn_low_candidate_v1')
            rpc_started=True
            probe=collect_scene_probe(client,folder,region,vector_factory)
            after=service_health(workspace)
            if scene_process(workspace)!=process: raise ValueError('Scene process generation changed during probe')
            if any(before[n]['instanceId']!=after[n]['instanceId'] for n in ('runtime','executor')):
                raise ValueError('Research services changed during probe')
            artifacts=[dict(file=name,sha256=file_digest(folder/name),bytes=(folder/name).stat().st_size) for name in probe['files']]
            recorded=datetime.now(timezone.utc).isoformat()
            dossier=dict(schemaVersion='1.0',id=identifier,recordedAt=recorded,scope=SCOPE,executionEligible=False,
                controlApplied=False,acceptedAsCompletionEvidence=False,sceneProcessIdentity=process,
                deployment=deployment,sceneProbe=probe,regionDigest=region_digest(region),regionSnapshot=region,
                artifacts=artifacts,summary=summarize(deployment,probe,True),
                usage=dict(buildRequests=1,imagesRequested=0,modelRequests=0,computeMilliseconds=round((time.monotonic()-started)*1000)),
                sourceCodeClaim='local audited source guides decoding; binary/source correspondence is not independently certified')
            result=publish(workspace,dossier)
            published=True
            return result
        except Exception as error:
            if folder is not None:
                (folder/'failure.json').write_text(json.dumps(dict(state='failed',errorType=type(error).__name__,
                    reason=str(error),controlApplied=False,evidencePublished=False),ensure_ascii=False,indent=2),encoding='utf-8')
            raise
        finally:
            if (published or not rpc_started) and marker.exists() and json.loads(marker.read_text(encoding='utf-8')).get('jobId')==job:
                marker.unlink()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--workspace',default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument('--reconcile-interrupted',action='store_true')
    args=parser.parse_args();workspace=Path(args.workspace).resolve()
    result=reconcile_interrupted(workspace) if args.reconcile_interrupted else collect(workspace)
    print(json.dumps(result,ensure_ascii=False),flush=True)

if __name__=='__main__': main()
