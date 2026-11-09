"""Local demonstration launcher. Python 3.8; never starts a flight."""
import argparse
import datetime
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
import hashlib
import copy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from autms_runtime import __version__ as RUNTIME_VERSION
from autms_runtime.idle_upgrade import IdleUpgrade
APP = ROOT / 'uav_frontend_workspace' / 'frontend_app'
PYTHON = Path(r'E:\anaconda\envs\airsim_drl\python.exe')
CONDA = Path(r'E:\anaconda')
SCENE = ROOT / 'A_No_CNN 150K' / 'CityEnviron' / 'WindowsNoEditor' / 'CityEnviron.exe'
VITE = APP / 'node_modules' / 'vite' / 'bin' / 'vite.js'
BASE = 'http://127.0.0.1:5174'
LOGROOT = ROOT / 'demo_logs'
ENV = dict(os.environ)
ENV['PATH'] = str(CONDA / 'Scripts') + os.pathsep + str(CONDA / 'condabin') + os.pathsep + ENV.get('PATH', '')
ENV.update(ASTAR_CONDA_ENV='airsim_drl', RL_CONDA_ENV='airsim_drl', CAMERA_CONDA_ENV='airsim_drl')
ENV['PYTHONIOENCODING']='utf-8'
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def say(message):
    print(message, flush=True)


def occupied(port):
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(('127.0.0.1', port)) == 0


def get_json(route, base=BASE):
    with HTTP.open(base + route, timeout=8) as response:
        return json.load(response)


def run(args, timeout=30, cwd=None):
    result = subprocess.run(args, env=ENV, cwd=str(cwd or APP), capture_output=True,
                            text=True, encoding='utf-8', errors='replace',
                            timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise RuntimeError('命令执行失败：' + result.stderr[-1800:])
    return result.stdout


def our_web_server():
    # Inspect ownership, not merely whether another site returns HTTP 200.
    script = "$p=Get-NetTCPConnection -State Listen -LocalPort 5174 -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty OwningProcess; if($p){(Get-CimInstance Win32_Process -Filter \"ProcessId=$p\").CommandLine}"
    command = run(['powershell.exe', '-NoProfile', '-Command', script]).strip()
    return str(VITE).lower() in command.lower()


def probe_camera():
    code = "import airsim,json,hashlib; c=airsim.MultirotorClient(ip='127.0.0.1',timeout_value=4); assert c.ping(); s=c.getMultirotorState(); r,d=c.simGetImages([airsim.ImageRequest('0',airsim.ImageType.Scene,False,True),airsim.ImageRequest('0',airsim.ImageType.DepthPlanar,True,False)]); assert r.width>0 and len(r.image_data_uint8)>0; cfg=json.dumps(json.loads(c.getSettingsString()),sort_keys=True,separators=(',',':')); print(json.dumps({'rpc':True,'image_width':r.width,'image_height':r.height,'depth_width':d.width,'depth_height':d.height,'landed_state':int(s.landed_state),'effective_settings_sha256':hashlib.sha256(cfg.encode()).hexdigest()}))"
    return json.loads(run([str(PYTHON), '-c', code], timeout=18).strip().splitlines()[-1])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--check-only', action='store_true')
    parser.add_argument('--research', action='store_true', help='启动独立研究运行时与只读研究页面')
    parser.add_argument('--research-rgbd', action='store_true', help='使用独立的640x360 RGB/深度配置，不覆盖全局设置')
    parser.add_argument('--upgrade-idle',action='store_true',help='核对空闲/接地和服务身份后升级研究服务')
    parser.add_argument('--reload-idle',action='store_true',help='通过相同空闲门禁后重载本工作区同版本研究服务')
    parser.add_argument('--environment-evidence',action='store_true',help='服务就绪后记录只读部署与碰撞体素证据（不飞行）')
    parser.add_argument('--contact-evidence',action='store_true',help='使用当前场景的环境记录细化基地接触诊断（不飞行）')
    parser.add_argument('--vehicle-envelope',action='store_true',help='只读核对当前机身/旋翼组件并保存包络候选（不飞行）')
    args = parser.parse_args()
    if args.reload_idle:
        if not args.research or args.check_only:
            parser.error('--reload-idle requires --research and cannot be combined with --check-only')
        args.upgrade_idle=True
    if args.research_rgbd and not args.research:
        parser.error('--research-rgbd requires --research')
    if args.upgrade_idle and (not args.research or args.check_only):
        parser.error('--upgrade-idle requires --research and cannot be combined with --check-only')
    if args.environment_evidence and (not args.research or args.check_only):
        parser.error('--environment-evidence requires --research and cannot be combined with --check-only')
    if args.contact_evidence and (not args.research or args.check_only):
        parser.error('--contact-evidence requires --research and cannot be combined with --check-only')
    if args.vehicle_envelope and (not args.research or args.check_only):
        parser.error('--vehicle-envelope requires --research and cannot be combined with --check-only')
    LOGROOT.mkdir(exist_ok=True)
    lock = open(str(LOGROOT / 'launcher.lock'), 'a+b')
    lock.seek(0)
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        raise RuntimeError('另一个启动入口正在检查环境，请等待它完成，不要重复启动。')

    stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    logs = LOGROOT / stamp
    logs.mkdir()
    state = {'time': stamp, 'url': BASE + ('/research' if args.research else '/legacy-demo/control'),
             'research_mode': args.research, 'logs': str(logs), 'ready': False}
    def save():
        data = json.dumps(state, ensure_ascii=False, indent=2)
        (logs / 'status.json').write_text(data, encoding='utf-8')
        (LOGROOT / 'latest.json').write_text(data, encoding='utf-8')
    save()
    try:
        say('[1/4] 检查 Node、AirSim Python、场景和本地配置……')
        node = shutil.which('node')
        if not node:
            raise RuntimeError('找不到 Node.js，请检查本机安装。')
        for item in (PYTHON, SCENE, VITE, CONDA / 'Scripts' / 'conda.exe'):
            if not item.is_file():
                raise RuntimeError('缺少文件：' + str(item))
        run([str(PYTHON), '-c', 'import airsim,cv2,numpy; print("dependencies OK")'])
        settings = Path.home() / 'Documents' / 'AirSim' / 'settings.json'
        config = json.loads(settings.read_text(encoding='utf-8-sig'))
        if config.get('SimMode') != 'Multirotor' or config.get('ApiServerPort', 41451) != 41451:
            raise RuntimeError('当前 AirSim 设置不是本演示所需的 Multirotor / 41451；未覆盖原设置。')
        dotenv = APP / '.env.local'
        values = {}
        if dotenv.exists():
            for line in dotenv.read_text(encoding='utf-8-sig').splitlines():
                if '=' in line and not line.lstrip().startswith('#'):
                    key, value = line.split('=', 1)
                    values[key.strip()] = value.strip().strip('\"').strip("'")
        for key in ('ASTAR_CONDA_ENV', 'RL_CONDA_ENV', 'CAMERA_CONDA_ENV'):
            if values.get(key) and values[key] != 'airsim_drl':
                raise RuntimeError('.env.local 的 ' + key + ' 与已验证的 airsim_drl 环境不一致；未覆盖配置。')
        state['llm_configured'] = all(values.get(k) for k in ('TEXT_LLM_API_KEY', 'TEXT_LLM_BASE_URL', 'TEXT_LLM_MODEL_PARSE'))
        say('LLM：' + ('已检测到配置（在线可用性以网页实际解析为准）。' if state['llm_configured'] else '配置不完整；自然语言在线解析可能不可用。'))
        research_python = Path(os.environ.get('AUTMS_RESEARCH_PYTHON', str(Path.home() / 'AppData/Local/Programs/Python/Python311/python.exe')))
        upgrade=None
        if args.research:
            if not research_python.is_file():
                raise RuntimeError('找不到独立 Python 3.11；可用 AUTMS_RESEARCH_PYTHON 指定路径。')
            version = json.loads(run([str(research_python), '-c', 'import sys,json; print(json.dumps(list(sys.version_info[:2])))']))
            if version != [3, 11]:
                raise RuntimeError('研究运行时需要 Python 3.11，不使用旧 AirSim 环境。')
        if args.check_only:
            state['preflight_ok'] = True
            save()
            say('预检查通过，未启动网页或仿真。')
            return

        scene_settings = None
        if args.research_rgbd:
            profile = copy.deepcopy(config)
            capture_settings = profile.setdefault('CameraDefaults', {}).setdefault('CaptureSettings', [])
            for image_type in (0, 1):
                item = next((entry for entry in capture_settings if entry.get('ImageType') == image_type), None)
                if item is None:
                    item = {'ImageType': image_type}
                    capture_settings.append(item)
                item.update(Width=640, Height=360, FOV_Degrees=90, MotionBlurAmount=0)
            profiles = ROOT / 'research/mainline_20261020/sensor_profiles'
            profiles.mkdir(exist_ok=True)
            # This packaged CityEnviron predates the -settings= command-line option.
            # AirSim also searches the launch working directory for settings.json.
            profiles = profiles / 'rgbd640'
            profiles.mkdir(exist_ok=True)
            scene_settings = profiles / 'settings.json'
            scene_settings.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding='utf-8')
            state['sensor_profile'] = str(scene_settings)
            state['global_settings_sha256'] = hashlib.sha256(settings.read_bytes()).hexdigest()
            state['sensor_profile_sha256'] = hashlib.sha256(scene_settings.read_bytes()).hexdigest()
            state['sensor_profile_effective_sha256'] = hashlib.sha256(
                json.dumps(profile, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            state['sensor_profile_transport'] = 'isolated_launch_directory'
            save()

        if args.research:
            if args.upgrade_idle:
                def probe_idle():
                    code="import airsim,json; c=airsim.MultirotorClient(timeout_value=4); s=c.getMultirotorState(); v=s.kinematics_estimated.linear_velocity; print(json.dumps(int(s.landed_state)==0 and not c.isApiControlEnabled() and v.x_val**2+v.y_val**2+v.z_val**2<0.01))"
                    return json.loads(run([str(PYTHON),'-c',code]).strip().splitlines()[-1])
                def barrier_ready():
                    return not occupied(5174) or (our_web_server() and get_json('/api/runtime/bridge').get('maintenance') is True)
                upgrade=IdleUpgrade(ROOT,RUNTIME_VERSION,dict(runtime=research_python,executor=PYTHON),
                    logs/'upgrade.json',probe=probe_idle,barrier=barrier_ready,reload_same_version=args.reload_idle)
                upgrade.prepare()
                state['upgrade_job']=upgrade.state['jobId']
                save()
            ENV['AUTMS_RESEARCH_MODE'] = '1'
            executor_base='http://127.0.0.1:5182'
            if occupied(5182):
                execution=get_json('/api/executor/health',executor_base)
                if execution.get('service')!='autms-executor' or Path(execution.get('workspace','')).resolve()!=ROOT:
                    raise RuntimeError('5182 被其他执行服务占用。')
                if execution.get('version')!=RUNTIME_VERSION:
                    raise RuntimeError('执行服务版本与代码不一致；请先在确认空闲/已降落后重启该服务。')
                state['executor_reused']=True
            else:
                with open(str(logs/'executor.stdout.log'),'wb') as out,open(str(logs/'executor.stderr.log'),'wb') as err:
                    execution_process=subprocess.Popen([str(PYTHON),'-m','autms_runtime.executor_server','--workspace',str(ROOT)],
                        cwd=str(ROOT),env=ENV,stdin=subprocess.DEVNULL,stdout=out,stderr=err,
                        creationflags=subprocess.CREATE_NO_WINDOW|subprocess.CREATE_NEW_PROCESS_GROUP)
                state['executor_pid']=execution_process.pid
                save()
                deadline=time.monotonic()+20
                while True:
                    try:
                        execution=get_json('/api/executor/health',executor_base)
                        if execution.get('service')=='autms-executor':
                            break
                    except Exception:
                        pass
                    if time.monotonic()>deadline:
                        raise RuntimeError('执行服务未就绪，请查看 executor.stderr.log；可能有旧脚本持有控制锁。')
                    time.sleep(.5)
            perception_python=ROOT/'.venv-perception/Scripts/python.exe'
            if perception_python.is_file():
                perception_base='http://127.0.0.1:5181'
                if occupied(5181):
                    vision_health=get_json('/api/perception/health',perception_base)
                    if vision_health.get('service')!='autms-perception' or Path(vision_health.get('workspace','')).resolve()!=ROOT:
                        raise RuntimeError('5181 被其他服务占用，未结束任何进程。')
                    state['perception_reused']=True
                else:
                    with open(str(logs/'perception.stdout.log'),'wb') as out,open(str(logs/'perception.stderr.log'),'wb') as err:
                        vision=subprocess.Popen([str(perception_python),'-m','autms_runtime.perception_server','--workspace',str(ROOT)],
                            cwd=str(ROOT),env=ENV,stdin=subprocess.DEVNULL,stdout=out,stderr=err,
                            creationflags=subprocess.CREATE_NO_WINDOW|subprocess.CREATE_NEW_PROCESS_GROUP)
                    state['perception_pid']=vision.pid
                    save()
                    deadline=time.monotonic()+20
                    while True:
                        try:
                            vision_health=get_json('/api/perception/health',perception_base)
                            if vision_health.get('service')=='autms-perception':
                                break
                        except Exception:
                            pass
                        if time.monotonic()>deadline:
                            raise RuntimeError('感知服务未就绪，请查看 perception.stderr.log。')
                        time.sleep(.5)
            runtime_base = 'http://127.0.0.1:5180'
            if occupied(5180):
                health = get_json('/api/runtime/health', runtime_base)
                if health.get('service') != 'autms-research-runtime' or Path(health.get('workspace', '')).resolve() != ROOT:
                    raise RuntimeError('5180 被其他运行服务占用，未结束任何进程。')
                if health.get('version')!=RUNTIME_VERSION:
                    raise RuntimeError('任务运行时版本与代码不一致，请先在空闲时重启对应服务。')
                state['runtime_reused'] = True
            else:
                with open(str(logs / 'runtime.stdout.log'), 'wb') as out, open(str(logs / 'runtime.stderr.log'), 'wb') as err:
                    runtime = subprocess.Popen([str(research_python), '-m', 'autms_runtime.server', '--workspace', str(ROOT)],
                        cwd=str(ROOT), env=ENV, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
                state['runtime_pid'] = runtime.pid
                save()
                deadline = time.monotonic() + 20
                while True:
                    try:
                        health = get_json('/api/runtime/health', runtime_base)
                        if health.get('service') == 'autms-research-runtime':
                            break
                    except Exception:
                        pass
                    if time.monotonic() > deadline:
                        raise RuntimeError('独立运行时未就绪，请查看 runtime.stderr.log。')
                    time.sleep(.5)
            state['runtime_instance'] = health['instanceId']

        say('[2/4] 启动 / 复用网页及 BFF 后端……')
        if occupied(5174):
            if not our_web_server():
                raise RuntimeError('5174 端口被其他程序占用；未终止任何进程。')
            state['web_reused'] = True
        else:
            output = run([node, str(APP / 'scripts' / 'generate-local-demo-snapshot.mjs')], timeout=60)
            (logs / 'snapshot.log').write_text(output, encoding='utf-8')
            with open(str(logs / 'web.stdout.log'), 'wb') as out, open(str(logs / 'web.stderr.log'), 'wb') as err:
                web = subprocess.Popen([node, str(VITE), '--host', '127.0.0.1', '--port', '5174', '--strictPort'],
                    cwd=str(APP), env=ENV, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                    creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
            state['web_pid'] = web.pid
            save()
        deadline = time.monotonic() + 60
        while True:
            try:
                status = get_json('/api/demo/astar/status')
                if not isinstance(status, dict):
                    raise RuntimeError('BFF 返回格式异常')
                break
            except Exception:
                if time.monotonic() > deadline:
                    raise RuntimeError('网页/BFF 60 秒内未就绪，请查看 web.stderr.log。')
                time.sleep(2)
        get_json('/api/m1/library')
        bridge = get_json('/api/runtime/bridge')
        if bridge.get('researchMode') != args.research:
            raise RuntimeError('网页已按另一种模式运行；请结束该网页服务后使用对应启动入口。场景无需重启。')
        if args.research:
            get_json('/api/runtime/health')

        say('[3/4] 启动 / 复用 AirSim 城市场景（不自动起飞）……')
        if args.upgrade_idle and not occupied(41451):
            raise RuntimeError('升级期间 AirSim 接口丢失，保留维护状态；不会重新打开或重置场景。')
        if not occupied(41451):
            existing = run(['powershell.exe', '-NoProfile', '-Command', "Get-Process CityEnviron,CityEnviron-Win64-Shipping -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id; exit 0"]).strip()
            if existing:
                say('检测到城市场景进程，等待其接口，不重复打开。')
            else:
                scene_args = [str(SCENE), '-windowed', '-ResX=1280', '-ResY=720']
                if scene_settings:
                    scene_args.append('-settings=' + str(scene_settings))
                scene = subprocess.Popen(scene_args,
                    cwd=str(scene_settings.parent if scene_settings else SCENE.parent), stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
                state['scene_launcher_pid'] = scene.pid
                save()
        deadline = time.monotonic() + 150
        while True:
            try:
                state['camera_probe'] = probe_camera()
                break
            except Exception:
                if time.monotonic() > deadline:
                    raise RuntimeError('AirSim 的 RPC/相机未就绪。检查场景窗口或错误弹窗；未自动重启场景。')
                say('等待场景加载及相机接口……')
                time.sleep(3)
        if args.research_rgbd:
            probe = state['camera_probe']
            if ((probe['image_width'],probe['image_height'],probe['depth_width'],probe['depth_height']) != (640,360,640,360)
                    or probe['effective_settings_sha256'] != state['sensor_profile_effective_sha256']):
                raise RuntimeError('当前场景未采用研究 RGBD 配置；实际配置和图像尺寸已记入日志。未自动关闭场景或覆盖全局设置。')
        if scene_settings and hashlib.sha256(settings.read_bytes()).hexdigest() != state['global_settings_sha256']:
            raise RuntimeError('全局 AirSim 设置在启动期间发生变化，请先核查。')
        if upgrade:
            upgrade.finish()
            state['upgrade_complete']=True
            save()
        if args.environment_evidence:
            say('正在记录部署指纹与局部碰撞体素，不执行飞行或模型推理……')
            evidence=json.loads(run([str(PYTHON),'-m','autms_runtime.environment_probe','--workspace',str(ROOT)],timeout=95,cwd=ROOT))
            state['environment_evidence']=dict(id=evidence['id'],artifactSha256=evidence['artifactSha256'])
            save()
        if args.contact_evidence:
            say('正在细化基地接触与空中后段诊断，不执行飞行……')
            contact=json.loads(run([str(PYTHON),'-m','autms_runtime.contact_probe','--workspace',str(ROOT)],timeout=60,cwd=ROOT))
            state['contact_evidence']=dict(id=contact['id'],artifactSha256=contact['artifactSha256'])
            save()
        if args.vehicle_envelope:
            say('正在只读核对机身、旋翼运行组件与连续旋转包络，不执行飞行……')
            envelope=json.loads(run([str(PYTHON),'-m','autms_runtime.vehicle_envelope_probe','--workspace',str(ROOT)],timeout=140,cwd=ROOT))
            state['vehicle_envelope']=dict(id=envelope['id'],artifactSha256=envelope['artifactSha256'])
            save()
        say('[4/4] 网页、任务接口、视觉图库、AirSim RPC 和真实相机取图均已就绪。')
        state['ready'] = True
        save()
        if not args.no_browser:
            webbrowser.open(state['url'])
        say('任务页：' + state['url'])
        say('研究模式：生成任务后点击“开始只读采集”，不会自动飞行。' if args.research else '建议演示：选择 A*，输入“前往施工路口”，解析后点击开始任务。')
        say('本次只验证启动链路，没有自动执行飞行或调用付费模型。')
        say('日志：' + str(logs))
    except Exception as exc:
        state['error'] = str(exc)
        save()
        raise
    finally:
        lock.close()


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        say('启动未完成：' + str(exc))
        say('日志与进度保存在：' + str(LOGROOT / 'latest.json'))
        sys.exit(1)
