"""Launch only the FPV workbench; independent of the AirSim demo launcher."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import msvcrt
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'uav_frontend_workspace' / 'frontend_app'
VITE = APP / 'node_modules' / 'vite' / 'bin' / 'vite.js'
LOGROOT = ROOT / 'fpv_lab' / 'logs'
CLIENT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
BASE = 'http://127.0.0.1:5175'


def request(url):
    with CLIENT.open(url, timeout=4) as response:
        return json.load(response)


def command_line(process_id):
    if not isinstance(process_id, int):
        return ''
    script = f'(Get-CimInstance Win32_Process -Filter "ProcessId={process_id}").CommandLine'
    value = subprocess.run(['powershell.exe', '-NoProfile', '-Command', script],
        capture_output=True, text=True, encoding='utf-8', errors='replace',
        creationflags=subprocess.CREATE_NO_WINDOW)
    return value.stdout.strip()


def port_used(port):
    with socket.socket() as sock:
        sock.settimeout(.5)
        return sock.connect_ex(('127.0.0.1', port)) == 0


def listener_command(port):
    script = f'$p=Get-NetTCPConnection -State Listen -LocalPort {port} -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty OwningProcess; if($p){{(Get-CimInstance Win32_Process -Filter "ProcessId=$p").CommandLine}}'
    value = subprocess.run(['powershell.exe', '-NoProfile', '-Command', script],
        capture_output=True, text=True, encoding='utf-8', errors='replace',
        creationflags=subprocess.CREATE_NO_WINDOW)
    return value.stdout.strip()


def launch(args, cwd, logs, name):
    with (logs / (name + '.stdout.log')).open('wb') as out, (logs / (name + '.stderr.log')).open('wb') as err:
        process = subprocess.Popen(args, cwd=str(cwd), stdin=subprocess.DEVNULL,
            stdout=out, stderr=err, creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
    return process.pid


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--stop', action='store_true')
    args = parser.parse_args()
    LOGROOT.mkdir(exist_ok=True)
    # Keep this handle for the lifetime of the entry point, including stop.
    guard = (LOGROOT / 'launcher.lock').open('a+b')
    guard.seek(0)
    try:
        msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        raise RuntimeError('另一个FPV启动入口正在运行，请等待其完成。')
    latest = LOGROOT / 'launcher.json'
    previous = json.loads(latest.read_text(encoding='utf-8')) if latest.exists() else {}
    if args.stop:
        try:
            listing = request('http://127.0.0.1:8790/api/fpv/runs')
            if any(run['state'] in ('queued', 'running') for run in listing['runs']):
                raise RuntimeError('还有实验运行或排队，请先在网页取消或等待完成，再关闭。')
        except urllib.error.URLError:
            pass
        for key, marker in (('webPid', str(VITE)), ('apiPid', '-m fpv_lab.server')):
            process_id = previous.get(key)
            if process_id and marker.lower() in command_line(process_id).lower():
                subprocess.run(['powershell.exe', '-NoProfile', '-Command', f'Stop-Process -Id {process_id}'],
                    creationflags=subprocess.CREATE_NO_WINDOW, check=True)
                print(f'已关闭本入口启动的 {key}。', flush=True)
        return
    import numpy
    if sys.version_info < (3, 11):
        raise RuntimeError('FPV 独立服务需要 Python 3.11 或以上版本。')
    node = shutil.which('node')
    if not node or not VITE.is_file():
        raise RuntimeError('缺少现有 Node/Vite 依赖，请检查前端安装。')
    logs = LOGROOT / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    logs.mkdir()
    state = {'url': BASE + '/fpv', 'logs': str(logs), 'python': sys.executable, 'numpy': numpy.__version__, 'ready': False}
    def save():
        latest.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
    try:
        print('[1/3] 检查并启动 FPV 实验服务……', flush=True)
        if port_used(8790):
            health = request('http://127.0.0.1:8790/api/fpv/health')
            if health.get('service') != 'fpv-lab' or health.get('version') != '0.1.0':
                raise RuntimeError('8790被其他服务占用，未终止进程。')
            if '-m fpv_lab.server' not in listener_command(8790):
                raise RuntimeError('8790服务的进程来源不能核实，未复用。')
            if previous.get('apiPid') and '-m fpv_lab.server' in command_line(previous['apiPid']):
                state['apiPid'] = previous['apiPid']
        else:
            state['apiPid'] = launch([sys.executable, '-m', 'fpv_lab.server'], ROOT, logs, 'api')
        save()
        print('[2/3] 检查并启动 FPV 网页……', flush=True)
        if port_used(5175):
            if str(VITE).lower() not in listener_command(5175).lower():
                raise RuntimeError('5175被其他网页占用，未终止进程。')
            if previous.get('webPid') and str(VITE).lower() in command_line(previous['webPid']).lower():
                state['webPid'] = previous['webPid']
        else:
            state['webPid'] = launch([node, str(VITE), '--host', '127.0.0.1', '--port', '5175', '--strictPort', '--mode', 'fpv'], APP, logs, 'web')
        save()
        deadline = time.monotonic() + 50
        while True:
            try:
                health = request(BASE + '/api/fpv/health')
                if health.get('service') == 'fpv-lab' and health.get('ready'):
                    with CLIENT.open(BASE + '/fpv', timeout=4) as page:
                        assert page.status == 200
                    break
            except Exception:
                pass
            if time.monotonic() > deadline:
                raise RuntimeError('50秒内未就绪，请查看本次日志。')
            time.sleep(1)
        state['ready'] = True
        save()
        print('[3/3] FPV 工作台已就绪：' + state['url'], flush=True)
        print('选择参数，点击“运行实验”；本入口不启动仿真飞行。', flush=True)
        if not args.no_browser:
            webbrowser.open(state['url'])
    except Exception as exc:
        state['error'] = str(exc)
        save()
        raise


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('FPV 启动未完成：' + str(exc), flush=True)
        print('进度与日志：' + str(LOGROOT / 'launcher.json'), flush=True)
        sys.exit(1)
