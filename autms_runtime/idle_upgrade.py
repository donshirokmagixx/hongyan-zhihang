"""Upgrade only identified, idle local services. Never controls or restarts AirSim."""
import json
import math
from pathlib import Path
import urllib.request
import uuid

from .maintenance import marker_path,write_marker
from .process_identity import ProcessHandle,generation_alive
from . import __version__


def read_service(name,route='health'):
    port,prefix=(5180,'runtime') if name=='runtime' else (5182,'executor')
    http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with http.open('http://127.0.0.1:'+str(port)+'/api/'+prefix+'/'+route,timeout=4) as response:
        return json.load(response)


def validate_health(workspace,name,health):
    expected='autms-research-runtime' if name=='runtime' else 'autms-executor'
    if (health.get('service')!=expected or Path(health.get('workspace','')).resolve()!=Path(workspace).resolve() or
        type(health.get('pid')) is not int or not health.get('instanceId') or
        health.get('version') not in ('0.4.1','0.4.2','0.4.3','0.4.4','0.4.5','0.4.6','0.4.7','0.4.8','0.4.9','0.4.10','0.4.11','0.4.12','0.4.13','0.4.14','0.4.15','0.4.16',__version__)):
        raise ValueError('Foreign or unsupported '+name+' service; nothing will be taken over')
    if health.get('verticalPreflightPending'):
        raise ValueError('Vertical preflight is still running')
    if health.get('collisionProbePending'):raise ValueError('Collision attribution is active or unresolved')
    if health.get('verticalTrialPending'):raise ValueError('Vertical trial is active or unresolved')
    if health.get('motionCapturePending'):raise ValueError('Airborne capture worker or usage remains unresolved')
    if health.get('observationTaskPending') or health.get('observationTaskRecoveryPending'):
        raise ValueError('Bounded observation task dispatch or completion requires reconciliation')
    if name=='runtime':
        if health.get('activeMissionId') or health.get('captureRecoveryPending') or health.get('surveyPending') or health.get('activeCameraJobId'):
            raise ValueError('Runtime is busy or has unresolved capture recovery')
    else:
        t=health.get('telemetry',{})
        speed=t.get('speed')
        if (not health.get('connected') or health.get('diagnosticId') or health.get('activeCameraJobId') or health.get('quarantined') or
            health.get('phase')!='idle' or t.get('landed') is not True or t.get('apiControl') is not False or
            type(speed) not in (int,float) or not math.isfinite(speed) or not 0<=speed<.1):
            raise ValueError('Executor must be idle, grounded and released')


class IdleUpgrade:
    def __init__(self,workspace,target,executables,log,read=read_service,handles=ProcessHandle,probe=None,barrier=None,reload_same_version=False):
        self.workspace=Path(workspace).resolve()
        self.target,self.executables,self.log=target,executables,Path(log)
        self.read,self.handles,self.probe=read,handles,probe
        self.barrier=barrier
        if type(reload_same_version) is not bool:raise ValueError('reload_same_version must be explicit boolean')
        self.reload_same_version=reload_same_version
        self.state=None

    def save(self):
        write_marker(self.workspace,self.state)
        self.log.write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf-8')

    def _check_marker(self):
        current=json.loads(marker_path(self.workspace).read_text(encoding='utf-8'))
        if current.get('jobId')!=self.state['jobId']:
            raise ValueError('Maintenance owner changed')

    def prepare(self):
        path=marker_path(self.workspace)
        resuming=path.exists()
        if resuming:
            self.state=json.loads(path.read_text(encoding='utf-8'))
            if (self.state.get('workspace')!=str(self.workspace) or self.state.get('targetVersion')!=self.target or
                not self.state.get('jobId') or self.state.get('phase')!='restarting'):
                raise ValueError('An unrecognized maintenance record exists; not overwritten')
        else:
            self.state=dict(schemaVersion='1.0',jobId=uuid.uuid4().hex,workspace=str(self.workspace),
                            targetVersion=self.target,phase='checking',before={},stopped=[],reloadSameVersion=self.reload_same_version)
            self.save()
        opened={}
        stopped_any=resuming
        try:
            if self.barrier is None or self.barrier() is not True:
                raise ValueError('Web maintenance barrier has not been confirmed')
            if (path.parent/'execution_unresolved.json').exists():
                raise ValueError('Unresolved flight marker exists')
            if (path.parent/'camera_unresolved.json').exists():
                raise ValueError('Unresolved camera marker exists')
            if (path.parent/'collision_probe_unresolved.json').exists():
                raise ValueError('Collision attribution requires state restoration first')
            if (path.parent/'vertical_trial_unresolved.json').exists():
                raise ValueError('Vertical trial requires ground confirmation first')
            if (path.parent/'motion_capture_unresolved.json').exists():
                raise ValueError('Airborne capture worker requires exit and usage reconciliation first')
            if (path.parent/'observation_task_dispatch_unresolved.json').exists():
                raise ValueError('Bounded observation task dispatch requires reconciliation first')
            health={}
            for name in ('runtime','executor'):
                try:
                    current=self.read(name)
                except (OSError,ValueError):
                    previous=self.state['before'].get(name)
                    if not resuming or not previous or generation_alive(previous['processIdentity']):
                        raise ValueError('Cannot prove stopped '+name+' ownership') from None
                    health[name]=None
                    continue
                validate_health(self.workspace,name,current)
                handle=self.handles(current['pid'],terminate=True)
                opened[name]=handle
                identity=handle.identity()
                if Path(identity['executable']).resolve()!=Path(self.executables[name]).resolve():
                    raise ValueError('Unexpected '+name+' executable')
                health[name]=current
                self.state['before'][name]=dict(service=current['service'],instanceId=current['instanceId'],
                    pid=current['pid'],version=current['version'],processIdentity=identity)
            if health['runtime']:
                state=self.read('runtime','executor')
                if state.get('activeDiagnosticId'):
                    raise ValueError('A diagnostic reservation is active')
            if not health['executor']:
                if self.probe is None or self.probe() is not True:
                    raise ValueError('Cannot prove aircraft idle during upgrade resume')
            self.save()
            if all(h and h['version']==self.target for h in health.values()) and not self.reload_same_version:
                self.state['phase']='restarting'
                self.save()
                return
            for name in ('runtime','executor'):
                if not health[name]:
                    continue
                fresh=self.read(name)
                validate_health(self.workspace,name,fresh)
                expected=self.state['before'][name]
                if any(fresh.get(k)!=expected[k] for k in ('service','instanceId','pid','version')):
                    raise ValueError('Service identity changed during upgrade')
                self.state['phase']='restarting'
                self.save()  # Persist ownership proof before the first termination.
                stopped_any=True
                opened[name].terminate(expected['processIdentity'])
                self.state['stopped'].append(name)
                self.save()
        except Exception:
            if not stopped_any:
                self._check_marker()
                path.unlink()
            raise
        finally:
            for handle in opened.values():
                handle.close()

    def finish(self):
        self._check_marker()
        for name in ('runtime','executor'):
            current=self.read(name)
            validate_health(self.workspace,name,current)
            if current['version']!=self.target:
                raise ValueError('New service version is not ready')
        if self.read('runtime','executor').get('activeDiagnosticId'):
            raise ValueError('Diagnostic reservation is not idle')
        if (marker_path(self.workspace).parent/'execution_unresolved.json').exists():
            raise ValueError('Flight ownership remains unresolved')
        if (marker_path(self.workspace).parent/'camera_unresolved.json').exists():
            raise ValueError('Camera ownership remains unresolved')
        self.state['phase']='ready'
        self.log.write_text(json.dumps(self.state,ensure_ascii=False,indent=2),encoding='utf-8')
        marker_path(self.workspace).unlink()
