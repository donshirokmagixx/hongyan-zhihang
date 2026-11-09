"""Temporary loopback preview of one embedded HTML file; no workspace file server."""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlsplit

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[1]
sys.path.insert(0,str(ROOT))
from autms_runtime.process_identity import identity,ProcessHandle,generation_alive
OUT=FOLDER/'validation_20261108';OUT.mkdir(exist_ok=True)
STATE=OUT/'preview.json'
def read():return json.loads(STATE.read_text(encoding='utf-8'))
def write(value):STATE.write_text(json.dumps(value,indent=2),encoding='utf-8')

def serve():
    path=FOLDER/'workspace_v2/index.html';raw=path.read_bytes()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):self.respond()
        def do_HEAD(self):self.respond()
        def respond(self):
            route=urlsplit(self.path)
            if route.path=='/favicon.ico' and not route.query:self.send_response(204);self.end_headers();return
            if route.path not in ('/','/index.html') or route.query:self.send_error(404);return
            self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8')
            self.send_header('Content-Length',str(len(raw)));self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff');self.end_headers()
            if self.command!='HEAD':self.wfile.write(raw)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    write(dict(active=True,processIdentity=identity(os.getpid()),url='http://127.0.0.1:'+str(server.server_port),
        htmlSha256=hashlib.sha256(raw).hexdigest(),scope='GET/HEAD one embedded review page only',
        runtimeAccess=False,workspaceFileAccess=False))
    server.serve_forever(poll_interval=.2)

def start():
    if STATE.exists() and read().get('active') and generation_alive(read()['processIdentity']):
        print(json.dumps(dict(url=read()['url'],reused=True)));return
    with (OUT/'preview.stdout.log').open('ab') as out,(OUT/'preview.stderr.log').open('ab') as err:
        child=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'serve'],cwd=str(ROOT),
            stdin=subprocess.DEVNULL,stdout=out,stderr=err,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    deadline=time.monotonic()+10
    while time.monotonic()<deadline:
        if STATE.exists():
            value=read()
            if value.get('active') and value['processIdentity']==identity(child.pid):
                print(json.dumps(dict(url=value['url'],pid=child.pid)));return
        if child.poll() is not None:raise RuntimeError('Read-only preview exited; inspect its logs')
        time.sleep(.1)
    raise TimeoutError('Read-only preview did not become ready')

def stop():
    state=read();expected=state['processIdentity']
    if generation_alive(expected):
        with ProcessHandle(expected['pid'],terminate=True) as process:process.terminate(expected)
    state.update(active=False,exitConfirmed=True);write(state)
    print(json.dumps(dict(stopped=True,exitConfirmed=True)))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('command',choices=['start','serve','stop'])
    command=parser.parse_args().command
    {'start':start,'serve':serve,'stop':stop}[command]()
