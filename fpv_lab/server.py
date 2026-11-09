"""Loopback-only FPV experiment API, with computation in separate processes."""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import urllib.parse

from . import __version__
from .artifacts import export_zip
from .artifacts import digest
from .store import ROOT, RunStore, validate_import

MAX_BODY = 3_200_000


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, store):
        self.store = store
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    server: Server

    def respond(self, code: int, data: dict | bytes, mime: str = 'application/json; charset=utf-8', filename=None):
        body = json.dumps(data, ensure_ascii=False, allow_nan=False).encode('utf-8') if isinstance(data, dict) else data
        self.send_response(code)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if filename:
            self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def body(self) -> dict:
        if self.headers.get_content_type() != 'application/json':
            raise ValueError('请以application/json提交')
        size = int(self.headers.get('Content-Length', '0'))
        if not 0 < size <= MAX_BODY:
            raise ValueError('请求大小必须在1字节与3.2MB之间')
        def invalid(value):
            raise ValueError('不接受NaN或Infinity')
        data = json.loads(self.rfile.read(size), parse_constant=invalid)
        if not isinstance(data, dict):
            raise ValueError('请求必须是JSON对象')
        return data

    def route(self, mutate=False):
        origin = self.headers.get('Origin')
        if origin:
            parsed_origin = urllib.parse.urlsplit(origin)
            if parsed_origin.scheme != 'http' or parsed_origin.hostname not in ('localhost', '127.0.0.1') or parsed_origin.port not in (5174, 5175, 4173, self.server.server_port):
                return self.respond(403, {'error': '仅接受本地实验页面请求'})
        path = urllib.parse.urlsplit(self.path).path.rstrip('/')
        if not mutate:
            if path == '/api/fpv/health':
                return self.respond(200, {'service': 'fpv-lab', 'version': __version__, 'ready': True})
            if path == '/api/fpv/catalog':
                return self.respond(200, {'templates': [
                    {'id': 'slalom', 'name': '高速连续转弯', 'description': '预定义连续转弯运动，合成加速度与位置观测。', 'sourceKind': 'synthetic_sensor_replay'},
                    {'id': 'figure8', 'name': '八字航迹', 'description': '周期性方向变化，用于观察延迟测量处理。', 'sourceKind': 'synthetic_sensor_replay'}],
                    'algorithms': [
                        {'id': 'naive', 'name': '直接更新', 'description': '把收到的位置测量用于当前时刻。'},
                        {'id': 'timestamp_replay', 'name': '时间戳回放', 'description': '按采集时刻更新并重放历史传播。'}],
                    'limits': {'maxDurationS': 90, 'maxQueuedRuns': 8, 'maxStoredRuns': 200, 'workerCount': 1},
                    'datasets': [], 'capabilities': {'trajectoryImport': True, 'imageVio': False, 'policyTraining': False}})
            if path == '/api/fpv/runs':
                return self.respond(200, {'runs': self.server.store.list()})
            if path == '/api/fpv/datasets':
                return self.respond(200, {'datasets': public_datasets()})
            if path.startswith('/api/fpv/datasets/'):
                segments = path.split('/')
                if len(segments) not in (5, 6):
                    raise KeyError('公开轨迹不存在')
                record = next((item for item in public_datasets() if item['id'] == segments[4]), None)
                if record is None:
                    raise KeyError('公开轨迹不存在')
                source = ROOT / 'fpv_lab' / 'data' / 'uzh_fpv' / record['file']
                if Path(record['file']).name != record['file'] or digest(source) != record['sha256']:
                    raise ValueError('公开参考轨迹哈希校验失败')
                if len(segments) == 6:
                    if segments[5] != 'download':
                        raise KeyError('公开轨迹接口不存在')
                    return self.respond(200, source.read_bytes(), 'text/plain; charset=utf-8', record['file'])
                from .trajectory import parse_trajectory
                rows = parse_trajectory(source.read_text(encoding='utf-8'))
                stride = max(1, (len(rows) + 798) // 799)
                preview = rows[::stride]
                if preview[-1] is not rows[-1]:
                    preview.append(rows[-1])
                start = rows[0]['t']
                return self.respond(200, {'record': record, 'points': [dict(t=row['t'] - start, position=row['position']) for row in preview]})
        elif path == '/api/fpv/runs':
            from .engine import validate_config
            return self.respond(202, self.server.store.create(validate_config(self.body())))
        elif path == '/api/fpv/import-evaluation':
            config, payload = validate_import(self.body())
            return self.respond(202, self.server.store.create(config, payload))
        parts = path.split('/')
        if len(parts) in (5, 6) and parts[:4] == ['', 'api', 'fpv', 'runs']:
            run_id = parts[4]
            if len(parts) == 5 and not mutate:
                return self.respond(200, self.server.store.get(run_id, detail=True))
            if len(parts) == 6:
                action = parts[5]
                if mutate and action == 'cancel':
                    return self.respond(200, self.server.store.cancel(run_id))
                if mutate and action == 'repeat':
                    return self.respond(202, self.server.store.repeat(run_id))
                if not mutate and action == 'export':
                    record = self.server.store.get(run_id)
                    if record['state'] != 'completed':
                        return self.respond(409, {'error': '实验完成后才能导出'})
                    return self.respond(200, export_zip(self.server.store.directory(run_id)), 'application/zip', run_id + '.zip')
        return self.respond(404, {'error': '接口不存在'})

    def dispatch(self, mutate=False):
        try:
            self.route(mutate)
        except KeyError as exc:
            self.respond(404, {'error': str(exc)})
        except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            self.respond(400, {'error': str(exc)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            self.log_error('FPV request failed: %s', exc)
            self.respond(500, {'error': '实验服务处理失败，请查看本地服务日志。'})

    def do_GET(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch(True)


def public_datasets():
    manifest = ROOT / 'fpv_lab' / 'data' / 'uzh_fpv' / 'manifest.json'
    if not manifest.exists():
        return []
    return json.loads(manifest.read_text(encoding='utf-8'))['records']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8790)
    parser.add_argument('--data-dir', type=Path, default=ROOT / 'fpv_lab' / 'runs')
    args = parser.parse_args()
    store = RunStore(args.data_dir)
    server = Server(('127.0.0.1', args.port), store)
    print(f'FPV Lab {__version__} http://127.0.0.1:{server.server_port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        store.close()


if __name__ == '__main__':
    main()
