"""Journalled simulator collision-attribution transaction, run by one worker.

This mutates simulator pause/collision state; it is not a read-only probe and it
never flies. A restart only exposes quarantine. Explicit recovery restores the
original collision and pause state without replaying exclusion or captures.
"""
import copy
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import time

from .voxel_geometry import validate_request


class CollisionProbeConflict(ValueError):
    pass


class _PersistenceFailure(RuntimeError):
    pass


_TERMINAL=('succeeded','failed_restored','preflight_rejected')
_SPEC={'jobId','sceneProcessIdentity','actorPath','request','outputFolder','originalPause','originalCollision'}
_ACTOR=re.compile(r'/Game/[A-Za-z0-9_/]+\.[A-Za-z0-9_]+:PersistentLevel\.SimpleFlight')


def _scene(value):
    if (not isinstance(value,dict) or set(value)!={'pid','creationTicks','executable'} or
        type(value.get('pid')) is not int or value['pid']<=0 or
        not isinstance(value.get('creationTicks'),str) or not re.fullmatch(r'[0-9]{1,24}',value['creationTicks']) or
        int(value['creationTicks'])<=0 or not isinstance(value.get('executable'),str) or
        not 1<=len(value['executable'])<=4096 or any(ord(c)<32 for c in value['executable'])):
        raise ValueError('Explicit scene process generation required')
    return (value['pid'],value['creationTicks'],value['executable'].replace('\\','/').casefold())


def _telemetry(value):
    if (not isinstance(value,dict) or value.get('landed') is not True or value.get('apiControl') is not False or
        type(value.get('speed')) not in (int,float) or not math.isfinite(value['speed']) or not 0<=value['speed']<=.05):
        raise ValueError('Collision attribution requires grounded, stationary, released vehicle')
    p=value.get('position')
    if (not isinstance(p,dict) or set(p)!={'x','y','z'} or any(type(v) not in (int,float) or
        not math.isfinite(v) or abs(v)>1000000 for v in p.values())):
        raise ValueError('Finite vehicle position required')
    if 'tiltDeg' in value and (type(value['tiltDeg']) not in (int,float) or
        not math.isfinite(value['tiltDeg']) or not 0<=value['tiltDeg']<=5):
        raise ValueError('Vehicle tilt exceeds attribution bound')
    return {key:float(p[key]) for key in ('x','y','z')}


class CollisionProbeJob:
    def __init__(self,root,clock=time.monotonic,phase_timeout_seconds=8.):
        if (type(phase_timeout_seconds) not in (int,float) or not math.isfinite(phase_timeout_seconds) or
            not .1<=phase_timeout_seconds<=30):raise ValueError('Invalid phase timeout')
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.clock=clock;self.timeout=float(phase_timeout_seconds)
        self.marker=self.root/'collision_probe_unresolved.json';self.current=None
        self._phase_at=self._now();self._abort=False
        if self.marker.exists():
            try:
                if self.marker.stat().st_size>128*1024:raise ValueError('Unresolved marker too large')
                state=json.loads(self.marker.read_text(encoding='utf-8'))
                self._validate_spec(state['spec'])
                if state.get('jobId')!=state['spec']['jobId']:raise ValueError('Unresolved identity mismatch')
                self.current=state
                self.current.update(state='quarantined',quarantined=True,reason='unresolved_after_restart',restorationVerified=False)
            except (OSError,ValueError,KeyError,TypeError) as error:
                self.current=dict(jobId=None,state='quarantined',quarantined=True,
                    reason='unreadable_unresolved_record:'+type(error).__name__,simulationStateWrites=0,
                    voxelRequests=0,restorationVerified=False,spec=None)

    def _now(self):
        value=self.clock()
        if type(value) not in (int,float) or not math.isfinite(value) or value<0:raise ValueError('Invalid monotonic time')
        return float(value)

    def _validate_spec(self,spec):
        if not isinstance(spec,dict) or set(spec)!=_SPEC:raise ValueError('Exact collision transaction spec required')
        if not isinstance(spec['jobId'],str) or not re.fullmatch(r'collision-[a-f0-9]{32}',spec['jobId']):raise ValueError('Invalid jobId')
        _scene(spec['sceneProcessIdentity'])
        if not isinstance(spec['actorPath'],str) or not _ACTOR.fullmatch(spec['actorPath']):raise ValueError('Unsupported exact actor path')
        if spec['originalPause'] is not False or spec['originalCollision'] is not True:
            raise ValueError('Only originally running, collision-enabled scenes are supported')
        _,sizes,res,shape,offset=validate_request(spec['request'])
        if sizes!=[6,6,6] or res!=.125 or shape!=[48,48,48] or offset is None:
            raise ValueError('Only the registered six-metre ground grid with known frame is supported')
        output=Path(spec['outputFolder'])
        if not output.is_absolute():raise ValueError('Absolute owned output folder required')
        expected=self.root/'collision_probes'/spec['jobId']
        resolved=output.resolve();resolved.relative_to(self.root)
        if resolved!=expected.resolve() or expected.is_symlink():raise ValueError('Unowned transaction output folder')
        if len(json.dumps(spec,allow_nan=False).encode('utf-8'))>64*1024:raise ValueError('Transaction spec exceeds bound')
        return resolved

    def _folder(self):return Path(self.current['spec']['outputFolder']).resolve()

    @staticmethod
    def _atomic(path,data):
        raw=json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False).encode('utf-8')
        temp=path.with_suffix(path.suffix+'.tmp')
        with temp.open('wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
        temp.replace(path)

    def _persist(self,allow_new=False):
        try:
            if self.marker.exists():
                owner=json.loads(self.marker.read_text(encoding='utf-8'))
                if owner.get('jobId')!=self.current['jobId'] or owner.get('spec')!=self.current['spec']:
                    raise _PersistenceFailure('Unresolved marker ownership changed')
            elif not allow_new:raise _PersistenceFailure('Unresolved marker disappeared')
            self.current['updatedAt']=datetime.now(timezone.utc).isoformat()
            self._atomic(self._folder()/'state.json',self.current)
            self._atomic(self.marker,self.current)
        except (OSError,ValueError) as error:
            raise _PersistenceFailure('Cannot persist collision transaction: '+type(error).__name__) from error

    def _journal(self,event,**values):
        row=dict(at=datetime.now(timezone.utc).isoformat(),monotonic=self._now(),
            jobId=self.current['jobId'],state=self.current['state'],event=event,**values)
        try:
            with (self._folder()/'journal.jsonl').open('a',encoding='utf-8',newline='\n') as stream:
                stream.write(json.dumps(row,ensure_ascii=False,allow_nan=False)+'\n');stream.flush();os.fsync(stream.fileno())
        except OSError as error:raise _PersistenceFailure('Cannot journal collision intent') from error

    def _phase(self,state):
        self.current['state']=state;self._phase_at=self._now();self._persist()

    def status(self):
        if self.current is None:return dict(active=False,quarantined=False,jobId=None,state='idle',
            simulationStateWrites=0,voxelRequests=0,restorationVerified=False,flightControlApplied=False)
        return dict(copy.deepcopy(self.current),active=self.current['state'] not in _TERMINAL,
            flightControlApplied=False,scope='state_mutating_simulator_collision_attribution_only')

    def begin(self,spec):
        if self.marker.exists() or self.status()['active']:raise CollisionProbeConflict('Collision transaction already active or unresolved')
        output=self._validate_spec(spec);output.mkdir(parents=True,exist_ok=True)
        if any((output/name).exists() for name in ('state.json','journal.jsonl','A1.binvox','B.binvox','A2.binvox')):
            raise CollisionProbeConflict('Collision transaction output is immutable')
        self.current=dict(schemaVersion='1.0',jobId=spec['jobId'],spec=copy.deepcopy(spec),state='preflight',
            quarantined=False,reason=None,simulationStateWrites=0,voxelRequests=0,
            pauseMayHaveChanged=False,collisionMayHaveChanged=False,restorationVerified=False,
            recoveryOnly=False,origin=None,lastIntent=None)
        self._abort=False;self._phase_at=self._now();self._persist(allow_new=True)
        self._journal('job_started')
        return self.status()

    def abort(self,jobId):
        if not self.current or self.current['jobId']!=jobId:raise CollisionProbeConflict('Wrong collision job')
        if self.current['state'] not in _TERMINAL:self._abort=True
        return self.status()

    def _quarantine(self,reason):
        self.current.update(state='quarantined',quarantined=True,reason=reason,restorationVerified=False)
        try:self._persist();self._journal('quarantined',reason=reason)
        except (OSError,_PersistenceFailure):pass  # Keep the last durable intent; never clear the barrier.

    def _finish(self,state,restored):
        self.current.update(state=state,quarantined=False,restorationVerified=restored)
        self._persist();self._journal('job_finished',restorationVerified=restored)
        marker=json.loads(self.marker.read_text(encoding='utf-8'))
        if marker.get('jobId')!=self.current['jobId'] or marker.get('spec')!=self.current['spec']:
            self._quarantine('unresolved_marker_owner_changed');return
        self.marker.unlink()

    def _cleanup(self,reason):
        if self.current.get('reason') is None:self.current['reason']=reason
        if not self.current['simulationStateWrites']:
            self._finish('preflight_rejected',False)
        else:self._phase('cleanup_check_pause')

    def recover(self,sceneIdentity):
        if not self.current or not self.current.get('spec') or not self.marker.exists():raise CollisionProbeConflict('No recoverable collision transaction')
        if self.current['state']!='quarantined':raise CollisionProbeConflict('Collision transaction still running')
        if _scene(sceneIdentity)!=_scene(self.current['spec']['sceneProcessIdentity']):raise CollisionProbeConflict('Recovery belongs to another scene generation')
        self.current.update(recoveryOnly=True,quarantined=False,restorationVerified=False)
        self._abort=False;self._phase('cleanup_check_pause')
        self._journal('recovery_requested',noCaptureOrExclusionReplay=True)
        return self.status()

    def _call(self,adapter,operation,*args,write=False,capture=False):
        if write:
            self.current['simulationStateWrites']+=1
            if operation=='pause':self.current['pauseMayHaveChanged']=True
            if operation=='set_actor_collision':self.current['collisionMayHaveChanged']=True
        if capture:self.current['voxelRequests']+=1
        self.current['lastIntent']=dict(operation=operation,args=copy.deepcopy(args))
        self._persist();self._journal('intent',operation=operation,args=args)
        result=getattr(adapter,operation)(*args)
        if self._now()-self._phase_at>self.timeout:raise TimeoutError('Collision phase exceeded bound')
        self._journal('returned',operation=operation,receipt=result)
        return result

    def tick(self,adapter,telemetry,sceneIdentity):
        if not self.current or self.current['state'] in _TERMINAL or self.current['state']=='quarantined':return self.status()
        try:
            if _scene(sceneIdentity)!=_scene(self.current['spec']['sceneProcessIdentity']):
                self._quarantine('scene_generation_changed');return self.status()
            phase=self.current['state'];clock=self._now()
            if clock<self._phase_at:raise ValueError('Monotonic time reversed')
            if clock-self._phase_at>self.timeout:
                if phase.startswith('cleanup_'):self._quarantine('cleanup_phase_timeout')
                else:self._cleanup('phase_timeout')
                return self.status()
            if self._abort and not phase.startswith('cleanup_'):
                self._cleanup('operator_abort');return self.status()
            path=self.current['spec']['actorPath']
            if not phase.startswith('cleanup_'):
                p=_telemetry(telemetry)
                origin=self.current['origin']
                if origin is not None and math.sqrt(sum((p[k]-origin[k])**2 for k in p))>.01:
                    raise ValueError('Vehicle moved during collision attribution')
            if phase=='preflight':
                self.current['origin']=p;self._phase('check_initial_pause')
            elif phase=='check_initial_pause':
                if self._call(adapter,'is_paused') is not False:raise ValueError('Scene was already paused')
                self._phase('check_initial_collision')
            elif phase=='check_initial_collision':
                if self._call(adapter,'collision_enabled',path) is not True:raise ValueError('Original collision not enabled')
                self._phase('pause')
            elif phase=='pause':
                self._call(adapter,'pause',True,write=True);self._phase('verify_pause')
            elif phase=='verify_pause':
                if self._call(adapter,'is_paused') is not True:raise ValueError('Pause not confirmed')
                self._phase('capture_a1')
            elif phase in ('capture_a1','capture_b','capture_a2'):
                name={'capture_a1':'A1','capture_b':'B','capture_a2':'A2'}[phase]
                target=self._folder()/(name+'.binvox')
                if target.exists():raise ValueError('Capture file already exists')
                reply=self._call(adapter,'capture_voxel',copy.deepcopy(self.current['spec']['request']),str(target),capture=True)
                if reply is False or not target.is_file() or target.is_symlink():raise ValueError('Voxel capture not confirmed')
                self._phase({'capture_a1':'disable_collision','capture_b':'restore_collision','capture_a2':'final_collision_check'}[phase])
            elif phase=='disable_collision':
                if self.current['recoveryOnly']:raise ValueError('Recovery cannot exclude collision')
                self._call(adapter,'set_actor_collision',path,False,write=True);self._phase('verify_disabled')
            elif phase=='verify_disabled':
                if self._call(adapter,'collision_enabled',path) is not False:raise ValueError('Collision exclusion not confirmed')
                self._phase('capture_b')
            elif phase=='restore_collision':
                self._call(adapter,'set_actor_collision',path,True,write=True);self._phase('verify_collision')
            elif phase=='verify_collision':
                if self._call(adapter,'collision_enabled',path) is not True:raise ValueError('Collision restoration not confirmed')
                self._phase('capture_a2')
            elif phase=='final_collision_check':
                if self._call(adapter,'collision_enabled',path) is not True:raise ValueError('Collision changed before unpause')
                self._phase('unpause')
            elif phase=='unpause':
                if self._call(adapter,'collision_enabled',path) is not True:raise ValueError('Collision restoration changed before resume')
                self._call(adapter,'pause',False,write=True);self._phase('verify_unpaused')
            elif phase=='verify_unpaused':
                if self._call(adapter,'is_paused') is not False:raise ValueError('Resume not confirmed')
                self._phase('confirm_final_ground')
            elif phase=='confirm_final_ground':self._finish('succeeded',True)
            elif phase=='cleanup_check_pause':
                paused=self._call(adapter,'is_paused')
                if type(paused) is not bool:raise ValueError('Unknown pause state during cleanup')
                self._phase('cleanup_restore_collision' if paused else 'cleanup_verify_unpaused_collision')
            elif phase=='cleanup_verify_unpaused_collision':
                if self._call(adapter,'collision_enabled',path) is not True:raise ValueError('Collision uncertain in running scene')
                _telemetry(telemetry)
                self._finish('failed_restored',True)
            elif phase=='cleanup_restore_collision':
                self._call(adapter,'set_actor_collision',path,True,write=True);self._phase('cleanup_verify_collision')
            elif phase=='cleanup_verify_collision':
                if self._call(adapter,'collision_enabled',path) is not True:raise ValueError('Cleanup collision restoration unconfirmed')
                self._phase('cleanup_unpause')
            elif phase=='cleanup_unpause':
                if self._call(adapter,'collision_enabled',path) is not True:raise ValueError('Cleanup collision restoration changed before resume')
                self._call(adapter,'pause',False,write=True);self._phase('cleanup_verify_unpaused')
            elif phase=='cleanup_verify_unpaused':
                if self._call(adapter,'is_paused') is not False:raise ValueError('Cleanup pause restoration unconfirmed')
                self._phase('cleanup_confirm_ground')
            elif phase=='cleanup_confirm_ground':
                p=_telemetry(telemetry);origin=self.current['origin']
                if origin is not None and math.sqrt(sum((p[k]-origin[k])**2 for k in p))>.01:
                    raise ValueError('Vehicle position changed during recovery')
                self._finish('failed_restored',True)
            else:raise ValueError('Unknown collision transaction phase')
        except Exception as error:
            reason=type(error).__name__+': '+str(error)[:200]
            if self.current['state'].startswith('cleanup_') or isinstance(error,_PersistenceFailure):
                self._quarantine(reason)
            else:
                try:self._cleanup(reason)
                except Exception:self._quarantine('persistence_failure_during_cleanup')
        return self.status()
