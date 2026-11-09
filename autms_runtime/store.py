"""SQLite is authoritative; JSONL is a recoverable event export."""
import json
import sqlite3
import threading
import uuid
import re
import time
from .data_lock import DataLock,DataBusy
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from . import __version__


def now():
    return datetime.now(timezone.utc).isoformat()


class Conflict(ValueError):
    pass


class MissionNotFound(KeyError):
    pass


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with self.connect() as db:
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS missions(id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT,
                  mission_id TEXT NOT NULL, time TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS control_lease(slot INTEGER PRIMARY KEY CHECK(slot=1), mission_id TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS execution_diagnostics(id TEXT PRIMARY KEY, data TEXT NOT NULL, active INTEGER NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS single_execution_diagnostic ON execution_diagnostics(active) WHERE active=1;
                CREATE TABLE IF NOT EXISTS camera_jobs(id TEXT PRIMARY KEY, data TEXT NOT NULL, active INTEGER NOT NULL);
                CREATE UNIQUE INDEX IF NOT EXISTS single_camera_job ON camera_jobs(active) WHERE active=1;
            ''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(str(self.root / 'runtime.sqlite3'), timeout=10)
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def identifier(mid):
        if not isinstance(mid, str) or not re.fullmatch(r'mission-[a-f0-9]{32}', mid):
            raise ValueError('Invalid mission ID')
        return mid

    def _event(self, db, mid, kind, payload):
        db.execute('INSERT INTO events(mission_id,time,kind,payload) VALUES(?,?,?,?)',
                   (mid, now(), kind, json.dumps(payload, ensure_ascii=False)))

    def export(self, mid):
        with self.lock:
            folder = self.root / 'missions' / self.identifier(mid)
            folder.mkdir(parents=True, exist_ok=True)
            lock=DataLock(folder/'events-export.lock')
            deadline=time.monotonic()+3
            while True:
                try:
                    lock.acquire()
                    break
                except DataBusy:
                    if time.monotonic()>=deadline: raise
                    time.sleep(.01)
            target = folder / 'events.jsonl'
            temp = folder / ('events.' + uuid.uuid4().hex + '.tmp')
            try:
                temp.write_text(''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in self.events(mid)), encoding='utf-8')
                temp.replace(target)
            finally:
                try: temp.unlink(missing_ok=True)
                finally: lock.close()

    def create(self, contract, mode, usage=None):
        mid = self.identifier(contract['missionId'])
        record = dict(id=mid, state='draft', mode=mode, contract=contract,
                      runId=None, runtimeVersion=__version__, commandVersion=0,
                      createdAt=now(), updatedAt=now(), observationCount=0,
                      taskIndex=0, capabilities={'flight': False, 'visualCompletion': False},
                      result={k: 'unknown' for k in ('navigation_success', 'visual_goal_verified',
                              'inspection_complete', 'landing_success', 'mission_success')})
        if usage is not None:
            record.update(usageSchemaVersion='1.0',usage=usage)
        with self.lock, self.connect() as db:
            db.execute('INSERT INTO missions VALUES(?,?)', (mid, json.dumps(record, ensure_ascii=False)))
            self._event(db, mid, 'mission_created', {'mode': mode, 'contract': contract})
        self.export(mid)
        return record

    def get(self, mid):
        self.identifier(mid)
        with self.connect() as db:
            row = db.execute('SELECT data FROM missions WHERE id=?', (mid,)).fetchone()
        if row is None:
            raise MissionNotFound(mid)
        return json.loads(row[0])

    def list(self):
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute('SELECT data FROM missions ORDER BY rowid DESC LIMIT 100')]

    def change(self, mid, kind, payload=None, **changes):
        self.identifier(mid)
        with self.lock, self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT data FROM missions WHERE id=?', (mid,)).fetchone()
            if row is None:
                raise MissionNotFound(mid)
            data = json.loads(row[0])
            data.update(changes, updatedAt=now())
            db.execute('UPDATE missions SET data=? WHERE id=?', (json.dumps(data, ensure_ascii=False), mid))
            self._event(db, mid, kind, payload or {})
        self.export(mid)
        return data

    def start(self, mid):
        self.identifier(mid)
        with self.lock, self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT data FROM missions WHERE id=?', (mid,)).fetchone()
            if row is None:
                raise MissionNotFound(mid)
            data = json.loads(row[0])
            if data['state'] in ('running', 'paused'):
                return data, False
            if data['state'] != 'draft':
                raise Conflict('此任务已经执行或中断，请建立新任务；不会重发旧动作。')
            if data['contract']['issues']:
                raise Conflict('任务需要澄清：' + ', '.join(data['contract']['issues']))
            if data['mode'] != 'shadow':
                raise Conflict('flight 模式尚未完成正常动力学和完成验证验收，当前仅开放只读影子采集。')
            if db.execute('SELECT mission_id FROM control_lease WHERE slot=1').fetchone():
                raise Conflict('已有任务占用运行槽。')
            if db.execute('SELECT id FROM execution_diagnostics WHERE active=1').fetchone():
                raise Conflict('原地起降诊断占用执行槽。')
            camera=db.execute('SELECT data FROM camera_jobs WHERE active=1').fetchone()
            if camera and (json.loads(camera[0])['missionId']!=mid or data.get('cameraJobId')!=json.loads(camera[0])['id']):
                raise Conflict('地面相机作业占用执行槽。')
            data.update(state='running', runId='run-' + uuid.uuid4().hex, updatedAt=now())
            data['captureLifecycle']=dict(protocolVersion='1.0',state='not_started')
            db.execute('INSERT INTO control_lease VALUES(1,?)', (mid,))
            db.execute('UPDATE missions SET data=? WHERE id=?', (json.dumps(data, ensure_ascii=False), mid))
            self._event(db, mid, 'mission_started', {'runId': data['runId'],
                'execution': 'ground_camera_collection_only' if data.get('cameraJobId') else 'read_only_shadow'})
        self.export(mid)
        return data, True

    def release(self, mid):
        with self.lock, self.connect() as db:
            db.execute('DELETE FROM control_lease WHERE mission_id=?', (mid,))

    def active(self):
        with self.connect() as db:
            row = db.execute('SELECT mission_id FROM control_lease WHERE slot=1').fetchone()
        return row[0] if row else None

    def reserve_diagnostic(self, owner):
        with self.lock, self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM control_lease').fetchone():
                raise Conflict('请先结束当前采集任务。')
            if db.execute('SELECT 1 FROM execution_diagnostics WHERE active=1').fetchone():
                raise Conflict('已有起降诊断；不会重复起飞。')
            if db.execute('SELECT 1 FROM camera_jobs WHERE active=1').fetchone():
                raise Conflict('地面相机作业尚未恢复，不能启动起降诊断。')
            data=dict(id='diagnostic-'+uuid.uuid4().hex,ownerInstance=owner,state='reserved',
                      createdAt=now(),landingAllowed=True,missionSuccess='unknown',
                      scope='in-place dynamics diagnostic; not an inspection mission')
            db.execute('INSERT INTO execution_diagnostics VALUES(?,?,1)',(data['id'],json.dumps(data)))
        return data

    def diagnostic(self, did):
        with self.connect() as db:
            row=db.execute('SELECT data FROM execution_diagnostics WHERE id=?',(did,)).fetchone()
        if not row:
            raise ValueError('Unknown diagnostic')
        return json.loads(row[0])

    def diagnostics(self):
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute('SELECT data FROM execution_diagnostics ORDER BY rowid DESC LIMIT 20')]

    def diagnostic_change(self, did, active=True, **changes):
        with self.lock,self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT data FROM execution_diagnostics WHERE id=?',(did,)).fetchone()
            if not row:
                raise ValueError('Unknown diagnostic')
            data=json.loads(row[0])
            data.update(changes,updatedAt=now())
            db.execute('UPDATE execution_diagnostics SET data=?,active=? WHERE id=?',
                       (json.dumps(data,ensure_ascii=False),int(active),did))
        return data

    def active_diagnostic(self):
        with self.connect() as db:
            row=db.execute('SELECT id FROM execution_diagnostics WHERE active=1').fetchone()
        return row[0] if row else None

    def reserve_camera(self,owner,mid,plan):
        self.identifier(mid)
        if (not isinstance(plan,list) or len(plan)!=3 or any(not isinstance(p,dict) or set(p)!={'yawDegrees','pitchDegrees'} for p in plan)):
            raise ValueError('地面采集仅支持三视角计划')
        with self.lock,self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT data FROM missions WHERE id=?',(mid,)).fetchone()
            if not row or json.loads(row[0])['state']!='draft': raise Conflict('相机作业需要未启动的新任务')
            if (db.execute('SELECT 1 FROM control_lease').fetchone() or
                db.execute('SELECT 1 FROM execution_diagnostics WHERE active=1').fetchone() or
                db.execute('SELECT 1 FROM camera_jobs WHERE active=1').fetchone()):
                raise Conflict('任务、起降或相机控制占用中')
            record=dict(id='camera-'+uuid.uuid4().hex,missionId=mid,ownerInstance=owner,plan=plan,state='reserved',
                createdAt=now(),updatedAt=now(),cameraWrites=0,recoveryAttempts=0,restoreVerified=False,
                flightControlApplied=False,controlScope='ground_camera_only')
            db.execute('INSERT INTO camera_jobs VALUES(?,?,1)',(record['id'],json.dumps(record,ensure_ascii=False)))
            self._event(db,mid,'camera_reserved',record)
        self.export(mid)
        return record

    def camera_job(self,cid):
        if not isinstance(cid,str) or not re.fullmatch(r'camera-[a-f0-9]{32}',cid): raise ValueError('Invalid camera job ID')
        with self.connect() as db:
            row=db.execute('SELECT data FROM camera_jobs WHERE id=?',(cid,)).fetchone()
        if not row: raise ValueError('Unknown camera job')
        return json.loads(row[0])

    def active_camera_job(self):
        with self.connect() as db:
            row=db.execute('SELECT id FROM camera_jobs WHERE active=1').fetchone()
        return row[0] if row else None

    def camera_job_change(self,cid,active=True,event=None,**fields):
        with self.lock,self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT data FROM camera_jobs WHERE id=?',(cid,)).fetchone()
            if not row: raise ValueError('Unknown camera job')
            record=json.loads(row[0]); record.update(fields,updatedAt=now())
            if record['id']!=cid: raise ValueError('Camera identity changed')
            db.execute('UPDATE camera_jobs SET data=?,active=? WHERE id=?',(json.dumps(record,ensure_ascii=False,allow_nan=False),int(active),cid))
            self._event(db,record['missionId'],event or 'camera_state_changed',record)
        self.export(record['missionId'])
        return record

    def events(self, mid, after=0):
        self.identifier(mid)
        with self.connect() as db:
            rows = db.execute('SELECT seq,time,kind,payload FROM events WHERE mission_id=? AND seq>? ORDER BY seq', (mid, after))
            return [dict(seq=r[0], missionId=mid, recordedAt=r[1], eventType=r[2], payload=json.loads(r[3])) for r in rows]

    def recover(self):
        # Recovery must also cover tasks older than the UI's 100-record page.
        with self.connect() as db:
            records = [json.loads(r[0]) for r in db.execute('SELECT data FROM missions')]
        active=self.active()
        candidates=[]
        for record in records:
            if (record['state'] in ('running','paused') or record['id']==active or
                record.get('usageRecovery',{}).get('state') in ('pending','blocked')):
                candidates.append(record['id'])
                if record['state'] in ('running','paused'):
                    self.change(record['id'],'runtime_recovered_without_replay',state='interrupted',
                        usageRecovery=dict(state='pending',reasons=['worker_exit_requires_verification']))
        return candidates

    def pending_recoveries(self):
        with self.connect() as db:
            records=[json.loads(row[0]) for row in db.execute('SELECT data FROM missions')]
        return [dict(missionId=r['id'],**r['usageRecovery']) for r in records
                if r.get('usageRecovery',{}).get('state') in ('pending','blocked')]

    def settle_capture(self,mid,recovery,usage=None,release=False):
        with self.lock,self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT data FROM missions WHERE id=?',(self.identifier(mid),)).fetchone()
            if row is None:
                raise MissionNotFound(mid)
            data=json.loads(row[0])
            unchanged=data.get('usageRecovery',{}).get('fingerprint')==recovery['fingerprint']
            if not unchanged:
                data.update(usageRecovery=dict(recovery,checkedAt=now()),updatedAt=now())
                if usage is not None:
                    data['usage']=usage
                if data['state'] in ('running','paused'):
                    data['state']='interrupted'
                if release:
                    data['pendingCaptureRequest']=None
                    data['captureLifecycle']=dict(data.get('captureLifecycle',{}),state='exited',exitConfirmed=True)
                db.execute('UPDATE missions SET data=? WHERE id=?',(json.dumps(data,ensure_ascii=False),mid))
                self._event(db,mid,'resource_usage_reconciled' if release else 'capture_recovery_blocked',data['usageRecovery'])
            if release:
                db.execute('DELETE FROM control_lease WHERE mission_id=?',(mid,))
        if not unchanged:
            self.export(mid)
        return data
