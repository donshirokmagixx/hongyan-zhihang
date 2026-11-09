"""Persistent run lifecycle with a single external worker and bounded queue."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import subprocess
import sys
import threading
import uuid

from .artifacts import atomic_json

ROOT = Path(__file__).resolve().parents[1]
STATES = {'queued', 'running'}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RunStore:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='fpv-worker')
        self.processes: dict[str, subprocess.Popen] = {}
        self.closing = False
        for directory in self.root.iterdir():
            if directory.is_dir() and (directory / 'status.json').exists():
                record = self._read(directory / 'status.json')
                if record['state'] in STATES:
                    record.update(state='failed', error='服务重启，上一轮未完成；可按原配置重跑。', updatedAt=now())
                    atomic_json(directory / 'status.json', record)

    @staticmethod
    def _read(path: Path) -> dict:
        return json.loads(path.read_text(encoding='utf-8'))

    def directory(self, run_id: str) -> Path:
        if not run_id.startswith('fpv-') or len(run_id) != 20 or any(c not in '0123456789abcdef' for c in run_id[4:]):
            raise KeyError('无效实验编号')
        path = self.root / run_id
        if not (path / 'status.json').is_file():
            raise KeyError('实验不存在')
        return path

    def list(self) -> list[dict]:
        with self.lock:
            result = [self.get(p.name) for p in self.root.iterdir() if p.is_dir() and (p / 'status.json').is_file()]
            return sorted(result, key=lambda item: item['createdAt'], reverse=True)

    def get(self, run_id: str, detail: bool = False) -> dict:
        with self.lock:
            directory = self.directory(run_id)
            record = self._read(directory / 'status.json')
            if record['state'] == 'running' and (directory / 'progress.json').exists():
                record['progress'] = self._read(directory / 'progress.json')['progress']
            if detail and record['state'] == 'completed':
                record['result'] = self._read(directory / 'result.json')
            return record

    def create(self, config: dict, payload: dict | None = None) -> dict:
        with self.lock:
            if self.closing:
                raise ValueError('服务正在停止')
            records = self.list()
            if len(records) >= 200:
                raise ValueError('本地已保存200次实验，请先归档历史结果。')
            if sum(item['state'] in STATES for item in records) >= 8:
                raise ValueError('最多排队8次实验，请等待已有实验完成。')
            run_id = 'fpv-' + uuid.uuid4().hex[:16]
            directory = self.root / run_id
            directory.mkdir()
            record = {'id': run_id, 'state': 'queued', 'createdAt': now(), 'updatedAt': now(),
                      'config': config, 'progress': 0.0, 'error': None,
                      'sourceKind': 'imported_trajectory' if payload else 'synthetic_sensor_replay'}
            atomic_json(directory / 'config.json', config)
            if payload:
                atomic_json(directory / 'input.json', payload)
            atomic_json(directory / 'status.json', record)
            self.pool.submit(self._execute, run_id)
            return record

    def _execute(self, run_id: str) -> None:
        directory = self.root / run_id
        with self.lock:
            record = self.get(run_id)
            if record['state'] != 'queued' or self.closing:
                return
            record.update(state='running', updatedAt=now())
            atomic_json(directory / 'status.json', record)
            with (directory / 'worker.stdout.log').open('wb') as out, (directory / 'worker.stderr.log').open('wb') as err:
                try:
                    process = subprocess.Popen([sys.executable, '-m', 'fpv_lab.worker', str(directory)],
                        cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0)
                except Exception as exc:
                    record.update(state='failed', error=str(exc), updatedAt=now())
                    atomic_json(directory / 'status.json', record)
                    return
            self.processes[run_id] = process
        timed_out = False
        try:
            process.wait(timeout=180)
        except subprocess.TimeoutExpired:
            timed_out = True
            process.terminate()
            process.wait(timeout=10)
        with self.lock:
            self.processes.pop(run_id, None)
            record = self.get(run_id)
            if record['state'] == 'cancelled':
                return
            if process.returncode == 0 and (directory / 'manifest.json').exists():
                result = self._read(directory / 'result.json')
                record.update(state='completed', progress=1.0, metrics=result['metrics'], error=None)
            else:
                diagnostic = (directory / 'worker.stderr.log').read_text(encoding='utf-8', errors='replace')[-1200:]
                record.update(state='failed', error='实验超过180秒，已停止。' if timed_out else diagnostic or '实验进程未正常结束')
            record['updatedAt'] = now()
            atomic_json(directory / 'status.json', record)

    def cancel(self, run_id: str) -> dict:
        with self.lock:
            directory = self.directory(run_id)
            record = self.get(run_id)
            if record['state'] not in STATES:
                return record
            (directory / 'cancel.requested').touch()
            record.update(state='cancelled', updatedAt=now(), error=None)
            atomic_json(directory / 'status.json', record)
            process = self.processes.get(run_id)
            if process and process.poll() is None:
                process.terminate()
            return record

    def repeat(self, run_id: str) -> dict:
        with self.lock:
            directory = self.directory(run_id)
            config = self._read(directory / 'config.json')
            payload = self._read(directory / 'input.json') if (directory / 'input.json').exists() else None
            return self.create(config, payload)

    def close(self) -> None:
        with self.lock:
            self.closing = True
            for record in self.list():
                if record['state'] in STATES:
                    self.cancel(record['id'])
        self.pool.shutdown(wait=True, cancel_futures=True)


def validate_import(payload: dict) -> tuple[dict, dict]:
    allowed = {'name', 'referenceText', 'estimateText', 'alignment', 'maxDiffS', 'failureThresholdM'}
    if not isinstance(payload, dict) or set(payload) - allowed:
        raise ValueError('导入字段不正确')
    for key in ('referenceText', 'estimateText'):
        if not isinstance(payload.get(key), str) or not payload[key].strip() or len(payload[key]) > 1_500_000:
            raise ValueError('需要有效的参考与估计轨迹文本，每份最多1.5MB')
    alignment = payload.get('alignment', 'none')
    if alignment not in ('none', 'se3'):
        raise ValueError('对齐方式必须是none或se3')
    threshold = payload.get('failureThresholdM', 1.0)
    tolerance = payload.get('maxDiffS', 0.02)
    for value, lower, upper in ((threshold, 0.1, 10), (tolerance, 0.000001, 0.2)):
        if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or not lower <= value <= upper:
            raise ValueError('导入评价阈值或时间容差超出范围')
    name = payload.get('name', '导入轨迹评价')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
        raise ValueError('实验名称需为1–100个字符')
    from .trajectory import parse_trajectory
    for key in ('referenceText', 'estimateText'):
        rows = parse_trajectory(payload[key])
        if len(rows) > 100_000:
            raise ValueError('单份轨迹最多100000点')
    config = {'kind': 'trajectory_evaluation', 'name': name.strip(), 'alignment': alignment,
              'maxDiffS': float(tolerance), 'failureThresholdM': float(threshold)}
    return config, {key: payload[key] for key in ('referenceText', 'estimateText')}
