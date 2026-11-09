import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import traceback
from pathlib import Path

from .perception import Perception, Busy, ModelsUnavailable
from .store import Store, MissionNotFound


def handler(service, workspace):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(50)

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
            if self.path!='/api/perception/health':
                return self.reply(404,{'error':'Unknown endpoint'})
            self.reply(200,dict(service='autms-perception',workspace=str(workspace),pid=os.getpid(),
                models=service.models.ready(),queueCapacity=1,device='cpu',controlEligible=False))

        def do_POST(self):
            try:
                if self.path!='/api/perception/analyze':
                    return self.reply(404,{'error':'Unknown endpoint'})
                if 'application/json' not in self.headers.get('Content-Type',''):
                    raise ValueError('Expected application/json')
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=16384:
                    raise ValueError('Invalid request length')
                data=json.loads(self.rfile.read(size))
                if not isinstance(data,dict):
                    raise ValueError('Expected JSON object')
                self.reply(200,service.analyze(data))
            except Busy as exc:
                self.reply(429,{'error':str(exc)})
            except ModelsUnavailable as exc:
                self.reply(503,{'error':str(exc)})
            except MissionNotFound:
                self.reply(404,{'error':'Mission not found'})
            except (ValueError,TypeError,KeyError) as exc:
                self.reply(400,{'error':str(exc)})
            except Exception as exc:
                traceback.print_exc()
                self.reply(502,{'error':type(exc).__name__,'message':'本地模型推理失败，未生成替代结果。'})
    return Handler


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--workspace',default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument('--data-root')
    parser.add_argument('--port',type=int,default=5181)
    args=parser.parse_args()
    workspace=Path(args.workspace).resolve()
    server=ThreadingHTTPServer(('127.0.0.1',args.port),BaseHTTPRequestHandler)
    service=Perception(workspace,Store(args.data_root or workspace/'research/mainline_20261020/runtime_data'))
    server.RequestHandlerClass=handler(service,workspace)
    print(json.dumps({'service':'autms-perception','port':server.server_port}),flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__=='__main__':
    main()
