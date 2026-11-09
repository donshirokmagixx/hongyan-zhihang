"""Immutable survey dossiers and review notes; no region promotion or motion authority."""
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import threading
import time
import uuid

from .artifacts import observation,depth_file,sha256
from .configuration import capture_context,digest
from .geometry import rotate,number
from .regions import point,region_digest
from .store import Conflict,now
from . import __version__

MAX_ARTIFACT_BYTES=2*1024*1024
MAX_SURVEYS_PER_MISSION=12


def survey_id(value):
    if not isinstance(value,str) or not re.fullmatch(r'survey-[a-f0-9]{32}',value):
        raise ValueError('Invalid survey ID')
    return value


def sources(store,mid,ids):
    packets=[]
    refs=[]
    for oid in ids:
        packet,image=observation(store,mid,oid)
        file=depth_file(store,packet)
        meta=(image.parent/'metadata.json').resolve()
        meta.relative_to(image.parent.resolve())
        if image.stat().st_size>8*1024*1024 or file.stat().st_size>8*1024*1024 or meta.stat().st_size>96000:
            raise ValueError('Source artifact exceeds survey bounds')
        saved=json.loads(meta.read_text(encoding='utf-8'))
        if not isinstance(saved,dict) or any(packet.get(k)!=v for k,v in saved.items()):
            raise ValueError('Recorded metadata/event mismatch')
        if packet.get('sourceMode')!='airsim_live': raise ValueError('Survey requires recorded AirSim RGBD sources')
        if packet['intrinsics']['width']*packet['intrinsics']['height']>1_000_000:
            raise ValueError('Source resolution exceeds survey bounds')
        refs.append(dict(observationId=oid,imageSha256=packet['sha256'],depthSha256=packet['depthSha256'],
            metadataSha256=sha256(meta),imageRef=str(image),depthRef=str(file),metadataRef=str(meta)))
        packets.append(packet)
    return packets,refs


def candidate_boxes(region,packets):
    env=region['envelope']
    xy=env['bodyRadiusMeters']+env['localizationXYMeters']+env['safetyMeters']
    z=env['bodyRadiusMeters']+env['localizationZMeters']+env['safetyMeters']
    margin=[xy,xy,z]
    nodes=region.get('observationCandidates',[])[:8]
    positions=[point(n['position']) for n in nodes]
    boxes=[]
    def add(identifier,a,b):
        boxes.append(dict(id=identifier,min=[min(x,y)-m for x,y,m in zip(a,b,margin)],
            max=[max(x,y)+m for x,y,m in zip(a,b,margin)]))
    for node,pos in zip(nodes,positions): add(node['id'],pos,pos)
    if positions:
        body=packets[-1].get('bodyEstimateAfter',{})
        if body.get('available') and body.get('frame')=='airsim_ned':
            add('takeoff-transition',point(body['pose']),positions[0])
        for i in range(1,len(positions)): add('connection-'+str(i),positions[i-1],positions[i])
    return boxes


def summary(region,packets,frames,boxes):
    cameras=[f['geometry']['camera'] for f in frames]
    unique=[]
    baseline=0.
    for camera in cameras:
        p=point(camera['pose'])
        forward=rotate([1,0,0],camera['orientation'])
        distances=[math.sqrt(sum((a-b)**2 for a,b in zip(p,point(other['pose'])))) for other in cameras]
        baseline=max([baseline]+distances)
        def close(other):
            other_p=point(other['pose'])
            other_f=rotate([1,0,0],other['orientation'])
            return math.dist(p,other_p)<.05 and sum(a*b for a,b in zip(forward,other_f))>math.cos(math.radians(2))
        if not any(close(other) for other in unique): unique.append(camera)
    outcomes=[]
    recommendations=[]
    origin=point(cameras[-1]['pose'])
    for box in boxes:
        candidates=[next(v for v in f['geometry']['candidateVolumes'] if v['id']==box['id']) for f in frames]
        # A single recorded view can support a diagnostic box, never certify it.
        state='blocked' if any(v['status']=='blocked' for v in candidates) else ('supported' if any(v['status']=='supported' for v in candidates) else 'unknown')
        outcomes.append(dict(id=box['id'],status=state,reasons=sorted(set(r for v in candidates for r in v['reasons']))))
        if state!='supported':
            center=[(a+b)/2 for a,b in zip(box['min'],box['max'])]
            x,y,z=[b-a for a,b in zip(origin,center)]
            recommendations.append(dict(candidateId=box['id'],yawDegrees=round(math.degrees(math.atan2(y,x)),2),
                pitchDegrees=round(math.degrees(math.atan2(-z,math.hypot(x,y))),2),
                reason='仅为指向候选中心的世界角度建议，未转换成云台命令；完整体积仍需多视角核查'))
    gates=[dict(id='source_integrity',label='源工件完整性',state='satisfied',reason='RGB、深度、元数据与任务事件已核对'),
        dict(id='view_diversity',label='视角覆盖',state='pending',reason='记录了 %d 个不同视角；视角数量本身不证明覆盖完整走廊'%len(unique))]
    for key,label,reason in [
        ('scene_identity','场景与构建身份','配置声明尚无部署构建与几何资产的可复核对应'),
        ('camera_calibration','相机标定与时间关系','当前为针孔假设，相机/机体读取未完成实测对齐'),
        ('collision_envelope','机体碰撞包络','机体、旋翼及附加载荷的部署尺寸尚无已审核依据'),
        ('localization_bounds','定位误差界限','静止估计不能测得绝对定位误差；裕量仍为假设'),
        ('home_registration','基地坐标注册','接地机体估计仅为候选，未注册基地与地面参考'),
        ('takeoff_corridor','起降过渡走廊','候选区域与地面之间缺少完整通行依据'),
        ('free_space_review','自由体积与连接路径','表面点和单帧可见性不能直接升级为已审核自由空间')]:
        gates.append(dict(id=key,label=label,state='pending',reason=reason))
    return dict(observationCount=len(packets),uniqueViewCount=len(unique),cameraBaselineMeters=baseline,
        candidateCount=len(boxes),supportedCount=sum(v['status']=='supported' for v in outcomes),
        unknownCount=sum(v['status']=='unknown' for v in outcomes),blockedCount=sum(v['status']=='blocked' for v in outcomes),
        candidates=outcomes,gates=gates,recommendations=recommendations)


class GeometrySurveys:
    def __init__(self,runtime):
        self.runtime=runtime
        self.store=runtime.store
        self.slot=threading.BoundedSemaphore(1)
        self.finished=threading.Event()
        self.finished.set()
        self.runner=self.run_worker
        with self.store.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS geometry_surveys(id TEXT PRIMARY KEY,mission_id TEXT NOT NULL,request_id TEXT NOT NULL,state TEXT NOT NULL,data TEXT NOT NULL,UNIQUE(mission_id,request_id))')
            interrupted=db.execute("SELECT id,mission_id,data FROM geometry_surveys WHERE state='building'").fetchall()
            for sid,mid,raw in interrupted:
                record=json.loads(raw)
                record.update(state='interrupted',error='服务中断，未重放几何读取或采用未登记工件',updatedAt=now())
                db.execute('UPDATE geometry_surveys SET state=?,data=? WHERE id=?',('interrupted',json.dumps(record,ensure_ascii=False),sid))
                self.store._event(db,mid,'geometry_survey_interrupted',record)
        for _,mid,_ in interrupted: self.store.export(mid)

    def pending(self):
        with self.store.connect() as db:
            return [dict(id=sid,missionId=mid) for sid,mid in db.execute("SELECT id,mission_id FROM geometry_surveys WHERE state='building'")]

    def list(self,mid):
        self.store.get(mid)
        with self.store.connect() as db:
            return [json.loads(r[0]) for r in db.execute('SELECT data FROM geometry_surveys WHERE mission_id=? ORDER BY rowid DESC',(mid,))]

    def get(self,mid,sid):
        self.store.get(mid)
        with self.store.connect() as db:
            row=db.execute('SELECT data FROM geometry_surveys WHERE id=? AND mission_id=?',(survey_id(sid),mid)).fetchone()
        if row is None: raise ValueError('Survey not found in this mission')
        return json.loads(row[0])

    def change(self,record,event):
        record=dict(record,updatedAt=now())
        with self.store.lock,self.store.connect() as db:
            db.execute('UPDATE geometry_surveys SET state=?,data=? WHERE id=?',(record['state'],json.dumps(record,ensure_ascii=False),record['id']))
            self.store._event(db,record['missionId'],event,record)
        self.store.export(record['missionId'])
        return record

    def run_worker(self,data):
        executable=self.runtime.workspace/'.venv-perception/Scripts/python.exe'
        if not executable.is_file(): raise Conflict('缺少独立 Python 几何环境')
        result=subprocess.run([str(executable),'-m','autms_runtime.survey_worker'],
            input=json.dumps(data,ensure_ascii=False).encode('utf-8'),stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            cwd=str(self.runtime.workspace),timeout=15,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        if result.returncode: raise ValueError('几何读取失败：'+result.stderr.decode('utf-8',errors='replace')[-500:])
        if len(result.stdout)>MAX_ARTIFACT_BYTES: raise ValueError('Survey worker output exceeds budget')
        return json.loads(result.stdout)

    def create(self,mid,payload):
        if not isinstance(payload,dict) or set(payload)-{'clientRequestId','observationIds'}:
            raise ValueError('证据整理不接受路径、区域覆盖、动作或通过许可')
        request_id=payload.get('clientRequestId',uuid.uuid4().hex)
        if not isinstance(request_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}',request_id): raise ValueError('Invalid clientRequestId')
        with self.runtime.operations:
            self.runtime.ensure_writable()
            mission=self.store.get(mid)
            if mission['state'] in ('draft','running','paused') or self.store.active()==mid:
                raise Conflict('请先结束只读采集并确认采集进程退出')
            capture_context(mission)
            profile=mission['contract']['runConfiguration']
            region=profile.get('regionSnapshot')
            if not region or region_digest(region)!=profile.get('regionDigest'):
                raise Conflict('任务未绑定可追溯区域快照')
            available=[e['payload']['observationId'] for e in self.store.events(mid) if e['eventType']=='observation_captured']
            ids=payload.get('observationIds',available[-3:])
            if not isinstance(ids,list) or not 1<=len(ids)<=6 or any(not isinstance(v,str) for v in ids) or len(ids)!=len(set(ids)):
                raise ValueError('请选择 1–6 个不同的已保存 RGBD 观测')
            packets,refs=sources(self.store,mid,ids)
            input_digest=digest(dict(refs=refs,regionDigest=profile['regionDigest'],pipelineVersion='1.0'))
            for old in self.list(mid):
                if old['clientRequestId']==request_id:
                    if old['inputDigest']!=input_digest: raise Conflict('同一请求身份的源数据发生变化')
                    return old
            if len(self.list(mid))>=MAX_SURVEYS_PER_MISSION: raise Conflict('每任务证据整理上限已达到 12 次')
            if not self.slot.acquire(blocking=False): raise Conflict('已有几何证据正在整理，请稍后重试')
            self.finished.clear()
            record=dict(id='survey-'+uuid.uuid4().hex,missionId=mid,runId=mission['runId'],state='building',
                clientRequestId=request_id,inputDigest=input_digest,runConfigDigest=mission['contract']['runConfigDigest'],
                runtimeVersion=__version__,
                regionDigest=profile['regionDigest'],observationIds=ids,createdAt=now(),updatedAt=now(),reviews=[],
                budget=dict(maxSourceObservations=6,maxArtifactBytes=MAX_ARTIFACT_BYTES,maxComputeSeconds=15),
                usage=dict(buildRequests=1,sourceObservationsRequested=len(ids),artifactBytes=0),
                executionEligible=False,controlApplied=False,acceptedAsCompletionEvidence=False)
            try:
                with self.store.lock,self.store.connect() as db:
                    db.execute('INSERT INTO geometry_surveys VALUES(?,?,?,?,?)',(record['id'],mid,request_id,'building',json.dumps(record,ensure_ascii=False)))
                    self.store._event(db,mid,'geometry_survey_requested',record)
                self.store.export(mid)
            except Exception as exc:
                # A failed recoverable export must not leave a fictitious live
                # worker in SQLite after the reservation transaction committed.
                try:
                    with self.store.connect() as db:
                        exists=db.execute('SELECT 1 FROM geometry_surveys WHERE id=?',(record['id'],)).fetchone()
                    if exists:
                        record.update(state='failed',error='证据请求日志导出失败，保留已登记请求成本：'+type(exc).__name__)
                        try: self.change(record,'geometry_survey_failed')
                        except OSError: pass  # SQLite terminal state precedes JSONL export.
                finally:
                    self.finished.set()
                    self.slot.release()
                raise
        started=time.monotonic()
        try:
            boxes=candidate_boxes(region,packets)
            result=self.runner(dict(sources=packets,candidateVolumes=boxes))
            frames=result['frames']
            if len(frames)!=len(ids) or any(f['observationId']!=oid for f,oid in zip(frames,ids)):
                raise ValueError('Geometry output observation identity mismatch')
            for frame in frames:
                g=frame['geometry']
                if g.get('executionEligible') is not False or g.get('controlApplied') is not False or g.get('reviewState')!='pending':
                    raise ValueError('Geometry output exceeded diagnostic scope')
            # Revalidate source hashes after the worker read, before registering a dossier.
            _,after_refs=sources(self.store,mid,ids)
            if refs!=after_refs: raise ValueError('Source artifacts changed during geometry reading')
            dossier=dict(schemaVersion='1.0',pipelineVersion='1.0',surveyId=record['id'],missionId=mid,runId=mission['runId'],
                runtimeVersion=__version__,
                runConfigDigest=record['runConfigDigest'],regionDigest=record['regionDigest'],inputDigest=input_digest,
                sourceArtifacts=refs,regionSnapshot=copy.deepcopy(region),observations=packets,frames=frames,
                candidateVolumes=boxes,summary=summary(region,packets,frames,boxes),
                executionEligible=False,controlApplied=False,reviewState='pending',
                limitations=['observed_surface_points_are_not_free_space','same_view_repeats_do_not_add_viewpoint_coverage',
                    'no_scene_build_or_collision_envelope_certification','review_notes_do_not_promote_regions_or_home',
                    'world_view_angles_are_suggestions_not_camera_commands'])
            raw=json.dumps(dossier,ensure_ascii=False,allow_nan=False,indent=2).encode('utf-8')
            if len(raw)>MAX_ARTIFACT_BYTES: raise ValueError('Survey artifact byte budget exhausted')
            with self.runtime.operations:
                self.runtime.ensure_writable()
                folder=self.store.root/'missions'/mid/'surveys'/record['id']
                folder.mkdir(parents=True,exist_ok=False)
                temporary=folder/'dossier.tmp'
                temporary.write_bytes(raw)
                temporary.replace(folder/'dossier.json')
                record.update(state='ready',summary=dossier['summary'],artifactSha256=hashlib.sha256(raw).hexdigest())
                record['usage'].update(artifactBytes=len(raw),computeMilliseconds=round((time.monotonic()-started)*1000,2))
                return self.change(record,'geometry_survey_ready')
        except Exception as exc:
            record.update(state='interrupted' if self.runtime.closed.is_set() else 'failed',error=str(exc)[:700])
            self.change(record,'geometry_survey_failed')
            raise
        finally:
            self.finished.set()
            self.slot.release()

    def detail(self,mid,sid):
        record=self.get(mid,sid)
        mission=self.store.get(mid)
        capture_context(mission)
        if mission['contract']['runConfigDigest']!=record['runConfigDigest']:
            raise ValueError('Survey source configuration has changed')
        if record['state']!='ready': raise Conflict('几何证据尚未完整保存')
        path=(self.store.root/'missions'/mid/'surveys'/survey_id(sid)/'dossier.json').resolve()
        path.relative_to((self.store.root/'missions'/mid/'surveys').resolve())
        if path.stat().st_size>MAX_ARTIFACT_BYTES or sha256(path)!=record['artifactSha256']:
            raise ValueError('Survey artifact integrity check failed')
        dossier=json.loads(path.read_text(encoding='utf-8'))
        if (dossier['surveyId']!=sid or dossier['missionId']!=mid or dossier['runId']!=record['runId'] or
            dossier['regionDigest']!=record['regionDigest'] or dossier['runConfigDigest']!=record['runConfigDigest']):
            raise ValueError('Survey artifact provenance mismatch')
        _,refs=sources(self.store,mid,record['observationIds'])
        if refs!=dossier['sourceArtifacts']: raise ValueError('Survey sources changed since creation')
        return dict(survey=record,dossier=dossier)

    def review(self,mid,sid,payload):
        if not isinstance(payload,dict) or set(payload)!={'reviewer','verdict','comment','evidenceSha256'}:
            raise ValueError('复核只接受复核人、补证/退回意见、说明和工件摘要')
        if payload['verdict'] not in ('needs_more_evidence','reject'):
            raise ValueError('当前复核仅记录补证或退回，不授予飞行许可')
        for key,limit in (('reviewer',80),('comment',2000)):
            if not isinstance(payload[key],str) or not 1<=len(payload[key].strip())<=limit: raise ValueError('无效复核字段：'+key)
        with self.runtime.operations:
            self.runtime.ensure_writable()
            record=self.detail(mid,sid)['survey']
            if payload['evidenceSha256']!=record['artifactSha256']: raise Conflict('复核依据摘要已变化')
            opinion=dict(payload,reviewer=payload['reviewer'].strip(),comment=payload['comment'].strip())
            if any(all(r.get(k)==v for k,v in opinion.items()) for r in record['reviews']): return record
            if len(record['reviews'])>=20: raise Conflict('复核记录数量已达到上限')
            record['reviews'].append(dict(opinion,recordedAt=now(),scope='dossier_only_no_flight_authority',
                regionDigest=record['regionDigest'],invalidation='source_artifact_or_configuration_digest_changes'))
            return self.change(record,'geometry_survey_reviewed')
