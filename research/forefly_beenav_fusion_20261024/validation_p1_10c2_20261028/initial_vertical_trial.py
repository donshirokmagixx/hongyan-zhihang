"""Journalled native vertical experiment driven only by the sole executor.

An internal validated grant is required. HTTP dictionaries are not grants.
Transport receipts do not establish stopped motion or ground support. Restart
never replays flight; unresolved work remains owned until a fresh ground check.
"""
import copy
from datetime import datetime, timezone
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

_TERMINAL=('passed','failed_landed','preflight_rejected','interrupted_landed')
_TOKEN=object()


class ValidatedTrialGrant:
    """Server-internal output, after the admission loader verified provenance."""
    def __init__(self,token,data):
        if token is not _TOKEN:raise ValueError('Use the trusted grant factory')
        self._data=copy.deepcopy(data)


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


class VerticalTrial:
    def __init__(self,root,clock=time.monotonic):
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.clock=clock;self.marker=self.root/'vertical_trial_unresolved.json'
        self.current=None;self.guard=None;self._phase_at=self._now();self._stable_since=None
        self._last_stamp=None;self._reconcile_since=None
        if self.marker.exists():
            try:
                if self.marker.stat().st_size>256*1024:raise ValueError('Unresolved record too large')
                value=json.loads(self.marker.read_text(encoding='utf-8'))
                grant=value['grant'];self._validate_stored_grant(grant)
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
                if old.get('runId')!=self.current['runId'] or old.get('grant')!=self.current['grant']:
                    raise _PersistenceFailure('Vertical ownership marker changed')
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
            missionSuccess='unknown',scope='native_vertical_trial_only',motionReplayAllowed=False,
            flightControlApplied=value.get('commandsSent',0)>0,controlApplied=value.get('commandsSent',0)>0,
            result=dict(outcome=value['state'] if value['state'] in _TERMINAL else 'unknown',
                targetReached=value.get('targetReached',False),maxHeightMeters=value.get('maxHeightMeters',0),
                maxHorizontalDriftMeters=value.get('maxHorizontalDriftMeters',0),correctionPulses=value.get('correctionPulses',0)),
            correctionLimits=dict(nativeVerticalVelocityMetersPerSecond=-.2,durationSeconds=.2,
                maxCommandedRiseMetersPerPulse=.04,maxPulses=20,maxSeconds=5,
                startingHeightMeters=[2.,2.8],startingSpeedBelowMetersPerSecond=.15,
                subsequentPulseSpeedAtMostMetersPerSecond=.3,targetToleranceMeters=.2))
        return value

    def begin(self,grant,telemetry):
        if not isinstance(grant,ValidatedTrialGrant):raise ValueError('A server-validated grant object is required')
        if self.marker.exists() or self.status()['active']:raise VerticalTrialConflict('Vertical trial active or unresolved')
        data=copy.deepcopy(grant._data);self._validate_stored_grant(data)
        sample,cross=_crosscheck(telemetry)
        origin=data['origin']
        if (not sample['landed'] or sample['apiControl'] or sample['speed']>.05 or sample['tiltDeg']>5 or
            math.sqrt(sum((sample['position'][k]-origin[k])**2 for k in origin))>.01):
            raise VerticalTrialConflict('Fresh stationary ground reference does not match the grant')
        self.current=dict(schemaVersion='1.0',runId=data['binding']['runId'],grant=data,state='queued',quarantined=False,
            reason=None,commandsSent=0,correctionPulses=0,maxHeightMeters=0.,maxHorizontalDriftMeters=0.,
            initialCollisionTimestampNs=str(telemetry.get('collisionTimestampNs','0')),
            initialSensorTimestampNs=sample['sensorTimestampNs'],lastTelemetry=copy.deepcopy(telemetry),
            positionCrosscheck=cross,targetReached=False,stopConfirmed=False,landingCommandSent=False,
            apiReleaseConfirmed=False,guardStatus=None,lastIntent=None)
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
        self.guard.heartbeat(binding)
        return dict(accepted=True,runId=self.current['runId'])

    def abort(self,binding):
        if not self.current or self.guard is None:raise VerticalTrialConflict('No live vertical trial')
        if _binding(binding)!=self.current['grant']['binding']:raise VerticalTrialConflict('Wrong execution binding')
        if self.current['state'] in _TERMINAL+('quarantined',):return self.status()
        self.guard.abort(binding)
        self.current['reason']=self.current.get('reason') or 'operator_abort'
        self._persist();return self.status()

    def fault(self,reason):
        """Outer sampling/storage failure: quarantine without invented state or RPC."""
        if not isinstance(reason,str) or not reason.strip():raise ValueError('Explicit fault reason required')
        if self.current and self.current['state'] not in _TERMINAL:self._quarantine(reason[:240])
        return self.status()

    def _command(self,adapter,name,**parameters):
        allowed={'enable','takeoff','climb','stop','hover','land','disarm','release','end_position_control','nudge_vertical'}
        if name not in allowed:raise ValueError('Unsupported native vertical primitive')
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
        try:self._persist();self._event('quarantined',reason=reason)
        except (OSError,ValueError,_PersistenceFailure):pass

    def _finish(self,state,telemetry,method='native_ground_and_api_confirmation'):
        sample,cross=_crosscheck(telemetry)
        if not self._ground(sample) or sample['apiControl']:raise VerticalTrialConflict('Cannot release unconfirmed vertical ownership')
        self.current.update(state=state,quarantined=False,finishedAt=datetime.now(timezone.utc).isoformat(),
            lastTelemetry=copy.deepcopy(telemetry),positionCrosscheck=cross,apiReleaseConfirmed=True,
            groundConfirmationMethod=method)
        self._persist();self._event('trial_finished',result=state,missionSuccess='unknown')
        owner=json.loads(self.marker.read_text(encoding='utf-8'))
        if owner.get('runId')!=self.current['runId'] or owner.get('grant')!=self.current['grant']:
            self._quarantine('ownership_changed_before_release');return
        self.marker.unlink()

    def _ground(self,sample):
        origin=self.current['grant']['origin']
        return (sample['landed'] and sample['speed']<=self.current['grant']['limits']['stationarySpeedMetersPerSecond'] and sample['tiltDeg']<=5 and
            abs(origin['z']-sample['position']['z'])<=.12 and
            math.hypot(sample['position']['x']-origin['x'],sample['position']['y']-origin['y'])<=.2)

    def _support(self,sample,telemetry):
        origin=self.current['grant']['origin']
        at_origin=(sample['speed']<=self.current['grant']['limits']['stationarySpeedMetersPerSecond'] and sample['tiltDeg']<=5 and abs(origin['z']-sample['position']['z'])<=.12 and
            math.hypot(sample['position']['x']-origin['x'],sample['position']['y']-origin['y'])<=.2)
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
            maximum_gap=self.current['grant']['limits']['maxTelemetryAgeSeconds']
            if (candidate['state']=='invalid' or not at_origin or displacement>.02 or
                not 0<=gap<=maximum_gap or not 0<sensor_gap<=maximum_gap):
                candidate.update(state='invalid',invalidReason='contact_support_continuity_lost',
                    invalidatedSensorTimestampNs=sample['sensorTimestampNs'],
                    lastDisplacementMeters=displacement,lastObservationGapSeconds=gap)
                self._quarantine('contact_support_continuity_lost');return False
            candidate.update(lastCheckedMonotonic=now,lastSensorTimestampNs=sample['sensorTimestampNs'],
                maxDisplacementMeters=max(candidate['maxDisplacementMeters'],displacement))
            return True
        try:
            stamp=int(telemetry.get('collisionTimestampNs','0'))
            new_contact=(telemetry.get('hasCollided') is True and
                stamp>int(self.current.get('landingCollisionBaselineNs',self.current['initialCollisionTimestampNs'])) and
                0<=int(sample['sensorTimestampNs'])-stamp<=2000000000)
        except (ValueError,TypeError):new_contact=False
        if at_origin and new_contact and self.current['maxHeightMeters']>=.5:
            if phase=='landing':
                self.current['contactSupportCandidate']=dict(state='candidate',contactTimestampNs=str(stamp),
                    contactPoint=copy.deepcopy(sample['position']),firstSensorTimestampNs=sample['sensorTimestampNs'],
                    lastSensorTimestampNs=sample['sensorTimestampNs'],lastCheckedMonotonic=self._now(),
                    maxDisplacementMeters=0.,maxAllowedDisplacementMeters=.02,
                    tiltBoundDegrees=5.,basis='fresh_landing_contact_then_continuous_stationary_near_point',
                    contactAgeUsedOnlyForCandidateAdmission=True)
                self._persist();self._event('landing_contact_candidate',candidate=self.current['contactSupportCandidate'])
            return True
        return False

    def _stop(self,adapter,reason=None):
        if reason:self.current['reason']=self.current.get('reason') or reason
        guard=self.guard.status()
        if guard['stopRequestId'] is None:guard=self.guard.abort(self.current['grant']['binding'])
        if not guard['stopSent']:
            receipt=self._command(adapter,'stop')
            self.guard.note_stop_sent(self.current['grant']['binding'],receipt,guard['stopRequestId'])
            self._command(adapter,'hover')
        self._phase('stopping')

    def _ground_stop(self,adapter):
        guard=self.guard.status()
        if guard['stopRequestId'] is None:guard=self.guard.abort(self.current['grant']['binding'])
        receipt=self._command(adapter,'stop')
        if not guard['stopSent']:
            self.guard.note_stop_sent(self.current['grant']['binding'],receipt,guard['stopRequestId'])
        self._command(adapter,'hover')
        self.current['groundStopReceiptId']=receipt
        self._phase('ground_stopping')

    def tick(self,adapter,telemetry,binding,received_at=None):
        if not self.current or self.current['state'] in _TERMINAL or self.current['state']=='quarantined':return self.status()
        try:matches=_binding(binding)==self.current['grant']['binding']
        except ValueError:matches=False
        if not matches:
            self._quarantine('execution_binding_changed');return self.status()
        try:
            now=self._now();received=now if received_at is None else received_at
            sample,cross=_crosscheck(telemetry)
            if type(received) not in (int,float) or not math.isfinite(received) or not 0<=now-received<=self.current['grant']['limits']['maxTelemetryAgeSeconds']:
                raise ValueError('Stale or future telemetry receive time')
            stamp=int(sample['sensorTimestampNs'])
            if self._last_stamp is not None and stamp<=self._last_stamp:raise ValueError('Frozen or reversed telemetry')
            self._last_stamp=stamp;self.current['lastTelemetry']=copy.deepcopy(telemetry);self.current['positionCrosscheck']=cross
            guard=self.guard.observe(telemetry,binding,received)
            self.current['guardStatus']=guard
            if guard['heartbeatExpired']:self.current['reason']=self.current.get('reason') or 'heartbeat_expired'
            origin=self.current['grant']['origin'];height=origin['z']-sample['position']['z']
            drift=math.hypot(sample['position']['x']-origin['x'],sample['position']['y']-origin['y'])
            self.current['maxHeightMeters']=max(self.current['maxHeightMeters'],height)
            self.current['maxHorizontalDriftMeters']=max(self.current['maxHorizontalDriftMeters'],drift)
            self.current['targetReached']=self.current['targetReached'] or height>=2.8
            self._event('telemetry',sample=telemetry,positionCrosscheck=cross,guard=guard)
            phase=self.current['state'];elapsed=now-self._phase_at
            if phase=='queued':
                if guard['heartbeatExpired'] or self.current.get('reason'):
                    self.current['reason']=self.current.get('reason') or 'lease_expired_before_start'
                    self._finish('preflight_rejected',telemetry);return self.status()
                if not self._ground(sample) or sample['apiControl']:raise ValueError('Ground state changed before enabling')
                self._command(adapter,'enable');self._phase('armed');return self.status()
            if phase in ('armed','taking_off','ascending','correcting','stopping','holding','landing','ground_stopping') and not sample['apiControl']:
                self._quarantine('api_ownership_lost');return self.status()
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
                try:new_collision=telemetry.get('hasCollided') is True and int(telemetry.get('collisionTimestampNs','0'))>int(self.current['initialCollisionTimestampNs']) and height>.15
                except (ValueError,TypeError):new_collision=True
                faults=[reason for reason in guard['reasons'] if reason!='vertical_target_reached']
                if self.current.get('reason') or faults or new_collision:
                    self._stop(adapter,self.current.get('reason') or ('new_collision' if new_collision else faults[0]));return self.status()
                if guard['stopRequestId'] is not None:
                    self._stop(adapter);return self.status()
            if phase=='armed':
                if not sample['apiControl']:raise ValueError('API ownership not confirmed after enabling')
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
                if self._support(sample,telemetry):
                    self._stable_since=now if self._stable_since is None else self._stable_since
                    if now-self._stable_since>=1:
                        self._ground_stop(adapter)
                elif elapsed>=1 and self.current['grant']['limits']['landingAllowed']:
                    if self.current.get('landingAttempts',0):
                        self._quarantine('landing_already_attempted');return self.status()
                    self.current['landingAttempts']=1
                    self.current['landingCollisionBaselineNs']=str(telemetry.get('collisionTimestampNs','0'))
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
                if self._support(sample,telemetry) and guard['stopConfirmed']:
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
                        self._finish('failed_landed' if self.current.get('reason') or not self.current['targetReached'] else 'passed',telemetry)
                else:self._stable_since=None
                if elapsed>4:self._quarantine('api_release_not_confirmed')
            else:raise ValueError('Unknown vertical trial phase')
            if self.current['state'] not in _TERMINAL:self._persist()
        except Exception as error:
            reason=type(error).__name__+': '+str(error)[:180]
            if (isinstance(error,_PersistenceFailure) or self.current['state'] in _TERMINAL or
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
