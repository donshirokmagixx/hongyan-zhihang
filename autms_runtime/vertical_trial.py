"""Journalled native vertical experiment driven only by the sole executor.

An internal validated grant is required. HTTP dictionaries are not grants.
Transport receipts do not establish stopped motion or ground support. Restart
never replays flight; unresolved work remains owned until a fresh ground check.
"""
import copy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import time
import uuid

from .vertical_guard import VerticalGuard,GuardConflict,_binding,_limits,_point,_telemetry


class VerticalTrialConflict(ValueError):pass
class _PersistenceFailure(RuntimeError):pass
class _ControlFailure(RuntimeError):
    def __init__(self,action,error):
        super().__init__(action+': '+str(error)[:160]);self.action=action

_TERMINAL=('passed','failed_landed','preflight_rejected','interrupted_landed','interrupted_scene_ended')
_TOKEN=object()
_GROUND_SUPPORT_BASES=('archived_fresh_landing_contact','continuous_native_ground_without_takeoff')
_MAX_GROUND_STOP_REQUESTS=2
_CAPTURE_MODE='checkpoint_rgbd_once'


class ValidatedTrialGrant:
    """Server-internal output, after the admission loader verified provenance."""
    def __init__(self,token,data):
        if token is not _TOKEN:raise ValueError('Use the trusted grant factory')
        self._data=copy.deepcopy(data)


class GroundRecoveryProof:
    """Internal output of the archive verifier; never an HTTP approval flag."""
    def __init__(self,token,data):
        if token is not _TOKEN:raise ValueError('Use the trusted recovery proof factory')
        self._data=copy.deepcopy(data)


class HorizontalAuthorization:
    """Internal immutable extension of a verified base grant, never HTTP facts."""
    def __init__(self,token,data):
        if token is not _TOKEN:raise ValueError('Use the trusted horizontal factory')
        self._data=copy.deepcopy(data)


def make_horizontal_authorization(profile,reference,source_valid_until_monotonic):
    from .base_admission import _canonical
    from .horizontal_admission import SCOPE
    if (not isinstance(profile,dict) or profile.get('scope')!=SCOPE or
        profile.get('state')!='simulation_horizontal_trial_reviewed' or
        not isinstance(reference,dict) or set(reference)!={'id','artifactSha256'} or
        reference.get('id')!=profile.get('id') or
        hashlib.sha256(_canonical(profile)).hexdigest()!=reference.get('artifactSha256') or
        profile.get('generalFlightEnabled') is not False or
        profile.get('originalRegionModified') is not False or
        profile.get('pathCheck',{}).get('geometryState')!='clear' or
        profile.get('completeSweptVolume',{}).get('result',{}).get('coverageComplete') is not True or
        type(source_valid_until_monotonic) not in (int,float) or
        not math.isfinite(source_valid_until_monotonic) or source_valid_until_monotonic<=0):
        raise ValueError('Exact verified horizontal profile and executor deadline required')
    return HorizontalAuthorization(_TOKEN,dict(profile=profile,reference=reference,
        sourceValidUntilMonotonic=float(source_valid_until_monotonic),independentReturnAllowed=True,scope=SCOPE))


def _horizontal_plan(data):
    if not isinstance(data,dict) or set(data)!={'profile','reference','sourceValidUntilMonotonic','independentReturnAllowed','scope'}:
        raise ValueError('Invalid stored horizontal authorization')
    rebuilt=make_horizontal_authorization(data['profile'],data['reference'],data['sourceValidUntilMonotonic'])._data
    if rebuilt!=data:raise ValueError('Horizontal authorization changed')
    return dict(copy.deepcopy(data['profile']),independentReturnAllowed=True,
        sourceValidUntilMonotonic=data['sourceValidUntilMonotonic'])


def make_ground_recovery_proof(binding,contact_point,archive_reference,contact_timestamp_ns,
                               support_basis='archived_fresh_landing_contact'):
    """Validate a recovery contract after the caller checked the archived contact.

    This factory does not establish the archive's physical evidence. The trusted
    archive verifier must do that before calling it; begin checks its bytes again.
    """
    bound=_binding(binding);point=_point(contact_point)
    if not re.fullmatch(r'vertical-[a-f0-9]{32}',bound['runId']):raise ValueError('Invalid recovery run identity')
    if (not isinstance(archive_reference,dict) or set(archive_reference)!={'path','sha256'} or
        not isinstance(archive_reference['path'],str) or not Path(archive_reference['path']).is_absolute() or
        not isinstance(archive_reference['sha256'],str) or not re.fullmatch(r'[a-f0-9]{64}',archive_reference['sha256'])):
        raise ValueError('An exact absolute archive reference is required')
    if (not isinstance(contact_timestamp_ns,str) or not re.fullmatch(r'[1-9][0-9]{0,19}',contact_timestamp_ns) or
        int(contact_timestamp_ns)>=2**64):raise ValueError('Invalid archived contact timestamp')
    if support_basis not in _GROUND_SUPPORT_BASES:raise ValueError('Unknown ground support evidence basis')
    return GroundRecoveryProof(_TOKEN,dict(binding=bound,contactPoint=point,
        archiveReference=dict(path=str(Path(archive_reference['path']).resolve()),sha256=archive_reference['sha256']),
        contactTimestampNs=contact_timestamp_ns,supportBasis=support_basis,scope='ground_stop_disarm_release_only'))


def make_validated_grant(binding,origin,limits,profile_reference,settings_sha256):
    """Called by trusted server admission code, never directly with HTTP facts.

    This validates the control contract, not the profile's disk evidence. The
    caller must first load/verify the referenced admission profile and live state.
    """
    bound=_binding(binding);point=_point(origin);bounded=_limits(limits)
    if not re.fullmatch(r'vertical-[a-f0-9]{32}',bound['runId']):raise ValueError('Invalid vertical run identity')
    if (bounded['riseMeters']!=3. or bounded['targetToleranceMeters']!=.2 or
        bounded['maxHorizontalDriftMeters']>.2 or bounded['maxTiltDegrees']>15):
        raise ValueError('Only the registered three-metre in-place envelope is supported')
    if (not isinstance(profile_reference,dict) or set(profile_reference)!={'id','artifactSha256'} or
        not isinstance(profile_reference['id'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',profile_reference['id']) or
        not isinstance(profile_reference['artifactSha256'],str) or not re.fullmatch(r'[a-f0-9]{64}',profile_reference['artifactSha256']) or
        not isinstance(settings_sha256,str) or not re.fullmatch(r'[a-f0-9]{64}',settings_sha256)):
        raise ValueError('An exact validated profile/settings reference is required')
    return ValidatedTrialGrant(_TOKEN,dict(binding=bound,origin=point,limits=bounded,
        profileReference=copy.deepcopy(profile_reference),settingsSha256=settings_sha256,
        scope='native_vertical_trial_only'))


def _crosscheck(sample):
    value=_telemetry(sample)
    reference=_point(sample.get('referencePosition'))
    skew=sample.get('positionSampleSkewSeconds')
    if (type(skew) not in (int,float) or not math.isfinite(skew) or not 0<=skew<=.1):
        raise ValueError('Position-reference sampling skew exceeds 0.1 seconds')
    xy=math.hypot(value['position']['x']-reference['x'],value['position']['y']-reference['y'])
    z=abs(value['position']['z']-reference['z'])
    if xy>.5 or z>.3:raise ValueError('Online position discrepancy exceeds the registered bound')
    return value,dict(referencePosition=reference,xyDiscrepancyMeters=xy,zDiscrepancyMeters=z,
        positionSampleSkewSeconds=float(skew),scope='simulation_reference_crosscheck_not_statistical_calibration')


def _collision_timestamp(telemetry):
    value=telemetry.get('collisionTimestampNs')
    if (not isinstance(value,str) or not re.fullmatch(r'[0-9]{1,20}',value) or int(value)>=2**64):
        raise ValueError('Invalid native collision timestamp')
    return int(value)


class VerticalTrial:
    def __init__(self,root,clock=time.monotonic):
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.clock=clock;self.marker=self.root/'vertical_trial_unresolved.json'
        self.current=None;self.guard=None;self.horizontal=None;self._phase_at=self._now();self._stable_since=None
        self._last_stamp=None;self._reconcile_since=None
        if self.marker.exists():
            try:
                if self.marker.stat().st_size>256*1024:raise ValueError('Unresolved record too large')
                value=json.loads(self.marker.read_text(encoding='utf-8'))
                grant=value['grant'];self._validate_stored_grant(grant)
                if value.get('horizontalAuthorization') is not None:_horizontal_plan(value['horizontalAuthorization'])
                if value.get('captureMode') not in (None,_CAPTURE_MODE) or value.get('captureMode') and not value.get('horizontalAuthorization'):
                    raise ValueError('Invalid stored capture mode')
                if value.get('captureMode')==_CAPTURE_MODE and value.get('captureWindow') is not None:
                    window=value['captureWindow'];timing=value.get('captureWindowTiming')
                    if (not isinstance(window,dict) or not isinstance(timing,dict) or
                        window.get('binding')!=grant['binding'] or window.get('state') not in ('open','closed') or
                        timing.get('clockDomain')!='executor_local_monotonic' or
                        any(type(timing.get(key)) not in (int,float) or not math.isfinite(timing[key]) or timing[key]<0
                            for key in ('openedMonotonic','expiresMonotonic','lastTelemetryReceivedMonotonic')) or
                        not 0<=timing['expiresMonotonic']-timing['openedMonotonic']<=1.):
                        raise ValueError('Stored observation window is incomplete or inconsistent')
                if value['runId']!=grant['binding']['runId']:raise ValueError('Unresolved run mismatch')
                self.current=value;self.current.update(state='quarantined',reason=value.get('reason') or 'unresolved_restart',quarantined=True)
                stamp=value.get('lastTelemetry',{}).get('sensorTimestampNs')
                if isinstance(stamp,str) and stamp.isdigit():self._last_stamp=int(stamp)
            except (ValueError,KeyError,TypeError,OSError) as error:
                self.current=dict(runId=None,state='quarantined',quarantined=True,reason='unreadable_unresolved_record:'+type(error).__name__,grant=None,commandsSent=0)

    def _now(self):
        value=self.clock()
        if type(value) not in (int,float) or not math.isfinite(value) or value<0:raise ValueError('Invalid monotonic clock')
        previous=getattr(self,'_previous_clock',None)
        if previous is not None and value<previous:raise ValueError('Monotonic clock reversed')
        self._previous_clock=float(value)
        return float(value)

    @staticmethod
    def _validate_stored_grant(value):
        if not isinstance(value,dict) or set(value)!={'binding','origin','limits','profileReference','settingsSha256','scope'} or value['scope']!='native_vertical_trial_only':
            raise ValueError('Invalid stored grant')
        return make_validated_grant(value['binding'],value['origin'],value['limits'],value['profileReference'],value['settingsSha256'])

    def _folder(self):
        target=(self.root/'vertical_trials'/self.current['runId']).resolve();target.relative_to(self.root)
        return target

    @staticmethod
    def _atomic(path,value):
        raw=json.dumps(value,ensure_ascii=False,allow_nan=False,indent=2).encode('utf-8')
        temp=path.with_suffix(path.suffix+'.tmp')
        with temp.open('wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
        temp.replace(path)

    def _persist(self,new=False):
        try:
            if self.marker.exists():
                old=json.loads(self.marker.read_text(encoding='utf-8'))
                if (old.get('runId')!=self.current['runId'] or old.get('grant')!=self.current['grant'] or
                    old.get('horizontalAuthorization')!=self.current.get('horizontalAuthorization')):
                    raise _PersistenceFailure('Vertical ownership marker changed')
                if old.get('captureMode')!=self.current.get('captureMode'):
                    raise _PersistenceFailure('Observation ownership mode changed')
                old_window=old.get('captureWindow')
                if old_window is not None:
                    current_window=self.current.get('captureWindow',{})
                    fixed=('windowId','binding','origin','anchorZ','settingsSha256','profileReference','openedSensorTimestampNs')
                    old_timing=old.get('captureWindowTiming',{});new_timing=self.current.get('captureWindowTiming',{})
                    if (not all(isinstance(item,dict) for item in (old_window,current_window,old_timing,new_timing)) or
                        any(old_window.get(key)!=current_window.get(key) for key in fixed) or
                        any(old_timing.get(key)!=new_timing.get(key) for key in ('clockDomain','openedMonotonic','expiresMonotonic'))):
                        raise _PersistenceFailure('Observation window binding or expiry changed')
            elif not new:raise _PersistenceFailure('Vertical ownership marker disappeared')
            self.current['updatedAt']=datetime.now(timezone.utc).isoformat()
            self._atomic(self._folder()/'state.json',self.current)
            self._atomic(self.marker,self.current)
        except (ValueError,OSError) as error:raise _PersistenceFailure(str(error)) from error

    def _event(self,kind,**fields):
        row=dict(kind=kind,recordedAt=datetime.now(timezone.utc).isoformat(),monotonicSeconds=self._now(),runId=self.current['runId'],state=self.current['state'],**fields)
        try:
            with (self._folder()/'events.jsonl').open('a',encoding='utf-8',newline='\n') as stream:
                stream.write(json.dumps(row,ensure_ascii=False,allow_nan=False)+'\n');stream.flush();os.fsync(stream.fileno())
        except OSError as error:raise _PersistenceFailure('Cannot persist vertical event') from error

    def _phase(self,state):
        self.current['state']=state;self._phase_at=self._now();self._stable_since=None;self._persist()

    def status(self):
        if self.current is None:return dict(active=False,runId=None,state='idle',quarantined=False,commandsSent=0,missionSuccess='unknown',flightControlApplied=False,controlApplied=False,result=None)
        value=copy.deepcopy(self.current);value.update(active=value['state'] not in _TERMINAL,
            missionSuccess='unknown',scope=value.get('scope','native_vertical_trial_only'),motionReplayAllowed=False,
            flightControlApplied=value.get('commandsSent',0)>0,controlApplied=value.get('commandsSent',0)>0,
            result=dict(outcome=value['state'] if value['state'] in _TERMINAL else 'unknown',
                targetReached=value.get('targetReached',False),maxHeightMeters=value.get('maxHeightMeters',0),
                maxHorizontalDriftMeters=value.get('maxHorizontalDriftMeters',0),correctionPulses=value.get('correctionPulses',0)),
            correctionLimits=dict(nativeVerticalVelocityMetersPerSecond=-.2,durationSeconds=.2,
                maxCommandedRiseMetersPerPulse=.04,maxPulses=20,maxSeconds=5,
                startingHeightMeters=[2.,2.8],startingSpeedBelowMetersPerSecond=.15,
                subsequentPulseSpeedAtMostMetersPerSecond=.3,targetToleranceMeters=.2))
        if value.get('captureMode')==_CAPTURE_MODE:
            value.pop('captureWindowTiming',None)
            if value.get('captureWindow') is not None:
                window=value['captureWindow'];timing=self.current.get('captureWindowTiming',{})
                now=self.clock()
                remaining=(timing.get('expiresMonotonic',-1)-now if type(now) in (int,float) and math.isfinite(now) else 0.)
                age=(now-timing.get('lastTelemetryReceivedMonotonic',-1) if type(now) in (int,float) and math.isfinite(now) else -1.)
                live=(window['state']=='open' and self.current['state']=='horizontal' and
                    not self.current.get('reason') and self.horizontal is not None and self.horizontal.phase=='checkpoint' and
                    window.get('binding')==self.current['grant']['binding'] and
                    window.get('windowId')=='capture-window-'+self.current['runId'].split('-',1)[1] and
                    window.get('profileReference')==self.current['horizontalAuthorization']['reference'] and
                    window.get('settingsSha256')==self.current['grant']['settingsSha256'] and
                    window.get('origin')==self.current['grant']['origin'] and
                    self.horizontal.binding==self.current['grant']['binding'] and 0<=age<=.5 and 0<remaining<=1.)
                window['remainingSeconds']=remaining if live else 0.
                if window['state']=='open' and not live:
                    window.update(state='closed',reason='window_expired_or_owner_not_live')
        return value

    def begin(self,grant,telemetry,horizontal_authorization=None,observation_enabled=False):
        if not isinstance(grant,ValidatedTrialGrant):raise ValueError('A server-validated grant object is required')
        if type(observation_enabled) is not bool or observation_enabled and horizontal_authorization is None:
            raise ValueError('Observation mode requires explicit boolean and horizontal authorization')
        if self.marker.exists() or self.status()['active']:raise VerticalTrialConflict('Vertical trial active or unresolved')
        data=copy.deepcopy(grant._data);self._validate_stored_grant(data)
        extension=None
        if horizontal_authorization is not None:
            if not isinstance(horizontal_authorization,HorizontalAuthorization):raise ValueError('An internal horizontal authorization is required')
            extension=copy.deepcopy(horizontal_authorization._data);plan=_horizontal_plan(extension)
            if (plan['origin']!=data['origin'] or plan['settingsSha256']!=data['settingsSha256'] or
                _binding(dict(data['binding'],sceneGeneration=plan['sceneProcessIdentity']))!=data['binding'] or
                plan['sourceBaseAdmission']!=data['profileReference'] or
                not 0<extension['sourceValidUntilMonotonic']-self._now()<=60):
                raise ValueError('Horizontal extension does not match the fresh base grant')
        sample,cross=_crosscheck(telemetry)
        initial_collision=_collision_timestamp(telemetry)
        if initial_collision>int(sample['sensorTimestampNs']):
            raise VerticalTrialConflict('Initial collision timestamp is newer than the ground sample')
        origin=data['origin']
        if (not sample['landed'] or sample['apiControl'] or sample['speed']>.05 or sample['tiltDeg']>5 or
            math.sqrt(sum((sample['position'][k]-origin[k])**2 for k in origin))>.01):
            raise VerticalTrialConflict('Fresh stationary ground reference does not match the grant')
        self.current=dict(schemaVersion='1.0',runId=data['binding']['runId'],grant=data,state='queued',quarantined=False,
            reason=None,commandsSent=0,correctionPulses=0,maxHeightMeters=0.,maxHorizontalDriftMeters=0.,
            initialCollisionTimestampNs=str(initial_collision),lastAcceptedCollisionTimestampNs=str(initial_collision),
            initialSensorTimestampNs=sample['sensorTimestampNs'],lastTelemetry=copy.deepcopy(telemetry),
            positionCrosscheck=cross,targetReached=False,stopConfirmed=False,landingCommandSent=False,
            apiReleaseConfirmed=False,guardStatus=None,lastIntent=None)
        if extension is not None:self.current.update(horizontalAuthorization=extension,scope=extension['scope'])
        if observation_enabled:self.current['captureMode']=_CAPTURE_MODE
        folder=self._folder();folder.mkdir(parents=True,exist_ok=True)
        if (folder/'state.json').exists() or (folder/'events.jsonl').exists():
            self.current=None;raise VerticalTrialConflict('Vertical output is immutable')
        try:
            with self.marker.open('x',encoding='utf-8') as stream:
                stream.write(json.dumps(self.current,ensure_ascii=False,allow_nan=False));stream.flush();os.fsync(stream.fileno())
        except FileExistsError:
            self.current=None;raise VerticalTrialConflict('Another vertical trial owns the data directory')
        self.guard=VerticalGuard(data['binding'],origin,data['limits'],self.clock)
        self._last_stamp=int(sample['sensorTimestampNs']);self._phase_at=self._now();self._stable_since=None
        try:self._persist();self._event('trial_reserved',groundReference=sample,positionCrosscheck=cross)
        except Exception as error:
            self._quarantine('reservation_persistence_failed:'+type(error).__name__);raise
        return self.status()

    def heartbeat(self,binding):
        if not self.current or self.current['state'] in _TERMINAL+('quarantined',) or self.guard is None:
            raise VerticalTrialConflict('No live vertical lease; restart cannot revive it')
        if self.horizontal is not None:self.horizontal.heartbeat(binding)
        else:self.guard.heartbeat(binding)
        return dict(accepted=True,runId=self.current['runId'])

    def begin_ground_recovery(self,proof,telemetry):
        """Explicitly begin a new ground-only watch; no SDK call is made here."""
        if not isinstance(proof,GroundRecoveryProof):raise ValueError('A verified internal ground proof is required')
        if not self.current or self.current['state']!='quarantined' or not self.current.get('grant'):
            raise VerticalTrialConflict('Only an unresolved quarantined trial can be recovered')
        self._validate_stored_grant(self.current['grant'])
        if not self.current['grant']['limits']['landingAllowed']:
            raise VerticalTrialConflict('Ground recovery requires the independent landing permission')
        if self.current.get('groundRecovery'):
            raise VerticalTrialConflict('A ground recovery has already been attempted; review its archive')
        owner=json.loads(self.marker.read_text(encoding='utf-8'))
        if (owner.get('runId')!=self.current['runId'] or owner.get('grant')!=self.current['grant'] or
            owner.get('state')!='quarantined' or owner.get('groundRecovery')):
            raise VerticalTrialConflict('Persisted trial ownership is no longer available for recovery')
        data=copy.deepcopy(proof._data);bound=_binding(data['binding']);expected=self.current['grant']['binding']
        basis=data.get('supportBasis','archived_fresh_landing_contact')
        if basis not in _GROUND_SUPPORT_BASES:raise VerticalTrialConflict('Unknown ground support evidence basis')
        if any(bound[key]!=expected[key] for key in ('runId','commandId','planSha256','sceneGeneration')):
            raise VerticalTrialConflict('Recovery proof belongs to another run, plan or scene')
        archive=Path(data['archiveReference']['path']).resolve()
        if archive!=(self._folder()/'events.jsonl').resolve() or archive.stat().st_size>32*1024*1024:
            raise VerticalTrialConflict('Recovery archive is outside this run or exceeds its limit')
        raw=archive.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=data['archiveReference']['sha256']:
            raise VerticalTrialConflict('Ground recovery archive changed after verification')
        sample,cross=_crosscheck(telemetry)
        if telemetry.get('simulatorPaused') is not False:
            raise VerticalTrialConflict('Recovery requires a running simulator')
        if self._last_stamp is not None and int(sample['sensorTimestampNs'])<=self._last_stamp:
            raise VerticalTrialConflict('Recovery needs a newer live sensor sample')
        if int(data['contactTimestampNs'])>=int(sample['sensorTimestampNs']):
            raise VerticalTrialConflict('Archived contact is not older than the live sample')
        if not sample['apiControl'] or not self._recovery_support(sample,cross,data['contactPoint']):
            raise VerticalTrialConflict('Fresh ground point and API ownership are not confirmed')
        self.guard=None  # An expired flight lease is never revived.
        now=self._now();self._last_stamp=int(sample['sensorTimestampNs'])
        self.current.update(groundRecoveryBinding=bound,lastTelemetry=copy.deepcopy(telemetry),positionCrosscheck=cross,
            state='ground_recovery_verifying',quarantined=False,
            groundRecovery=dict(mode='ground_only',scope=data['scope'],contactPoint=data['contactPoint'],
                contactTimestampNs=data['contactTimestampNs'],supportBasis=basis,
                archiveReference=data['archiveReference'],archiveBytes=len(raw),
                beganAt=datetime.now(timezone.utc).isoformat(),lastCheckedMonotonic=now,
                lastSensorTimestampNs=sample['sensorTimestampNs'],stopConfirmed=False,apiReleaseConfirmed=False,
                oldFlightLeaseRevived=False,permittedActions=['stop','hover','disarm','release']))
        for field in ('nativeGroundObservation','nativeCollisionObservation','supportBasisDetail'):
            if field in data:self.current['groundRecovery'][field]=copy.deepcopy(data[field])
        self._phase_at=now;self._stable_since=now
        try:self._persist();self._event('ground_recovery_requested',proof=data,archiveBytes=len(raw),controlApplied=False)
        except Exception as error:
            self._quarantine('ground_recovery_reservation_failed:'+type(error).__name__);raise
        return self.status()

    def _recovery_support(self,sample,cross,contact_point):
        origin=self.current['grant']['origin'];limits=self.current['grant']['limits']
        distance=lambda point:math.sqrt(sum((point[axis]-contact_point[axis])**2 for axis in ('x','y','z')))
        return (sample['speed']<=limits['stationarySpeedMetersPerSecond'] and sample['tiltDeg']<=5 and
            -limits['maxDescentMeters']<=origin['z']-sample['position']['z']<=.12 and
            math.hypot(sample['position']['x']-origin['x'],sample['position']['y']-origin['y'])<=limits['maxHorizontalDriftMeters'] and
            distance(sample['position'])<=.02 and distance(cross['referencePosition'])<=.02)

    def _tick_ground_recovery(self,adapter,telemetry,binding,received_at):
        """Finite recovery path. Every bad sample retains ownership, with no retry."""
        try:
            now=self._now();received=now if received_at is None else received_at
            sample,cross=_crosscheck(telemetry);record=self.current['groundRecovery']
            maximum_gap=min(.5,self.current['grant']['limits']['maxTelemetryAgeSeconds'])
            stamp=int(sample['sensorTimestampNs']);sensor_gap=(stamp-int(record['lastSensorTimestampNs']))/1e9
            if (telemetry.get('simulatorPaused') is not False or
                type(received) not in (int,float) or not math.isfinite(received) or not 0<=now-received<=maximum_gap or
                not 0<sensor_gap<=maximum_gap or not 0<=now-record['lastCheckedMonotonic']<=maximum_gap or
                not self._recovery_support(sample,cross,record['contactPoint'])):
                raise VerticalTrialConflict('Ground recovery support continuity lost')
            phase=self.current['state'];elapsed=now-self._phase_at
            if phase!='ground_recovery_releasing' and not sample['apiControl']:
                raise VerticalTrialConflict('Ground recovery API ownership was lost')
            record.update(lastCheckedMonotonic=now,lastSensorTimestampNs=sample['sensorTimestampNs'])
            self._last_stamp=stamp;self.current.update(lastTelemetry=copy.deepcopy(telemetry),positionCrosscheck=cross)
            self._event('ground_recovery_telemetry',sample=telemetry,positionCrosscheck=cross,
                groundOnly=True,oldFlightLeaseRevived=False)
            required=max(1.,self.current['grant']['limits']['settleSeconds'])
            if phase=='ground_recovery_verifying':
                if elapsed>=required:
                    self._command(adapter,'stop');self._command(adapter,'hover')
                    record['stopSentAtMonotonic']=now;self._phase('ground_recovery_stopping')
            elif phase=='ground_recovery_stopping':
                if elapsed>=required:
                    record['stopConfirmed']=True;self.current['groundStopConfirmed']=True
                    self._command(adapter,'disarm');self._phase('ground_recovery_confirming_ground')
            elif phase=='ground_recovery_confirming_ground':
                if self._ground(sample):
                    record['nativeLandedConfirmedAtSensorTimestampNs']=sample['sensorTimestampNs']
                    self._command(adapter,'release');self._phase('ground_recovery_releasing')
                elif elapsed>4:raise VerticalTrialConflict('Native ground after recovery disarm is unconfirmed')
            elif phase=='ground_recovery_releasing':
                if self._ground(sample) and not sample['apiControl']:
                    self._stable_since=now if self._stable_since is None else self._stable_since
                    if now-self._stable_since>=required:
                        record.update(apiReleaseConfirmed=True,finishedAt=datetime.now(timezone.utc).isoformat())
                        self._finish('interrupted_landed',telemetry,'archived_contact_and_fresh_ground_only_recovery')
                        return self.status()
                else:self._stable_since=None
                if elapsed>4:raise VerticalTrialConflict('Ground recovery API release is unconfirmed')
            else:raise ValueError('Unknown ground-only recovery phase')
            self._persist()
        except Exception as error:
            self._quarantine('ground_recovery_failed:'+type(error).__name__+': '+str(error)[:160])
        return self.status()

    def abort(self,binding):
        if not self.current or self.guard is None:raise VerticalTrialConflict('No live vertical trial')
        if _binding(binding)!=self.current['grant']['binding']:raise VerticalTrialConflict('Wrong execution binding')
        if self.current['state'] in _TERMINAL+('quarantined',):return self.status()
        if self.horizontal is not None:self.horizontal.abort(binding)
        else:self.guard.abort(binding)
        self.current['reason']=self.current.get('reason') or 'operator_abort'
        self._persist();return self.status()

    def fault(self,reason):
        """Outer sampling/storage failure: quarantine without invented state or RPC."""
        if not isinstance(reason,str) or not reason.strip():raise ValueError('Explicit fault reason required')
        if self.current and self.current['state'] not in _TERMINAL:self._quarantine(reason[:240])
        return self.status()

    def _command(self,adapter,name,**parameters):
        allowed={'enable','takeoff','climb','stop','hover','land','disarm','release','end_position_control','nudge_vertical','nudge_horizontal','brake_hold_z'}
        if name not in allowed:raise ValueError('Unsupported native vertical primitive')
        if name in ('nudge_horizontal','brake_hold_z'):
            proposal=self.horizontal.status().get('pendingProposal') if self.horizontal is not None else None
            handoff=(name=='brake_hold_z' and self.horizontal is None and
                self.current.get('horizontalStatus',{}).get('handoffReady') is True and
                parameters==dict(hold_z=self.current.get('horizontalAnchorZ')))
            if (self.current['state']!='horizontal' or not self.current.get('horizontalAuthorization') or
                not (handoff or proposal and proposal['action']==name and proposal['parameters']==parameters)):
                raise VerticalTrialConflict('Horizontal primitive requires the current bounded proposal')
        if self.current.get('groundRecovery') and name not in ('stop','hover','disarm','release'):
            raise VerticalTrialConflict('Ground-only recovery forbids flight primitives')
        if name=='land' and not self.current['grant']['limits']['landingAllowed']:raise VerticalTrialConflict('Landing is not independently permitted')
        receipt_id='vertical-receipt-'+uuid.uuid4().hex
        self.current['commandsSent']+=1
        self.current['lastIntent']=dict(action=name,parameters=parameters,receiptId=receipt_id)
        self._persist();self._event('control_intent',action=name,parameters=parameters,receiptId=receipt_id,poseClamp=False)
        try:response=getattr(adapter,name)(**parameters)
        except Exception as error:raise _ControlFailure(name,error) from error
        try:json.dumps(response,allow_nan=False);summary=response
        except (ValueError,TypeError):summary=dict(returnedType=type(response).__name__)
        self._event('control_returned',action=name,receiptId=receipt_id,response=summary,completionStillUnconfirmed=True)
        return receipt_id

    def _quarantine(self,reason):
        self.current.update(state='quarantined',quarantined=True,reason=self.current.get('reason') or reason,faultReason=reason)
        try:self._close_capture_window(reason);self._persist();self._event('quarantined',reason=reason)
        except (OSError,ValueError,_PersistenceFailure):pass

    def _finish(self,state,telemetry,method='native_ground_and_api_confirmation'):
        sample,cross=_crosscheck(telemetry)
        if not self._ground(sample) or sample['apiControl']:raise VerticalTrialConflict('Cannot release unconfirmed vertical ownership')
        self._close_capture_window('trial_finished',telemetry)
        self.current.update(state=state,quarantined=False,finishedAt=datetime.now(timezone.utc).isoformat(),
            lastTelemetry=copy.deepcopy(telemetry),positionCrosscheck=cross,apiReleaseConfirmed=True,
            groundConfirmationMethod=method)
        self._persist();self._event('trial_finished',result=state,missionSuccess='unknown')
        owner=json.loads(self.marker.read_text(encoding='utf-8'))
        if (owner.get('runId')!=self.current['runId'] or owner.get('grant')!=self.current['grant'] or
            owner.get('horizontalAuthorization')!=self.current.get('horizontalAuthorization') or
            owner.get('captureMode')!=self.current.get('captureMode')):
            self._quarantine('ownership_changed_before_release');return
        self.marker.unlink()

    def _ground(self,sample):
        origin=self.current['grant']['origin']
        return (sample['landed'] and sample['speed']<=self.current['grant']['limits']['stationarySpeedMetersPerSecond'] and sample['tiltDeg']<=5 and
            abs(origin['z']-sample['position']['z'])<=.12 and
            math.hypot(sample['position']['x']-origin['x'],sample['position']['y']-origin['y'])<=.2)

    def _observe_collision(self,telemetry,sample):
        """A persistent native timestamp survives a missed transient hit flag.

        Future timestamps stay pending and do not raise the accepted watermark.
        A later fresh sample may pair the same event with a valid sensor time.
        """
        current=_collision_timestamp(telemetry)
        previous=int(self.current.get('lastAcceptedCollisionTimestampNs',self.current['initialCollisionTimestampNs']))
        observed=_collision_timestamp(self.current['lastTelemetry'])
        sensor=int(sample['sensorTimestampNs']);valid_pair=current<=sensor
        advanced=current>previous
        fresh=valid_pair and 0<=sensor-current<=2000000000
        event=advanced and fresh
        state=('future_pending' if not valid_pair else 'timestamp_advanced' if event else
            'stale_timestamp_advanced' if advanced else 'unchanged' if current==previous else 'older_than_watermark')
        result=dict(basis='native_collision_timestamp_advanced',state=state,eventAccepted=event,
            previousAcceptedTimestampNs=str(previous),previousObservedTimestampNs=str(observed),
            timestampNs=str(current),sensorTimestampNs=sample['sensorTimestampNs'],
            ageSeconds=(sensor-current)/1000000000.,hasCollided=telemetry.get('hasCollided'))
        if valid_pair:self.current['lastAcceptedCollisionTimestampNs']=str(max(previous,current))
        self.current['collisionObservation']=result
        return result

    def _support(self,sample,telemetry):
        origin=self.current['grant']['origin']
        near_origin=(sample['tiltDeg']<=5 and abs(origin['z']-sample['position']['z'])<=.12 and
            math.hypot(sample['position']['x']-origin['x'],sample['position']['y']-origin['y'])<=.2)
        at_origin=near_origin and sample['speed']<=self.current['grant']['limits']['stationarySpeedMetersPerSecond']
        # Native ground state is an independent support basis. A single fresh
        # contact is only a candidate; subsequent low-speed observations must
        # continuously support its original point, even when hasCollided drops.
        if at_origin and sample['landed']:return True
        phase=self.current['state'];candidate=self.current.get('contactSupportCandidate')
        if candidate is not None and phase in ('landing','ground_stopping'):
            now=self._now();stamp=int(sample['sensorTimestampNs'])
            gap=now-candidate['lastCheckedMonotonic']
            sensor_gap=(stamp-int(candidate['lastSensorTimestampNs']))/1000000000.
            displacement=math.sqrt(sum((sample['position'][axis]-candidate['contactPoint'][axis])**2 for axis in ('x','y','z')))
            reference=_point(telemetry['referencePosition'])
            reference_displacement=math.sqrt(sum((reference[axis]-candidate['contactPoint'][axis])**2 for axis in ('x','y','z')))
            maximum_gap=self.current['grant']['limits']['maxTelemetryAgeSeconds']
            settling=candidate['state']=='waiting_for_settle'
            within_contact_window=(now-candidate.get('firstCheckedMonotonic',now)<=2.)
            if (candidate['state']=='invalid' or not near_origin or displacement>.02 or reference_displacement>.02 or
                sample['speed']>self.current['grant']['limits']['maxSpeedMetersPerSecond'] or
                (not settling and not at_origin) or
                (candidate['state']!='qualified' and not within_contact_window) or
                not 0<=gap<=maximum_gap or not 0<sensor_gap<=maximum_gap):
                candidate.update(state='invalid',invalidReason='contact_support_continuity_lost',
                    invalidatedSensorTimestampNs=sample['sensorTimestampNs'],
                    lastDisplacementMeters=displacement,lastReferenceDisplacementMeters=reference_displacement,lastObservationGapSeconds=gap)
                self._quarantine('contact_support_continuity_lost');return False
            candidate.update(lastCheckedMonotonic=now,lastSensorTimestampNs=sample['sensorTimestampNs'],
                maxDisplacementMeters=max(candidate['maxDisplacementMeters'],displacement),
                maxReferenceDisplacementMeters=max(candidate.get('maxReferenceDisplacementMeters',0.),reference_displacement))
            if settling and at_origin:candidate['state']='candidate'
            return at_origin
        observation=self.current.get('collisionObservation',{})
        stamp=int(observation.get('timestampNs','0'))
        new_contact=(observation.get('eventAccepted') is True and observation.get('sensorTimestampNs')==sample['sensorTimestampNs'] and
            stamp>int(self.current.get('landingCollisionBaselineNs',self.current['initialCollisionTimestampNs'])) and
            stamp>int(self.current.get('landingStartedSensorTimestampNs',self.current['initialSensorTimestampNs'])))
        reference=_point(telemetry['referencePosition'])
        reference_near_origin=(abs(origin['z']-reference['z'])<=.12 and math.hypot(reference['x']-origin['x'],reference['y']-origin['y'])<=.2)
        pair_distance=math.sqrt(sum((reference[axis]-sample['position'][axis])**2 for axis in ('x','y','z')))
        if near_origin and reference_near_origin and pair_distance<=.02 and sample['speed']<=self.current['grant']['limits']['maxSpeedMetersPerSecond'] and new_contact and self.current['maxHeightMeters']>=.5:
            if phase=='landing':
                self.current['contactSupportCandidate']=dict(state='candidate' if at_origin else 'waiting_for_settle',contactTimestampNs=str(stamp),
                    contactPoint=copy.deepcopy(reference),impactPosition=copy.deepcopy(sample['position']),
                    impactSpeedMetersPerSecond=sample['speed'],firstCheckedMonotonic=self._now(),
                    collisionEvent=copy.deepcopy(observation),originalHasCollided=telemetry.get('hasCollided'),
                    firstSensorTimestampNs=sample['sensorTimestampNs'],
                    lastSensorTimestampNs=sample['sensorTimestampNs'],lastCheckedMonotonic=self._now(),
                    maxDisplacementMeters=0.,maxReferenceDisplacementMeters=0.,maxAllowedDisplacementMeters=.02,
                    tiltBoundDegrees=5.,basis='native_collision_timestamp_advanced_then_continuous_stationary_near_point',
                    contactAgeUsedOnlyForCandidateAdmission=True)
                self._persist();self._event('landing_contact_candidate',candidate=self.current['contactSupportCandidate'])
            return at_origin
        return False

    def _stop(self,adapter,reason=None):
        if reason:self.current['reason']=self.current.get('reason') or reason
        guard=self.guard.status()
        if guard['stopRequestId'] is None:guard=self.guard.abort(self.current['grant']['binding'])
        if not guard['stopSent']:
            finite_handoff=(self.current['state']=='horizontal' and self.horizontal is None and
                self.current.get('horizontalStatus',{}).get('handoffReady') is True)
            receipt=(self._command(adapter,'brake_hold_z',hold_z=self.current['horizontalAnchorZ']) if finite_handoff else
                self._command(adapter,'stop'))
            self.guard.note_stop_sent(self.current['grant']['binding'],receipt,guard['stopRequestId'])
            if not finite_handoff:self._command(adapter,'hover')
        self._phase('stopping')

    def _ground_stop(self,adapter):
        guard=self.guard.status()
        if guard['stopRequestId'] is None:guard=self.guard.abort(self.current['grant']['binding'])
        request_id=guard['stopRequestId']
        attempts=self.current.setdefault('groundStopAttempts',[])
        if any(attempt['requestId']==request_id for attempt in attempts):
            if not guard['stopSent']:self._quarantine('ground_stop_request_already_attempted_without_confirmation')
            elif self.current['state']!='ground_stopping':self._phase('ground_stopping')
            return False
        if len(attempts)>=_MAX_GROUND_STOP_REQUESTS:
            self._quarantine('ground_stop_request_budget_exhausted');return False
        attempt=dict(requestId=request_id,receiptId=None,state='intent_registered')
        attempts.append(attempt)
        receipt=self._command(adapter,'stop')
        attempt['receiptId']=receipt
        if not guard['stopSent']:
            self.guard.note_stop_sent(self.current['grant']['binding'],receipt,request_id)
        self._command(adapter,'hover')
        attempt['state']='returned'
        self.current['groundStopReceiptId']=receipt
        self.current['groundStopRequestId']=request_id
        self.current['groundStopGuardReceiptId']=self.guard.status()['stopReceiptId']
        self._phase('ground_stopping')
        return True

    def _begin_horizontal(self,adapter,telemetry,binding,received):
        from .horizontal_stage import HorizontalStage
        plan=_horizontal_plan(self.current['horizontalAuthorization'])
        deadline=self.guard.export_lease_deadline(require_live=True)
        if self._now()>=plan['sourceValidUntilMonotonic']:
            self.current['reason']='horizontal_source_expired_before_start';return False
        origin=self.current['grant']['origin'];p=telemetry['position']
        if math.hypot(p['x']-origin['x'],p['y']-origin['y'])>.05:
            self.current['reason']='horizontal_home_start_not_confirmed';return False
        self.horizontal=HorizontalStage(binding,origin,plan,p['z'],deadline,self.clock)
        self.current['horizontalAnchorZ']=p['z'];self.current['horizontalCompleted']=False
        self._phase('horizontal');self._event('horizontal_started',authorizationReference=plan['id'],
            anchorZ=p['z'],heartbeatDeadline=deadline,evidenceState='not_collected')
        self._tick_horizontal(adapter,telemetry,binding,received,False)
        return True

    def _close_capture_window(self,reason,telemetry=None):
        """A control-side event only; readers may derive expiry without writing."""
        window=self.current.get('captureWindow') if self.current else None
        if not window or window.get('state')!='open':return
        window.update(state='closed',reason=reason,remainingSeconds=0.,
            closedSensorTimestampNs=(telemetry or self.current.get('lastTelemetry',{})).get('sensorTimestampNs'))
        self._persist();self._event('capture_window_closed',windowId=window['windowId'],reason=reason,
            closedSensorTimestampNs=window['closedSensorTimestampNs'],controlApplied=False)

    def _update_capture_window(self,value,telemetry,received):
        """Publish a fixed part of the existing dwell. No waiting or capture RPC."""
        if self.current.get('captureMode')!=_CAPTURE_MODE:return
        now=self._now();origin=self.current['grant']['origin'];remaining=value.get('checkpointRemainingSeconds',0.)
        ready=(value.get('phase')=='checkpoint' and value.get('stopConfirmed') is True and
            not value.get('quarantined') and not value.get('firstReason') and not self.current.get('reason') and
            value.get('binding')==self.current['grant']['binding'] and
            type(received) in (int,float) and math.isfinite(received) and 0<=now-received<=.5 and
            telemetry.get('simulatorPaused') is False and telemetry.get('apiControl') is True and
            telemetry.get('landed') is False and telemetry.get('speed',1.)<=.05 and
            type(remaining) in (int,float) and 0<remaining<=1.)
        for p in (telemetry['position'],telemetry['referencePosition']):
            ready=ready and math.hypot(p['x']-origin['x']-.4,p['y']-origin['y'])<=.05+1e-9 and 2.6<=origin['z']-p['z']<=3.
        # The receive time precedes step/report time. Using it is conservative:
        # this observation window can never extend the existing one-second dwell.
        expires=received+remaining if ready else now
        remaining=max(0.,expires-now);ready=ready and remaining>0
        old=self.current.get('captureWindow')
        if not ready:
            self._close_capture_window('checkpoint_closed_or_not_eligible',telemetry);return
        if old is None:
            window=dict(windowId='capture-window-'+self.current['runId'].split('-',1)[1],state='open',
                binding=copy.deepcopy(self.current['grant']['binding']),origin=copy.deepcopy(origin),
                anchorZ=self.current['horizontalAnchorZ'],settingsSha256=self.current['grant']['settingsSha256'],
                profileReference=copy.deepcopy(self.current['horizontalAuthorization']['reference']),
                openedSensorTimestampNs=telemetry['sensorTimestampNs'],remainingSeconds=remaining,
                evidenceState='not_collected',acceptedAsCompletionEvidence=False)
            self.current['captureWindow']=window
            self.current['captureWindowTiming']=dict(clockDomain='executor_local_monotonic',
                openedMonotonic=now,expiresMonotonic=expires,lastTelemetryReceivedMonotonic=received)
            self._persist();self._event('capture_window_opened',window=copy.deepcopy(window),
                dwellExtended=False,controlApplied=False)
        elif old.get('state')=='open':
            self.current['captureWindowTiming']['lastTelemetryReceivedMonotonic']=received
            old['remainingSeconds']=max(0.,self.current['captureWindowTiming']['expiresMonotonic']-now)

    def _tick_horizontal(self,adapter,telemetry,binding,received,collision):
        value=self.horizontal.step(telemetry,binding,received,collision)
        self.current['horizontalStatus']=value
        if value.get('firstReason'):self.current['reason']=self.current.get('reason') or value['firstReason']
        self._event('horizontal_telemetry',sample=telemetry,positionCrosscheck=self.current['positionCrosscheck'],stage=value)
        # A slow RPC may itself expire the sample and create a new stop proposal.
        # Dispatch at most the initial proposal plus one distinct bounded stop.
        for dispatch in range(2):
            proposal=value.get('pendingProposal')
            if proposal is None:break
            if dispatch and proposal['action']!='brake_hold_z':break
            if proposal['action']=='brake_hold_z':
                receipts=dict(brake_hold_z=self._command(adapter,'brake_hold_z',**proposal['parameters']))
            elif proposal['action']=='nudge_horizontal':
                receipts=dict(nudge_horizontal=self._command(adapter,'nudge_horizontal',**proposal['parameters']))
            else:raise ValueError('Unknown bounded horizontal proposal')
            self.horizontal.ack(proposal['id'],receipts)
            value=self.horizontal.status();self.current['horizontalStatus']=value
        self._update_capture_window(value,telemetry,received)
        if value.get('firstReason'):self.current['reason']=self.current.get('reason') or value['firstReason']
        if value.get('quarantined'):
            self._quarantine(value.get('firstReason') or value.get('reason') or 'horizontal_unconfirmed');return
        if value.get('handoffReady'):
            origin=self.current['grant']['origin']
            for p in (telemetry['position'],telemetry['referencePosition']):
                if math.hypot(p['x']-origin['x'],p['y']-origin['y'])>.05:
                    raise ValueError('Horizontal handoff must be within the original home tolerance')
            self.current['horizontalCompleted']=(value.get('completed') is True and not value.get('firstReason') and
                value.get('checkpoint',{}).get('state')=='visited')
            self._event('horizontal_handoff',stage=value,originalHomeRetained=True)
            self.guard=VerticalGuard(binding,origin,self.current['grant']['limits'],self.clock,
                initial_heartbeat_deadline=value['heartbeatDeadline'])
            self.horizontal=None
            self._stop(adapter)  # New receipt and fresh stop; never inherit transport as stop proof.
        self._persist()

    def _emergency_horizontal_brake(self,adapter,reason):
        if self.horizontal is None:return
        value=self.horizontal.fail(reason);proposal=value.get('pendingProposal')
        if proposal and proposal['action']=='brake_hold_z':
            receipt=self._command(adapter,'brake_hold_z',**proposal['parameters'])
            self.horizontal.ack(proposal['id'],dict(brake_hold_z=receipt))
        self.current['horizontalStatus']=self.horizontal.status()

    def tick(self,adapter,telemetry,binding,received_at=None):
        if not self.current or self.current['state'] in _TERMINAL or self.current['state']=='quarantined':return self.status()
        expected=self.current.get('groundRecoveryBinding') or self.current['grant']['binding']
        try:matches=_binding(binding)==expected
        except ValueError:matches=False
        if not matches:
            self._quarantine('execution_binding_changed');return self.status()
        if self.current.get('groundRecovery'):
            return self._tick_ground_recovery(adapter,telemetry,binding,received_at)
        try:
            now=self._now();received=now if received_at is None else received_at
            sample,cross=_crosscheck(telemetry)
            if type(received) not in (int,float) or not math.isfinite(received) or not 0<=now-received<=self.current['grant']['limits']['maxTelemetryAgeSeconds']:
                raise ValueError('Stale or future telemetry receive time')
            stamp=int(sample['sensorTimestampNs'])
            if self._last_stamp is not None and stamp<=self._last_stamp:raise ValueError('Frozen or reversed telemetry')
            collision=self._observe_collision(telemetry,sample)
            self._last_stamp=stamp;self.current['lastTelemetry']=copy.deepcopy(telemetry);self.current['positionCrosscheck']=cross
            origin=self.current['grant']['origin'];height=origin['z']-sample['position']['z']
            drift=math.hypot(sample['position']['x']-origin['x'],sample['position']['y']-origin['y'])
            self.current['maxHeightMeters']=max(self.current['maxHeightMeters'],height)
            self.current['maxHorizontalDriftMeters']=max(self.current['maxHorizontalDriftMeters'],drift)
            self.current['targetReached']=self.current['targetReached'] or height>=2.8
            if self.current['state']=='horizontal':
                self._tick_horizontal(adapter,telemetry,binding,received,collision['eventAccepted'])
                return self.status()
            guard=self.guard.observe(telemetry,binding,received)
            self.current['guardStatus']=guard
            if guard['heartbeatExpired']:self.current['reason']=self.current.get('reason') or 'heartbeat_expired'
            self._event('telemetry',sample=telemetry,positionCrosscheck=cross,guard=guard,collisionObservation=collision)
            phase=self.current['state'];elapsed=now-self._phase_at
            if phase=='queued':
                if (guard['heartbeatExpired'] or guard['state']=='quarantined' or guard['reasons'] or
                    guard['stopRequestId'] is not None or self.current.get('reason')):
                    self.current['reason']=self.current.get('reason') or next(iter(guard['reasons']),'guard_stop_before_start')
                    self._finish('preflight_rejected',telemetry);return self.status()
                if not self._ground(sample) or sample['apiControl']:raise ValueError('Ground state changed before enabling')
                self._command(adapter,'enable');self._phase('armed');return self.status()
            if phase in ('armed','taking_off','ascending','correcting','stopping','holding','landing','ground_stopping') and not sample['apiControl']:
                self._quarantine('api_ownership_lost');return self.status()
            if (phase in ('stopping','holding') and height>.15 and collision['eventAccepted'] and
                int(collision['timestampNs'])>int(self.current.get('takeoffStartedSensorTimestampNs',self.current['initialSensorTimestampNs']))):
                self._stop(adapter,'new_collision');return self.status()
            limits=self.current['grant']['limits']
            hard_fault=next((name for bad,name in (
                (height>3.+1e-9,'vertical_rise_limit_exceeded'),
                (height < -limits['maxDescentMeters']-1e-9,'descent_below_origin_limit'),
                (drift>limits['maxHorizontalDriftMeters'],'horizontal_drift_limit_exceeded'),
                (sample['speed']>limits['maxSpeedMetersPerSecond'],'speed_limit_exceeded'),
                (sample['tiltDeg']>limits['maxTiltDegrees'],'tilt_limit_exceeded')) if bad),None)
            if hard_fault and phase in ('holding','landing','ground_stopping','confirming_ground','releasing'):
                if self.current.get('recoveryStopIssued'):
                    self._quarantine('repeated_recovery_envelope_fault:'+hard_fault)
                else:
                    self.current['recoveryStopIssued']=True;self._stop(adapter,hard_fault)
                return self.status()
            if phase in ('armed','taking_off','ascending','correcting'):
                new_collision=(collision['eventAccepted'] and
                    int(collision['timestampNs'])>int(self.current.get('takeoffStartedSensorTimestampNs',self.current['initialSensorTimestampNs'])) and height>.15)
                faults=[reason for reason in guard['reasons'] if reason!='vertical_target_reached']
                if self.current.get('reason') or faults or new_collision:
                    self._stop(adapter,self.current.get('reason') or ('new_collision' if new_collision else faults[0]));return self.status()
                if guard['stopRequestId'] is not None:
                    self._stop(adapter);return self.status()
            if phase=='armed':
                if not sample['apiControl']:raise ValueError('API ownership not confirmed after enabling')
                self.current['takeoffStartedSensorTimestampNs']=sample['sensorTimestampNs']
                self._command(adapter,'takeoff');self._phase('taking_off')
            elif phase=='taking_off':
                if not sample['landed'] and height>=.5:
                    self._command(adapter,'climb',z=origin['z']-3.);self._phase('ascending')
                elif elapsed>16:self._stop(adapter,'takeoff_timeout')
            elif phase=='ascending':
                if not sample['landed'] and height>=2.8:self._stop(adapter)
                elif 2.<=height<2.8 and sample['speed']<.15:
                    self._stable_since=now if self._stable_since is None else self._stable_since
                    if now-self._stable_since>=.5:
                        if hasattr(adapter,'end_position_control') and hasattr(adapter,'nudge_vertical'):
                            self._command(adapter,'end_position_control');self._phase('correcting')
                        else:self._stop(adapter,'native_settled_below_target')
                else:self._stable_since=None
                if elapsed>16 and self.current['state']=='ascending':self._stop(adapter,'climb_timeout')
            elif phase=='correcting':
                if height>=2.8:self._stop(adapter)
                elif elapsed>5 or self.current['correctionPulses']>=20:self._stop(adapter,'correction_budget_exhausted')
                elif sample['landed'] or height<2. or sample['speed']>.3:self._stop(adapter,'correction_state_outside_registered_window')
                elif (self.current['correctionPulses']>0 or sample['speed']<.15) and now-self.current.get('lastCorrectionAt',-1)>=.2-1e-9:
                    self.current['correctionPulses']+=1;self.current['lastCorrectionAt']=now
                    self._command(adapter,'nudge_vertical')
            elif phase=='stopping':
                self.current['stopConfirmed']=guard['stopConfirmed']
                if guard['stopConfirmed']:self._phase('holding')
                elif elapsed>5:self._quarantine('stop_not_confirmed')
            elif phase=='holding':
                if not guard['stopConfirmed']:
                    self._stop(adapter);return self.status()
                if (elapsed>=1 and self.current.get('horizontalAuthorization') and
                    not self.current.get('horizontalCompleted') and not self.current.get('reason') and
                    self.current['targetReached']):
                    if self._begin_horizontal(adapter,telemetry,binding,received):return self.status()
                if self._support(sample,telemetry):
                    self._stable_since=now if self._stable_since is None else self._stable_since
                    if now-self._stable_since>=1:
                        self._ground_stop(adapter)
                elif elapsed>=1 and self.current['grant']['limits']['landingAllowed']:
                    if self.current.get('landingAttempts',0):
                        self._quarantine('landing_already_attempted');return self.status()
                    self.current['landingAttempts']=1
                    self.current['landingCollisionBaselineNs']=self.current['lastAcceptedCollisionTimestampNs']
                    self.current['landingStartedSensorTimestampNs']=sample['sensorTimestampNs']
                    self._phase('landing');self._command(adapter,'land');self.current['landingCommandSent']=True
            elif phase=='landing':
                if self._support(sample,telemetry):
                    self._stable_since=now if self._stable_since is None else self._stable_since
                    if now-self._stable_since>=1:
                        candidate=self.current.get('contactSupportCandidate')
                        if not sample['landed'] and candidate is not None:
                            candidate.update(state='qualified',qualifiedAtSensorTimestampNs=sample['sensorTimestampNs'],
                                qualificationStableSeconds=now-self._stable_since)
                        self.current['groundSupport']=dict(nativeLanded=sample['landed'],sameOrigin=True,
                            contactTimestampNs=str(telemetry.get('collisionTimestampNs','0')),stableSeconds=now-self._stable_since,
                            supportMethod='native_landed_stationary_near_origin' if sample['landed'] else 'qualified_contact_with_continuous_stationary_support')
                        self._ground_stop(adapter)
                else:self._stable_since=None
                if elapsed>22 and self.current['state']=='landing':self._quarantine('landing_not_confirmed')
            elif phase=='ground_stopping':
                supported=self._support(sample,telemetry)
                if self.current['state']=='quarantined':return self.status()
                if guard['stopRequestId']!=self.current.get('groundStopRequestId') or not guard['stopSent']:
                    if supported:self._ground_stop(adapter)
                    else:self._stable_since=None
                    if self.current['state']=='ground_stopping' and not supported and elapsed>5:
                        self._quarantine('ground_stop_not_confirmed')
                    return self.status()
                if supported and guard['stopConfirmed']:
                    self._stable_since=now if self._stable_since is None else self._stable_since
                    if now-self._stable_since>=self.current['grant']['limits']['settleSeconds']:
                        self.current['groundStopConfirmed']=True
                        self._command(adapter,'disarm');self._phase('confirming_ground')
                else:self._stable_since=None
                if elapsed>5 and self.current['state']=='ground_stopping':self._quarantine('ground_stop_not_confirmed')
            elif phase=='confirming_ground':
                if self._ground(sample):self._command(adapter,'release');self._phase('releasing')
                elif elapsed>4:self._quarantine('native_ground_after_disarm_not_confirmed')
            elif phase=='releasing':
                if self._ground(sample) and not sample['apiControl']:
                    self._stable_since=now if self._stable_since is None else self._stable_since
                    if now-self._stable_since>=max(.3,self.current['grant']['limits']['settleSeconds']) and (guard['releaseEligible'] or guard['heartbeatExpired']):
                        failed=(self.current.get('reason') or not self.current['targetReached'] or
                            self.current.get('horizontalAuthorization') and not self.current.get('horizontalCompleted'))
                        self._finish('failed_landed' if failed else 'passed',telemetry)
                else:self._stable_since=None
                if elapsed>4:self._quarantine('api_release_not_confirmed')
            else:raise ValueError('Unknown vertical trial phase')
            if self.current['state'] not in _TERMINAL:self._persist()
        except Exception as error:
            reason=type(error).__name__+': '+str(error)[:180]
            if self.current['state']=='horizontal':
                # No generic vertical recovery can land at an unverified away point.
                if (not isinstance(error,_PersistenceFailure) and
                    (not isinstance(error,_ControlFailure) or error.action=='nudge_horizontal')):
                    try:self._emergency_horizontal_brake(adapter,reason)
                    except Exception:pass
                self._quarantine(reason)
            elif (isinstance(error,_PersistenceFailure) or self.current['state'] in _TERMINAL or
                isinstance(error,_ControlFailure) and error.action in ('enable','land','stop','hover','disarm','release')):
                self._quarantine(reason)
            elif self.current['state'] in ('queued',) and not self.current['commandsSent']:
                try:self.current['reason']=reason;self._finish('preflight_rejected',telemetry)
                except Exception:self._quarantine(reason)
            elif self.current['state'] not in ('stopping','landing','ground_stopping','confirming_ground','releasing'):
                try:self._stop(adapter,reason)
                except Exception:self._quarantine(reason)
            else:self._quarantine(reason)
        return self.status()

    def reconcile_ground(self,telemetry,binding=None,received_at=None):
        """Explicit read-only fresh-ground reconciliation; never replays motion."""
        if not self.current or self.current['state']!='quarantined' or not self.current.get('grant'):
            raise VerticalTrialConflict('No reconcilable quarantined trial')
        expected=self.current['grant']['binding'];actual=_binding(expected if binding is None else binding)
        if any(actual[key]!=expected[key] for key in ('runId','commandId','planSha256','sceneGeneration')):
            raise VerticalTrialConflict('Ground reconciliation belongs to another run/scene')
        now=self._now();received=now if received_at is None else received_at
        try:sample,_=_crosscheck(telemetry)
        except (ValueError,TypeError):
            self._reconcile_since=None;raise VerticalTrialConflict('Ground cross-check is not valid')
        if (type(received) not in (int,float) or not math.isfinite(received) or not 0<=now-received<=1 or
            not self._ground(sample) or sample['apiControl'] or
            any(abs(sample['position'][axis]-self.current['grant']['origin'][axis])>.02 for axis in ('x','y','z'))):
            self._reconcile_since=None;raise VerticalTrialConflict('Current ground/API state not confirmed')
        stamp=int(sample['sensorTimestampNs'])
        if self._last_stamp is not None and stamp<=self._last_stamp:
            self._reconcile_since=None;raise VerticalTrialConflict('Ground telemetry must advance')
        self._last_stamp=stamp;self._reconcile_since=now if self._reconcile_since is None else self._reconcile_since
        if now-self._reconcile_since>=1:
            self.current['reconciledExecutorInstance']=actual['executorInstance']
            self._finish('interrupted_landed',telemetry,'explicit_fresh_ground_reconciliation')
        return self.status()
