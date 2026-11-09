"""Run in airsim_drl. Independent sole writer with a read-only health endpoint."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys

# This conda env has _sqlite3.pyd but lacks sqlite3.dll. Resolve the existing conda
# base SQLite only while importing sqlite3, without altering env files or PATH.
try:
    import sqlite3
except ImportError:
    if os.name!='nt':raise
    _dll_dir=Path(sys.prefix)/'Library/bin'
    if not (_dll_dir/'sqlite3.dll').is_file():
        _dll_dir=Path(sys.prefix).parents[1]/'Library/bin'
    with os.add_dll_directory(str(_dll_dir)):
        import sqlite3

from .control_lock import workspace_lock
from .maintenance import active as maintenance_active
from .executor import Executor
from .flight_adapter import AirSimAdapter
from .store import Store, Conflict
from .dispatch import StartNotDispatched
from . import __version__


def handler(executor, workspace):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(6)

        def log_message(self,*args):
            pass

        def reply(self,status,body):
            raw=json.dumps(body,ensure_ascii=False,allow_nan=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Content-Length',str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path in ('/api/executor/vertical-trial','/api/executor/horizontal-trial'):
                with executor.lock:return self.reply(200,executor.vertical_trial.status())
            if self.path=='/api/executor/collision-probe':
                return self.reply(200,executor.collision_probe.status())
            if self.path!='/api/executor/health':
                return self.reply(404,dict(error='Unknown endpoint'))
            self.reply(200,dict(service='autms-executor',version=__version__,workspace=str(workspace),pid=os.getpid(),
                                pythonVersion=sys.version.split()[0],storageSqliteVersion=sqlite3.sqlite_version,
                                **executor.status()))

        def do_POST(self):
            try:
                if 'application/json' not in self.headers.get('Content-Type',''):
                    raise ValueError('Expected application/json')
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=8192:
                    raise ValueError('Invalid request size')
                data=json.loads(self.rfile.read(size))
                if not isinstance(data,dict):
                    raise ValueError('Expected object')
                new_work_routes=('/api/executor/vertical-trial/start','/api/executor/horizontal-trial/start',
                    '/api/executor/horizontal-observation-trial/start','/api/executor/camera/begin',
                    '/api/executor/camera/recover','/api/executor/vertical/preflight',
                    '/api/executor/collision-probe/start','/api/executor/begin')
                if self.path in new_work_routes and any((executor.store.root/name).exists() for name in (
                        'motion_capture_unresolved.json','observation_task_dispatch_unresolved.json')):
                    raise StartNotDispatched('Motion capture or bounded task ownership is unresolved')
                if self.path=='/api/executor/vertical-trial/start':
                    from .vertical_trial_service import start
                    return self.reply(202,start(executor,workspace,data))
                if self.path=='/api/executor/horizontal-trial/start':
                    from .vertical_trial_service import start_horizontal
                    return self.reply(202,start_horizontal(executor,workspace,data))
                if self.path=='/api/executor/horizontal-observation-trial/start':
                    from .vertical_trial_service import start_horizontal_observation
                    return self.reply(202,start_horizontal_observation(executor,workspace,data))
                if self.path=='/api/executor/vertical-trial/recover-ground':
                    from .vertical_trial_service import recover_ground
                    return self.reply(202,recover_ground(executor,workspace,data))
                if self.path in ('/api/executor/vertical-trial/heartbeat','/api/executor/vertical-trial/abort'):
                    from .vertical_trial_service import command
                    return self.reply(200,command(executor,self.path.rsplit('/',1)[-1],data))
                if self.path=='/api/executor/vertical-trial/reconcile-ground':
                    if data:raise ValueError('Ground reconciliation does not accept state overrides')
                    with executor.lock:
                        status=executor.vertical_trial.status()
                        if not status['quarantined']:raise Conflict('No quarantined trial requires reconciliation')
                        if not executor.vertical_trial.current.get('grant'):
                            raise Conflict('Unreadable trial ownership record requires archive review; no automatic release')
                        executor.trial_reconcile_requested=True
                        executor.trial_reconcile_deadline=executor.clock()+5.
                        executor.trial_reconcile_error=None
                        return self.reply(202,dict(state='pending_fresh_ground_confirmation',runId=status['runId'],controlApplied=False))
                if self.path=='/api/executor/collision-probe/start':
                    from .collision_probe_service import start
                    return self.reply(202,start(executor,workspace,data))
                if self.path=='/api/executor/collision-probe/recover':
                    if data:raise ValueError('Recovery does not accept state overrides')
                    from .environment_probe import scene_process
                    with executor.lock:return self.reply(200,executor.collision_probe.recover(scene_process(workspace)))
                if self.path=='/api/executor/collision-probe/abort':
                    if set(data)!={'jobId'}:raise ValueError('Expected exact collision job identity')
                    with executor.lock:return self.reply(200,executor.collision_probe.abort(data['jobId']))
                if self.path.startswith('/api/executor/camera/'):
                    with executor.lock:
                        action=self.path.rsplit('/',1)[-1]
                        if action in ('begin','recover'):
                            if (maintenance_active(workspace) or executor.current or executor.quarantined or not executor.connected or
                                executor.vertical_preflight_inflight or executor.collision_prepare_pending or executor.collision_probe.status()['active'] or
                                executor.trial_preparing or executor.vertical_trial.status()['active']):
                                raise Conflict('执行器维护、占用或未就绪')
                        if action=='begin':
                            return self.reply(200,executor.camera.begin(data['cameraJobId'],data['ownerInstance']))
                        if action=='heartbeat':
                            return self.reply(200,executor.camera.heartbeat(data['cameraJobId'],data['token'],data['ownerInstance']))
                        if action=='command':
                            return self.reply(200,executor.camera.command(data['cameraJobId'],data['token'],data['ownerInstance'],data['command'],data.get('index')))
                        if action=='recover': return self.reply(200,executor.camera.recover())
                if self.path=='/api/executor/vertical/preflight':
                    from .executor_vertical_preflight import inspect
                    return self.reply(200,inspect(executor,workspace,data))
                if self.path=='/api/executor/begin':
                    if maintenance_active(workspace):
                        raise Conflict('研究服务维护升级中，拒绝新起降请求。')
                    return self.reply(200,executor.begin(data['diagnosticId'],data['ownerInstance']))
                if self.path in ('/api/executor/heartbeat','/api/executor/abort'):
                    method=executor.heartbeat if self.path.endswith('heartbeat') else executor.abort
                    return self.reply(200,method(data['diagnosticId'],data['token'],data['ownerInstance']))
                if self.path=='/api/executor/reconcile':
                    return self.reply(200,executor.reconcile())
                if self.path=='/api/executor/recover-ground':
                    return self.reply(200,executor.recover_ground())
                self.reply(404,dict(error='Unknown endpoint'))
            except StartNotDispatched as exc:
                self.reply(409,dict(error=str(exc),dispatchOutcome='not_dispatched'))
            except Conflict as exc:
                self.reply(409,dict(error=str(exc)))
            except (ValueError,TypeError,KeyError) as exc:
                self.reply(400,dict(error=str(exc)))
            except Exception as exc:
                self.reply(502,dict(error=type(exc).__name__))
    return Handler


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--workspace',default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument('--port',type=int,default=5182)
    args=parser.parse_args()
    workspace=Path(args.workspace).resolve()
    # Bind and take the OS lock before constructing a worker; a duplicate does no RPC.
    server=ThreadingHTTPServer(('127.0.0.1',args.port),BaseHTTPRequestHandler)
    try:
        with workspace_lock(workspace,allow_unresolved=True):
            store=Store(workspace/'research/mainline_20261020/runtime_data')
            executor=Executor(store,AirSimAdapter)
            server.RequestHandlerClass=handler(executor,workspace)
            executor.start_worker()
            print(json.dumps(dict(service='autms-executor',port=server.server_port)),flush=True)
            try:
                server.serve_forever()
            finally:
                executor.close()
    finally:
        server.server_close()


if __name__=='__main__':
    main()
