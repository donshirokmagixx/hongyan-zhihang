"""Standalone local runtime; survives a browser/Vite shutdown. No auto-flight."""
import argparse
import json
import hashlib
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from .engine import Runtime
from .configuration import configurations
from .maintenance import active as maintenance_active
from .regions import list_regions
from .environment_evidence import latest as latest_environment_evidence
from .contact_evidence import latest as latest_contact_evidence
from .store import Conflict, MissionNotFound
from . import __version__


def handler(runtime):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(55)

        def log_message(self, *args):
            pass

        def reply(self, status, data):
            raw = json.dumps(data, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            self.dispatch()

        def do_POST(self):
            self.dispatch()

        def dispatch(self):
            try:
                parsed = urlsplit(self.path)
                parts = parsed.path.strip('/').split('/')
                prefix = ['api', 'runtime']
                if parts[:2] != prefix:
                    return self.reply(404, {'error': 'Unknown endpoint'})
                if self.command == 'GET' and parts[2:] == ['health']:
                    return self.reply(200, dict(service='autms-research-runtime', version=__version__, schemaVersion='2.0', observationSchemaVersion='3.0',
                        instanceId=runtime.session, pid=os.getpid(),
                        workspace=str(runtime.workspace), activeMissionId=runtime.store.active(),
                        dataRoot=str(runtime.store.root),maintenance=maintenance_active(runtime.workspace),
                        activeCameraJobId=runtime.store.active_camera_job(),
                        verticalPreflightPending=runtime.vertical_preflight_inflight,
                        verticalTrialPending=(runtime.store.root/'vertical_trial_unresolved.json').exists(),
                        motionCapturePending=(runtime.store.root/'motion_capture_unresolved.json').exists(),
                        motionCaptureRecoveryPending=runtime.motion_observations.pending() if (runtime.store.root/'motion_capture_unresolved.json').exists() else [],
                        observationTaskPending=(runtime.store.root/'observation_task_dispatch_unresolved.json').exists(),
                        observationTaskRecoveryPending=runtime.observation_tasks.pending(),
                        captureRecoveryPending=runtime.store.pending_recoveries(),
                        surveyPending=runtime.surveys.pending(),
                        capabilities={'capture': True, 'flight': False, 'inPlaceFlightDiagnostic':True,
                                      'visualCompletion': False, 'foresightCheckpoint': False,'pathCheck':True,'geometrySurvey':True,
                                      'groundCameraCollection':True,'environmentEvidence':True,'contactEvidence':True,
                                      'verticalPreflight':True,'baseAdmission':True,'guardedVerticalTrial':True,
                                      'horizontalAdmission':True,'boundedHorizontalTrial':True,'airborneCheckpointCapture':True,
                                      'boundedObservationTasks':True,'taskEvidenceVerification':True}))
                if self.command=='GET' and parts[2:]==['task-verifications']:
                    query=parse_qs(parsed.query,keep_blank_values=True)
                    if set(query)!={'kind','sourceId','runId'} or any(len(v)!=1 for v in query.values()):
                        raise ValueError('Expected one kind, sourceId and runId query field')
                    source=dict(kind=query['kind'][0],id=query['sourceId'][0],runId=query['runId'][0] or None)
                    return self.reply(200,dict(verifications=runtime.task_verifications.list(source)))
                if self.command=='GET' and len(parts)==4 and parts[2]=='task-verifications':
                    if parsed.query:raise ValueError('A saved snapshot does not accept query overrides')
                    return self.reply(200,runtime.task_verifications.read(parts[3]))
                if self.command=='GET' and parts[2:]==['observation-tasks']:
                    return self.reply(200,dict(tasks=runtime.observation_tasks.list()))
                if self.command=='GET' and len(parts)==4 and parts[2]=='observation-tasks':
                    return self.reply(200,runtime.observation_tasks.get(parts[3]))
                if self.command=='GET' and len(parts)==5 and parts[2]=='observation-tasks' and parts[4]=='report':
                    return self.reply(200,runtime.observation_tasks.report(parts[3]))
                if self.command=='GET' and parts[2:]==['horizontal-observation-trials','current']:
                    state=runtime.executor_request('vertical-trial')
                    return self.reply(200,dict(state,observationCapture=runtime.motion_observations.read(state['runId']) if state.get('runId') else None))
                if self.command=='GET' and len(parts)==5 and parts[2]=='horizontal-observation-trials':
                    if parts[4]=='report':return self.reply(200,runtime.horizontal_observation_report(parts[3]))
                    if parts[4]=='capture':return self.reply(200,runtime.motion_observations.read(parts[3]))
                if self.command=='GET' and len(parts)==7 and parts[2]=='horizontal-observation-trials' and parts[4]=='artifacts':
                    kind,raw=runtime.motion_observation_artifact(parts[3],parts[5],parts[6])
                    self.send_response(200);self.send_header('Content-Type',kind)
                    self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store')
                    self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(raw);return
                if self.command=='GET' and parts[2:] in (['vertical-trials','current'],['horizontal-trials','current']):
                    return self.reply(200,runtime.executor_request('vertical-trial'))
                if self.command=='GET' and len(parts)==5 and parts[2] in ('vertical-trials','horizontal-trials') and parts[4]=='report':
                    from .vertical_trial_service import report
                    return self.reply(200,report(runtime.store,parts[3]))
                if self.command=='GET' and parts[2:]==['collision-attribution']:
                    return self.reply(200,runtime.executor_request('collision-probe'))
                if self.command=='GET' and len(parts)==5 and parts[2]=='collision-attribution' and parts[4]=='report':
                    from .collision_probe_service import report
                    return self.reply(200,report(runtime.store,parts[3]))
                if self.command == 'GET' and parts[2:] == ['contact-evidence']:
                    return self.reply(200,latest_contact_evidence(runtime.workspace))
                if self.command == 'GET' and parts[2:] == ['environment-evidence']:
                    return self.reply(200,latest_environment_evidence(runtime.workspace))
                if self.command == 'GET' and parts[2:] == ['missions']:
                    return self.reply(200, {'missions': runtime.store.list()})
                if self.command == 'GET' and parts[2:] == ['configurations']:
                    return self.reply(200, configurations(runtime.workspace))
                if self.command == 'GET' and parts[2:] == ['regions']:
                    return self.reply(200,dict(regions=list_regions(runtime.workspace),executionMode='shadow'))
                if self.command == 'GET' and parts[2:] == ['perception']:
                    return self.reply(200,runtime.perception_status())
                if self.command == 'GET' and parts[2:] == ['executor']:
                    return self.reply(200,dict(executor=runtime.executor_status(),diagnostics=runtime.store.diagnostics(),
                        activeDiagnosticId=runtime.store.active_diagnostic()))
                if self.command=='GET' and len(parts)==6 and parts[2:4]==['executor','diagnostics'] and parts[5]=='report':
                    did=parts[4]
                    record=runtime.store.diagnostic(did)
                    folder=runtime.store.root/'diagnostics'/record['id']
                    file=folder/'events.jsonl'
                    events=[json.loads(line) for line in file.read_text(encoding='utf-8').splitlines()] if file.exists() else []
                    return self.reply(200,dict(diagnostic=record,events=events,scope='dynamics only; no inspection completion'))
                if self.command == 'POST':
                    # Browser mutations must use the same-origin BFF, not cross-site form posts.
                    if 'application/json' not in self.headers.get('Content-Type', ''):
                        raise ValueError('Content-Type must be application/json')
                    length = int(self.headers.get('Content-Length', '0'))
                    if not 0 < length <= 65536:
                        raise ValueError('Invalid request length')
                    data = json.loads(self.rfile.read(length))
                    if not isinstance(data, dict):
                        raise ValueError('Request must be an object')
                    if parts[2:]==['task-verifications']:
                        if parsed.query:raise ValueError('Verification creation does not accept query overrides')
                        return self.reply(201,runtime.task_verifications.create(data))
                    if parts[2:]==['observation-tasks']:
                        return self.reply(201,runtime.observation_tasks.create(data))
                    if len(parts)==5 and parts[2]=='observation-tasks':
                        if parts[4]=='start':return self.reply(202,runtime.observation_tasks.start(parts[3],data))
                        if parts[4]=='abort':return self.reply(202,runtime.observation_tasks.abort(parts[3],data))
                        if parts[4]=='reconcile':
                            if data:raise ValueError('Task reconciliation accepts no fact overrides')
                            return self.reply(200,runtime.observation_tasks.reconcile(parts[3]))
                    if parts[2:]==['base-admissions']:
                        if set(data)!={'collisionId','artifactSha256'}:raise ValueError('Expected exact collision reference')
                        from .base_admission import build_profile,publish_profile
                        with runtime.operations:
                            runtime.ensure_writable()
                            reference=publish_profile(runtime.workspace,build_profile(runtime.workspace,data['collisionId'],data['artifactSha256']))
                        return self.reply(201,reference)
                    if parts[2:]==['vertical-trials']:
                        return self.reply(202,runtime.start_vertical_trial(data))
                    if parts[2:]==['horizontal-admissions']:
                        if set(data)!={'baseProfileId','artifactSha256'}:raise ValueError('Expected exact base admission reference')
                        from .horizontal_admission import build_profile,publish_profile
                        with runtime.operations:
                            runtime.ensure_writable()
                            reference=publish_profile(runtime.workspace,build_profile(runtime.workspace,data['baseProfileId'],data['artifactSha256']))
                        return self.reply(201,reference)
                    if parts[2:]==['horizontal-trials']:
                        return self.reply(202,runtime.start_horizontal_trial(data))
                    if parts[2:]==['horizontal-observation-trials']:
                        return self.reply(202,runtime.start_horizontal_observation_trial(data))
                    if len(parts)==5 and parts[2]=='horizontal-observation-trials' and parts[4]=='reconcile-capture':
                        if data:raise ValueError('Reconciliation accepts no control or accounting overrides')
                        return self.reply(200,runtime.motion_observations.reconcile(parts[3]))
                    if parts[2:]==['vertical-trials','reconcile-ground']:
                        if data:raise ValueError('Ground reconciliation does not accept state overrides')
                        return self.reply(202,runtime.executor_request('vertical-trial/reconcile-ground',{}))
                    if len(parts)==5 and parts[2]=='vertical-trials' and parts[4]=='recover-ground':
                        if set(data)!={'expectedExecutorInstance'}:raise ValueError('Expected current executor identity only')
                        if runtime.closed.is_set() or maintenance_active(runtime.workspace):raise Conflict('Runtime is unavailable for recovery')
                        if (runtime.store.active() or runtime.store.active_diagnostic() or runtime.store.active_camera_job() or
                            runtime.store.pending_recoveries() or runtime.surveys.pending()):
                            raise Conflict('Other work blocks ground recovery')
                        return self.reply(202,runtime.executor_request('vertical-trial/recover-ground',dict(data,runId=parts[3]),timeout=12))
                    if len(parts)==5 and parts[2] in ('vertical-trials','horizontal-trials','horizontal-observation-trials') and parts[4]=='abort':
                        if data:raise ValueError('Abort does not accept overrides')
                        return self.reply(200,runtime.abort_vertical_trial(parts[3]))
                    if parts[2:] == ['missions']:
                        return self.reply(201, runtime.create(data))
                    if parts[2:] == ['camera-collections']:
                        return self.reply(201,runtime.camera_collections.start(data))
                    if parts[2:] == ['camera-recover']:
                        if data:
                            raise ValueError('相机恢复不接受姿态或旧指令覆盖。')
                        return self.reply(200,runtime.recover_camera())
                    if parts[2:] == ['executor','diagnostics']:
                        return self.reply(201,runtime.start_diagnostic(data))
                    if parts[2:] == ['vertical','preflight']:
                        return self.reply(200,runtime.vertical_preflight(data))
                    if parts[2:]==['collision-attribution']:
                        return self.reply(202,runtime.collision_attribution(data))
                    if parts[2:]==['collision-attribution','recover']:
                        return self.reply(200,runtime.executor_request('collision-probe/recover',data))
                    if parts[2:]==['collision-attribution','abort']:
                        return self.reply(200,runtime.executor_request('collision-probe/abort',data))
                    if parts[2:] == ['executor','reconcile']:
                        return self.reply(200,runtime.executor_request('reconcile',{}))
                    if parts[2:] == ['executor','recover-ground']:
                        return self.reply(200,runtime.executor_request('recover-ground',{}))
                    if len(parts)==6 and parts[2:4]==['executor','diagnostics'] and parts[5]=='abort':
                        return self.reply(200,runtime.abort_diagnostic(parts[4]))
                    if len(parts) == 5 and parts[2] == 'missions':
                        if parts[4] == 'start':
                            return self.reply(200, runtime.start(parts[3]))
                        if parts[4] == 'commands':
                            return self.reply(200, runtime.command(parts[3], data))
                        if parts[4] == 'analyze':
                            return self.reply(200,runtime.analyze(parts[3],data))
                        if parts[4] == 'reconcile-capture':
                            return self.reply(200,runtime.reconcile_capture(parts[3]))
                        if parts[4] == 'check-path':
                            return self.reply(200,runtime.check_path(parts[3],data))
                        if parts[4] == 'surveys':
                            return self.reply(201,runtime.surveys.create(parts[3],data))
                    if len(parts)==7 and parts[2]=='missions' and parts[4]=='surveys' and parts[6]=='reviews':
                        return self.reply(200,runtime.surveys.review(parts[3],parts[5],data))
                if self.command == 'GET' and len(parts) >= 4 and parts[2] == 'missions':
                    mid = parts[3]
                    record = runtime.store.get(mid)
                    if len(parts) == 4:
                        return self.reply(200, record)
                    if len(parts) == 5 and parts[4] == 'events':
                        after = int(parse_qs(parsed.query).get('after', ['0'])[0])
                        return self.reply(200, {'events': runtime.store.events(mid, max(0, after))})
                    if len(parts) == 5 and parts[4] == 'report':
                        return self.reply(200, runtime.report(mid))
                    if len(parts) == 5 and parts[4] == 'camera-job':
                        job=runtime.store.camera_job(record['cameraJobId']) if record.get('cameraJobId') else None
                        if job and job.get('missionId')!=mid:
                            raise Conflict('相机作业任务关联不一致。')
                        return self.reply(200,dict(cameraJob=job))
                    if len(parts)==5 and parts[4]=='surveys':
                        return self.reply(200,dict(surveys=runtime.surveys.list(mid)))
                    if len(parts)==6 and parts[4]=='surveys':
                        return self.reply(200,runtime.surveys.detail(mid,parts[5]))
                    if len(parts)==7 and parts[4]=='surveys' and parts[6]=='artifact':
                        return self.reply(200,runtime.surveys.detail(mid,parts[5])['dossier'])
                    if len(parts) == 7 and parts[4] == 'observations' and parts[6] == 'image':
                        oid = parts[5]
                        events = runtime.store.events(mid)
                        packet = next((e['payload'] for e in events if e['eventType'] == 'observation_captured' and
                                       e['payload'].get('observationId') == oid), None)
                        if packet is None:
                            return self.reply(404, {'error': 'Observation not found'})
                        image = Path(packet['imageRef']).resolve()
                        image.relative_to((runtime.store.root / 'missions' / mid / 'observations').resolve())
                        raw = image.read_bytes()
                        if hashlib.sha256(raw).hexdigest() != packet['sha256']:
                            raise ValueError('Image hash mismatch')
                        self.send_response(200)
                        self.send_header('Content-Type', 'image/png')
                        self.send_header('Content-Length', str(len(raw)))
                        self.send_header('Cache-Control', 'no-store')
                        self.end_headers()
                        self.wfile.write(raw)
                        return
                self.reply(404, {'error': 'Unknown endpoint'})
            except MissionNotFound:
                self.reply(404, {'error': 'Mission not found'})
            except Conflict as exc:
                self.reply(409, {'error': str(exc)})
            except (ValueError, TypeError) as exc:
                self.reply(400, {'error': str(exc)})
            except Exception as exc:
                # Provider errors must not include API keys / authenticated URLs.
                self.reply(502, {'error': type(exc).__name__, 'message': '运行服务失败，请检查本地日志。'})
    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--workspace', default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument('--data-root')
    parser.add_argument('--port', type=int, default=5180)
    args = parser.parse_args()
    # Bind first: a duplicate launch must never mark the live runtime's tasks interrupted.
    server = ThreadingHTTPServer(('127.0.0.1', args.port), BaseHTTPRequestHandler)
    runtime = Runtime(args.workspace, args.data_root or Path(args.workspace) / 'research/mainline_20261020/runtime_data')
    server.RequestHandlerClass = handler(runtime)
    print(json.dumps({'service': 'autms-research-runtime', 'port': args.port}), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        runtime.close()


if __name__ == '__main__':
    main()
