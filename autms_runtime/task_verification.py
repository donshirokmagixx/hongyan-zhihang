"""Read verified source records into independent evidence-audit snapshots.

No endpoint accepts user verdicts, graph definitions, clock overrides or actions.
Saved snapshots never update a mission, a controller, its budget or training labels.
"""
import copy
from datetime import datetime,timezone,timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

from .artifacts import observation,depth_file,perception_result
from .configuration import VERSION_KEYS
from .store import Conflict,MissionNotFound
from .task_evidence import evaluate_graph,repair_impact,validate_graph

RULE_VERSION='p20-evidence-r1'
_ID=re.compile(r'verification-[a-f0-9]{32}')
_TOKEN=re.compile(r'[A-Za-z0-9_.:-]{1,128}')
_LIMIT=2*1024*1024

def _raw(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')

def _hash(value):return hashlib.sha256(_raw(value)).hexdigest()

def _json(raw):
    def unique(items):
        value={}
        for key,item in items:
            if key in value:raise ValueError('Duplicate verification source JSON key')
            value[key]=item
        return value
    return json.loads(raw,object_pairs_hook=unique,parse_constant=lambda _:(_ for _ in ()).throw(ValueError('Non-finite verification source')))

def _same(a,b):return _raw(a)==_raw(b)

def _time(value):
    if not isinstance(value,str) or not 1<=len(value)<=80:raise ValueError('An explicit recorded UTC time is required')
    stamp=datetime.fromisoformat(value.replace('Z','+00:00'))
    if stamp.tzinfo is None:raise ValueError('Naive recorded times cannot be compared')
    return stamp.astimezone(timezone.utc)

def _now():return datetime.now(timezone.utc).isoformat()

def source_ref(value):
    if not isinstance(value,dict) or set(value)!={'kind','id','runId'}:raise ValueError('Expected exact source kind, id and runId')
    kind=value['kind'];identifier=value['id'];run=value['runId']
    prefix={'mission':'mission-','observation_task':'observation-task-'}.get(kind)
    if prefix is None or not isinstance(identifier,str) or not re.fullmatch(prefix+r'[a-f0-9]{32}',identifier):
        raise ValueError('Invalid verification source')
    run_prefix='run-' if kind=='mission' else 'vertical-'
    if run is not None and (not isinstance(run,str) or not re.fullmatch(run_prefix+r'[a-f0-9]{32}',run)):
        raise ValueError('Invalid source run identity')
    return copy.deepcopy(value)

class _Files:
    def __init__(self,root):self.root=Path(root).resolve();self.fingerprints={};self.bytes_read=0

    def safe(self,path):
        path=Path(path)
        if not path.is_absolute():path=self.root/path
        relative=path.relative_to(self.root);current=self.root
        for part in relative.parts:
            current=current/part
            if current.is_symlink():raise ValueError('Verification sources cannot contain symlinks')
            try:
                if getattr(current.lstat(),'st_file_attributes',0)&0x400:raise ValueError('Verification sources cannot contain reparse points')
            except FileNotFoundError:pass
        path.resolve().relative_to(self.root)
        return path

    def read(self,path,limit=16*1024*1024):
        path=self.safe(path);key=path.relative_to(self.root).as_posix()
        if not path.exists():
            self.fingerprints[key]=None
            raise FileNotFoundError(key)
        if not path.is_file() or path.stat().st_size>limit:raise ValueError('Verification source exceeds its file limit')
        raw=path.read_bytes()
        if len(raw)>limit:raise ValueError('Verification source grew beyond its limit')
        digest=hashlib.sha256(raw).hexdigest()
        if key in self.fingerprints and self.fingerprints[key]!=digest:raise Conflict('Verification source changed during reading')
        self.fingerprints[key]=digest;self.bytes_read+=len(raw)
        return raw

    def unchanged(self):
        for key,expected in list(self.fingerprints.items()):
            path=self.safe(self.root/key)
            if expected is None:
                if path.exists():return False
            elif not path.is_file() or path.stat().st_size>16*1024*1024 or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
                return False
        return True

class _Graph:
    def __init__(self,source,bindings):self.source=source;self.bindings=bindings;self.nodes=[];self.edges=[];self.evidence=[];self.required=[];self.issues=[]

    def node(self,node_id,label,predicate,scope='historical_fact',calibrated=False,bindings=(),hard=False,required=True):
        self.nodes.append(dict(nodeId=node_id,label=label,predicate=predicate,temporalScope=scope,
            requiresCalibration=calibrated,requiredBindings=list(bindings),hardConstraint=hard))
        if required:self.required.append(node_id)
        return node_id

    def edge(self,a,b,kind='evidence'):self.edges.append({'from':a,'to':b,'kind':kind})

    def fact(self,node_id,evidence_id,stamp,authority,refs,verdict='satisfied',valid_until=None,bindings=None):
        _time(stamp)
        value=dict(evidenceId=evidence_id,nodeId=node_id,source=copy.deepcopy(self.source),
            bindings=copy.deepcopy(self.bindings if bindings is None else bindings),verdict=verdict,authority=authority,
            availableAt=stamp,occurredAt=stamp,artifactRefs=copy.deepcopy(refs))
        if valid_until is not None:value['validUntil']=valid_until
        self.evidence.append(value)

    def finish(self,contract_sha):
        graph=dict(schemaVersion='1.0',source=self.source,nodes=self.nodes,edges=self.edges,requiredNodeIds=self.required)
        graph['graphId']='graph-'+_hash(dict(graph=graph,contractSha256=contract_sha,ruleVersion=RULE_VERSION))[:32]
        return validate_graph(graph)

def _event_prefix(events,as_of,source,field):
    prefix=[]
    for event in events:
        if not isinstance(event,dict) or not isinstance(event.get('recordedAt'),str):raise ValueError('Recorded events require an explicit availability time')
        if field=='runId' and event.get('runId')!=source['runId']:raise ValueError('Native event belongs to another run')
        if field=='missionId' and event.get('missionId')!=source['id']:raise ValueError('Mission event belongs to another source')
        if _time(event['recordedAt'])<=_time(as_of):prefix.append(event)
    return prefix

class TaskVerifications:
    def __init__(self,runtime,clock=None):
        self.runtime=runtime;self.root=Path(runtime.store.root).resolve();self.directory=self.root/'task_verifications'
        self.clock=clock or _now

    def _path(self,identifier):
        if not isinstance(identifier,str) or not _ID.fullmatch(identifier):raise ValueError('Invalid verification ID')
        return _Files(self.root).safe(self.directory/(identifier+'.json'))

    def _load(self,identifier):
        path=self._path(identifier)
        try:
            if path.stat().st_size>_LIMIT:raise ValueError('Verification snapshot exceeds bound')
            raw=path.read_bytes()
        except FileNotFoundError:raise MissionNotFound(identifier) from None
        if len(raw)>_LIMIT:raise ValueError('Verification snapshot exceeds bound')
        def unique(items):
            value={}
            for key,item in items:
                if key in value:raise ValueError('Duplicate verification JSON key')
                value[key]=item
            return value
        value=json.loads(raw,object_pairs_hook=unique,parse_constant=lambda _:(_ for _ in ()).throw(ValueError('Non-finite snapshot')))
        report=value.get('report')
        if (value.get('schemaVersion')!='1.0' or not isinstance(report,dict) or report.get('verificationId')!=identifier or
            value.get('reportSha256')!=_hash(report) or report.get('ruleVersion')!=RULE_VERSION or
            report.get('snapshotOnly') is not True or report.get('executionEligible') is not False or
            report.get('acceptedAsCompletionEvidence') is not False):raise ValueError('Verification snapshot identity or digest differs')
        source_ref(report['source']);validate_graph(report['graph'])
        return value

    def read(self,identifier):
        with self.runtime.operations:return copy.deepcopy(self._load(identifier)['report'])

    def list(self,source):
        source=source_ref(source)
        with self.runtime.operations:
            _Files(self.root).safe(self.directory)
            paths=sorted(self.directory.glob('verification-*.json'))
            if len(paths)>256:raise ValueError('Verification archive exceeds bound')
            reports=[self._load(path.stem)['report'] for path in paths]
            return [dict(id=r['verificationId'],source=r['source'],createdAt=r['createdAt'],asOf=r['asOf'],
                         subject=r['subject'],overallState=r['evaluation']['overallState'])
                    for r in sorted(reports,key=lambda r:(r['createdAt'],r['verificationId']),reverse=True) if r['source']==source]

    def _native(self,source,files,as_of):
        task=self.runtime.observation_tasks.get(source['id'])
        if task['runId']!=source['runId']:raise ValueError('Verification source run differs from its task')
        if task['state'] not in ('draft','blocked','rejected','reconciled'):raise Conflict('Finish and reconcile the exact observation task before auditing its evidence')
        task_raw=files.read(self.root/'observation_tasks'/(source['id']+'.json'),_LIMIT)
        if not _same(_json(task_raw),task):raise Conflict('Task record changed before source fingerprinting')
        contract=task['contract'];reference=contract['profileReference']
        bindings=dict(contractSha256=task['contractSha256'],profileSha256=reference['artifactSha256'])
        g=_Graph(source,bindings)
        required=('profileSha256','sceneGenerationSha256','planSha256','settingsSha256','commandId')
        g.node('checkpoint','观察点已实际到访','checkpoint_visited',bindings=required)
        g.node('rgbd','同一次观察的RGBD工件已保存','rgbd_recorded',bindings=required)
        g.node('return','已返回原基地','original_home_reached',bindings=required)
        g.node('release','已接地、停止并释放控制','native_ground_and_api_release',bindings=required)
        for a,b in [('checkpoint','rgbd'),('rgbd','return'),('return','release')]:g.edge(a,b,'order')
        if contract['landingPolicy']=='no_landing':
            g.node('no_landing_policy','原契约禁止降落（当前模板不支持）','no_landing_over_run',bindings=('contractSha256',),hard=True)
        if task['blockingReasons']:
            g.issues.extend(dict(code='task_blocked',detail=str(v)[:500]) for v in task['blockingReasons'])
        if source['runId'] is None:return g,contract,dict(sourceRecordSha256=_hash(task),eventPrefix=0,eventPrefixKind='native_event_count'),lambda: self.runtime.observation_tasks.get(source['id'])==task
        report=self.runtime.observation_tasks.report(source['id'])
        trial=report['execution']['trial'];capture=report.get('observationCapture')
        folder=self.root/'vertical_trials'/source['runId']
        native_raw=files.read(folder/'state.json',_LIMIT)
        events_raw=files.read(folder/'events.jsonl',8*_LIMIT)
        if not _same(_json(native_raw),trial) or not _same([_json(line) for line in events_raw.splitlines() if line],report['execution']['events']):
            raise Conflict('Native report changed before source fingerprinting')
        events=_event_prefix(report['execution']['events'],as_of,source,'runId')
        binding=trial['grant']['binding']
        bindings.update(sceneGenerationSha256=_hash(binding['sceneGeneration']),planSha256=binding['planSha256'],
                        settingsSha256=trial['grant']['settingsSha256'],commandId=binding['commandId'])
        checkpoint=next((e for e in events if e.get('kind')=='capture_window_opened' and _same(e.get('window',{}).get('binding'),binding) and e['window'].get('state')=='open'),None)
        if checkpoint and trial.get('horizontalStatus',{}).get('checkpoint',{}).get('state')=='visited':
            g.fact('checkpoint','native-checkpoint',checkpoint['recordedAt'],'verified_execution',[dict(kind='native_event',runId=source['runId'],event='capture_window_opened')])
        if capture is not None:
            capfolder=self.root/'motion_captures'/source['runId']
            journal_raw=files.read(capfolder/'events.jsonl',4*_LIMIT)
            journal=[_json(line) for line in journal_raw.splitlines() if line]
            if not journal or not _same(journal[-1].get('record'),capture):raise Conflict('Capture journal changed before source fingerprinting')
            if (capfolder/'state.json').exists():
                if not _same(_json(files.read(capfolder/'state.json',_LIMIT)),capture):raise Conflict('Capture projection differs from its authoritative journal')
            packet=capture.get('packet')
            if not _same(capture.get('binding'),binding) or (packet is not None and not _same(packet.get('binding'),binding)):
                raise ValueError('Capture binding differs from the verified native grant')
            eligible=(capture.get('state')=='captured_unverified' and capture.get('finalized') is True and
                      capture.get('usageRecovery',{}).get('state')=='reconciled' and
                      capture.get('usageRecovery',{}).get('workerExitConfirmed') is True and packet is not None)
            if eligible:
                try:
                    refs=[]
                    for name in ('rgb.png','depth_planar.npy','metadata.json'):
                        path=capfolder/'observations'/packet['observationId']/name
                        raw=files.read(path)
                        _,verified=self.runtime.motion_observation_artifact(source['runId'],packet['observationId'],name)
                        if raw!=verified:raise ValueError('Verified artifact bytes differ')
                        refs.append(dict(kind='motion_artifact',observationId=packet['observationId'],name=name,sha256=hashlib.sha256(raw).hexdigest()))
                    if packet.get('windowId')!=(checkpoint or {}).get('window',{}).get('windowId'):raise ValueError('Capture window does not match the visited checkpoint')
                    if _time(capture['updatedAt'])<=_time(as_of):g.fact('rgbd','native-rgbd',capture['updatedAt'],'verified_artifact',refs)
                except (OSError,ValueError) as error:
                    g.issues.append(dict(code='capture_artifact_unavailable',detail=type(error).__name__))
        home=next((e for e in events if e.get('kind')=='horizontal_handoff' and e.get('originalHomeRetained') is True and
                   _same(e.get('stage',{}).get('binding'),binding) and e['stage'].get('phase')=='home_confirmed' and
                   e['stage'].get('completed') is True and e['stage'].get('stopConfirmed') is True),None)
        if home:g.fact('return','native-home-return',home['recordedAt'],'verified_execution',[dict(kind='native_event',runId=source['runId'],event='horizontal_handoff')])
        finished=next((e for e in events if e.get('kind')=='trial_finished' and e.get('state')=='passed'),None)
        telemetry=trial.get('lastTelemetry',{})
        if (finished and trial.get('state')=='passed' and trial.get('apiReleaseConfirmed') is True and
            trial.get('groundStopConfirmed') is True and telemetry.get('landed') is True and telemetry.get('apiControl') is False):
            g.fact('release','native-ground-release',finished['recordedAt'],'verified_execution',[dict(kind='native_event',runId=source['runId'],event='trial_finished')])
        return g,contract,dict(sourceRecordSha256=_hash(task),eventPrefix=len(events),eventPrefixKind='native_event_count',eventPrefixSha256=_hash(events)),lambda: self.runtime.observation_tasks.get(source['id'])==task

    def _mission(self,source,files,as_of):
        record=self.runtime.store.get(source['id'])
        if record['runId']!=source['runId']:raise ValueError('Verification source run differs from its mission')
        if record['state'] in ('running','paused'):raise Conflict('Audit a stable mission record, not an active capture')
        events=self.runtime.store.events(source['id'])
        prefix=_event_prefix(events,as_of,source,'missionId')
        contract=record['contract'];bindings={key:contract[key] for key in VERSION_KEYS if key in contract}
        bindings['contractSha256']=_hash(contract)
        bindings.update(commandVersion=record.get('commandVersion'),taskIndex=record.get('taskIndex'))
        g=_Graph(source,bindings)
        historic=tuple(k for k in ('sceneVersion','sensorVersion','homeVersion') if k in bindings)
        g.node('capture','已保存本次运行的真实观测','observation_recorded',bindings=historic,required=False)
        g.node('current_observation','当前观测是否仍在既有5秒有效窗内','current_observation_available',scope='current_state',
               bindings=tuple(VERSION_KEYS)+('commandVersion','taskIndex','clockSessionId'),required=False)
        g.edge('capture','current_observation')
        targets=contract.get('targets')
        if not isinstance(targets,list) or not targets:raise ValueError('Mission contract has no explicit target requirements')
        previous=None;target_ids=[]
        semantic_bindings=VERSION_KEYS+('contractSha256',)
        for index,target in enumerate(targets):
            if not isinstance(target,dict) or not isinstance(target.get('description'),str):raise ValueError('Invalid recorded target requirement')
            key='target-'+_hash(dict(queryId=target.get('queryId'),index=index))[:16]
            ids=[]
            for suffix,label,predicate in [('identity','目标身份','target_identity_verified'),('visible','所需区域可见','required_region_verified'),('fresh','取证时效已核验','evidence_fresh_at_verification')]:
                node=key+'-'+suffix;ids.append(node)
                g.node(node,label+'：'+target['description'][:160],predicate,calibrated=True,bindings=semantic_bindings,required=False)
                g.edge('capture',node)
            for rel_index,relation in enumerate(target.get('relations',[])):
                if not isinstance(relation,dict):raise ValueError('Invalid recorded spatial relation')
                node=key+'-relation-'+str(rel_index);ids.append(node)
                g.node(node,'关系已核验：'+str(relation.get('relation','未知'))[:100],'spatial_relation_verified',calibrated=True,bindings=semantic_bindings,required=False)
                g.edge(ids[0],node)
                if relation.get('referenceFrame')=='unspecified' or not relation.get('anchor'):
                    g.issues.append(dict(code='relation_reference_unresolved',detail=node))
            complete=key+'-inspection'
            g.node(complete,'本目标巡检完成证明：'+target['description'][:160],'inspection_completion_verified',calibrated=True,bindings=semantic_bindings)
            for node in ids:g.edge(node,complete)
            if previous:g.edge(previous,complete,'order')
            previous=complete;target_ids.append(ids[0])
        for index,constraint in enumerate(contract.get('constraints',[])):
            if not isinstance(constraint,dict):raise ValueError('Invalid recorded task constraint')
            g.node('constraint-'+str(index),'约束：'+str(constraint.get('kind','unknown'))[:100],
                   'constraint_verified',calibrated=True,bindings=semantic_bindings,hard=True)
        g.issues.extend(dict(code='contract_issue',detail=str(issue)[:500]) for issue in contract.get('issues',[]))
        valid=[];by_id={}
        for event in prefix:
            if event['eventType']!='observation_captured':continue
            packet=event['payload'];oid=packet.get('observationId')
            if packet.get('missionId')!=source['id'] or packet.get('runId')!=source['runId']:
                raise ValueError('Recorded observation belongs to another mission or run')
            if contract.get('runConfigDigest') and any(not _same(packet.get(k),contract.get(k)) for k in VERSION_KEYS):
                raise ValueError('Recorded observation versions differ from the contract')
            try:
                path=files.safe(Path(packet['imageRef']));path.relative_to(self.root/'missions'/source['id']/'observations')
                files.read(path)
                verified,image=observation(self.runtime.store,source['id'],oid)
                if verified!=packet:raise ValueError('Event-prefix observation differs from its authoritative record')
                if packet.get('depthRef'):
                    depth=files.safe(Path(packet['depthRef']));depth.relative_to(self.root/'missions'/source['id']/'observations')
                    files.read(depth);depth_file(self.runtime.store,packet)
                refs=[dict(kind='mission_observation',observationId=oid,imageSha256=packet['sha256'])]
                packet_bindings={k:packet[k] for k in tuple(VERSION_KEYS)+('commandVersion','taskIndex','clockSessionId') if k in packet}
                g.fact('capture','capture-'+oid,event['recordedAt'],'verified_artifact',refs,bindings=packet_bindings)
                valid.append((event,packet,refs,packet_bindings));by_id[oid]=packet
            except (OSError,ValueError,KeyError) as error:
                g.issues.append(dict(code='observation_artifact_unavailable',detail=str(oid)+':'+type(error).__name__))
        if valid:
            event,packet,refs,packet_bindings=valid[-1]
            bindings['clockSessionId']=packet.get('clockSessionId')
            until=(_time(event['recordedAt'])+timedelta(seconds=5)).isoformat()
            g.fact('current_observation','current-'+packet['observationId'],event['recordedAt'],'verified_artifact',refs,
                   valid_until=until,bindings=packet_bindings)
        for event in prefix:
            if event['eventType']!='perception_diagnostic':continue
            result=event['payload'];packet=by_id.get(result.get('observationId'))
            if not packet:continue
            try:
                artifact=files.safe(Path(result['artifactRef']));artifact.relative_to(self.root/'missions'/source['id']/'observations')
                files.read(artifact);perception_result(self.runtime.store,result,packet)
                index=packet.get('taskIndex')
                if type(index) is not int or not 0<=index<len(target_ids):
                    g.issues.append(dict(code='diagnostic_target_index_unresolved',detail=str(event['seq'])))
                    continue
                diagnostic_bindings={k:packet[k] for k in tuple(VERSION_KEYS)+('commandVersion','taskIndex','clockSessionId') if k in packet}
                diagnostic_bindings['contractSha256']=_hash(contract)
                g.fact(target_ids[index],'diagnostic-'+str(event['seq']),event['recordedAt'],'diagnostic',
                       [dict(kind='perception_diagnostic',seq=event['seq'],observationId=packet['observationId'])],verdict='unknown',bindings=diagnostic_bindings)
            except (OSError,ValueError,KeyError) as error:
                g.issues.append(dict(code='diagnostic_artifact_unavailable',detail=type(error).__name__))
        def unchanged():return self.runtime.store.get(source['id'])==record and self.runtime.store.events(source['id'])==events
        return g,contract,dict(sourceRecordSha256=_hash(record),eventPrefix=max([e['seq'] for e in prefix] or [0]),eventPrefixKind='mission_event_sequence',eventPrefixSha256=_hash(prefix)),unchanged

    def create(self,payload):
        if (not isinstance(payload,dict) or not {'requestId','source'}<=set(payload) or
            set(payload)-{'requestId','source','previousVerificationId'}):raise ValueError('Only a source, durable requestId and optional previous snapshot are accepted')
        token=payload['requestId']
        if not isinstance(token,str) or not _TOKEN.fullmatch(token):raise ValueError('Invalid verification request ID')
        source=source_ref(payload['source']);request_sha=_hash(payload);token_sha=hashlib.sha256(token.encode()).hexdigest()
        identifier='verification-'+token_sha[:32];path=self._path(identifier)
        with self.runtime.operations:
            if path.exists():
                saved=self._load(identifier)
                if saved.get('requestSha256')!=request_sha or saved.get('requestIdSha256')!=token_sha:raise Conflict('Verification request identity was reused for a different request')
                return copy.deepcopy(saved['report'])
            self.runtime.ensure_writable()
            if (self.runtime.store.active() or self.runtime.store.active_diagnostic() or self.runtime.store.active_camera_job()):
                raise Conflict('Active work blocks a new evidence snapshot')
            if len(list(self.directory.glob('verification-*.json')))>=256 or len(self.list(source))>=32:
                raise Conflict('Verification snapshot archive limit reached')
            stamp=self.clock();_time(stamp);files=_Files(self.root)
            adapter=self._mission if source['kind']=='mission' else self._native
            graph_builder,contract,fingerprint,source_unchanged=adapter(source,files,stamp)
            contract_sha=_hash(contract);graph=graph_builder.finish(contract_sha)
            context=dict(source=source,bindings=copy.deepcopy(graph_builder.bindings))
            evaluation=evaluate_graph(graph,graph_builder.evidence,context,stamp)
            comparison=None
            if 'previousVerificationId' in payload:
                previous=self.read(payload['previousVerificationId'])
                if (previous['source']!=source or previous['contractSha256']!=contract_sha or previous['graph']!=graph or
                    _time(previous['asOf'])>_time(stamp)):
                    raise Conflict('Previous snapshot is not comparable with this exact source contract and graph')
                old={n['nodeId']:n for n in previous['evaluation']['nodes']}
                changed=[n['nodeId'] for n in evaluation['nodes'] if old.get(n['nodeId'])!=n]
                comparison=dict(previousVerificationId=previous['verificationId'],changedNodeIds=changed,impact=repair_impact(graph,changed))
            if not source_unchanged() or not files.unchanged():raise Conflict('Source changed during evidence verification; no snapshot was saved')
            fingerprint.update(files=files.fingerprints,contractSha256=contract_sha)
            report=dict(schemaVersion='1.0',ruleVersion=RULE_VERSION,verificationId=identifier,createdAt=stamp,asOf=stamp,source=source,
                subject='operational_flow' if source['kind']=='observation_task' else 'semantic_requirements',
                contractSha256=contract_sha,sourceFingerprint=_hash(fingerprint),sourceSummary=fingerprint,
                graph=graph,context=context,evidence=graph_builder.evidence,evaluation=evaluation,
                semanticSummary=dict(state='unknown',reason='semantic_target_not_defined_in_fixed_template' if source['kind']=='observation_task' else 'visual_verifier_not_calibrated'),
                sourceIssues=graph_builder.issues,comparison=comparison,snapshotOnly=True,executionEligible=False,
                acceptedAsCompletionEvidence=False,newSensorRequests=0,newInferenceRequests=0,artifactBytesRead=files.bytes_read)
            wrapped=dict(schemaVersion='1.0',requestSha256=request_sha,requestIdSha256=token_sha,reportSha256=_hash(report),report=report)
            raw=_raw(wrapped)
            if len(raw)>_LIMIT:raise ValueError('Verification snapshot exceeds its storage bound')
            _Files(self.root).safe(self.directory);self.directory.mkdir(exist_ok=True)
            temporary=_Files(self.root).safe(self.directory/(identifier+'.'+uuid.uuid4().hex+'.tmp'))
            try:
                with temporary.open('xb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
                if path.exists():raise Conflict('Verification snapshot already exists')
                temporary.replace(path)
            finally:
                if temporary.exists():temporary.unlink()
            return copy.deepcopy(report)
