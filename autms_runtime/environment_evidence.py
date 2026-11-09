"""Immutable environment diagnostics, separate from mission and clearance state."""
import copy
import hashlib
import json
from pathlib import Path
import re

from .process_identity import generation_alive

SCOPE='current_simulator_diagnostic_only'

def evidence_root(workspace):
    return Path(workspace).resolve()/'research/mainline_20261020/assets/environment_evidence'

def file_digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def summarize(deployment,probe,process_bound):
    candidates=probe['candidates']
    registration=probe['registration']['state']
    blocked=any(c['status']=='blocked' for c in candidates)
    gates=[
        dict(id='deployment_inventory',label='部署清单内容指纹',state='recorded' if deployment['complete'] else 'unknown',
             reason='已按打包清单核对内容；不代表实际加载地图或碰撞资产审核' if deployment['complete'] else '清单存在缺失、路径或资源预算问题，完整覆盖未确认'),
        dict(id='scene_process',label='场景进程对应',state='verified' if process_bound else 'unknown',
             reason='RPC 监听进程及创建代际与部署执行文件一致' if process_bound else '未确认实际 RPC 进程与部署入口对应'),
        dict(id='frame_registration',label='全局与车辆坐标对应',state='verified' if registration=='verified' else 'unknown',
             reason='同名唯一车辆 Actor 与默认/具名车辆位姿成对核验' if registration=='verified' else '没有充分依据把全局体素映射为车辆局部坐标'),
        dict(id='collision_snapshot',label='候选体积碰撞诊断',state='blocked' if blocked else 'recorded',
             reason='候选体积与 ECC_Pawn 简单碰撞相交，可能包含无人机自身或动态物体' if blocked else '仅记录有限区域的碰撞快照，不授予通行许可'),
    ]
    for key,label,reason in [
        ('ground_reference','基地地面参考','接地机体位置不等于地面平面，接触阶段尚未单独建模'),
        ('collision_envelope','机体与旋翼包络','仍使用待审核的尺寸假设，通用物理参数不能认证部署碰撞体'),
        ('localization_bounds','定位误差界限','静止样本不证明运动过程的误差上界'),
        ('camera_calibration','相机标定','相机指向读回不替代完整内外参和时间标定'),
        ('corridor_review','完整走廊审核','体素分辨率、碰撞通道、动态物体和起降接触需要独立审核')]:
        gates.append(dict(id=key,label=label,state='unknown',reason=reason))
    return dict(deploymentComplete=deployment['complete'],deploymentFileCount=len(deployment['files']),
        deploymentBytesHashed=deployment['totalBytesHashed'],frameRegistrationState=registration,
        voxelCellCount=probe['gridSummary']['cellCount'],occupiedCellCount=probe['gridSummary']['occupiedCellCount'],
        candidates=copy.deepcopy(candidates),gates=gates)

def publish(workspace,dossier):
    root=evidence_root(workspace)
    identifier=dossier['id']
    if not re.fullmatch(r'environment-[a-f0-9]{32}',identifier): raise ValueError('Invalid environment evidence ID')
    folder=(root/identifier).resolve();folder.relative_to(root.resolve())
    path=folder/'dossier.json'
    if path.exists(): raise ValueError('Environment evidence is immutable')
    raw=json.dumps(dossier,ensure_ascii=False,indent=2,allow_nan=False).encode('utf-8')
    if len(raw)>32*1024*1024: raise ValueError('Environment dossier exceeds bound')
    path.write_bytes(raw)
    record=dict(id=identifier,recordedAt=dossier['recordedAt'],artifactSha256=hashlib.sha256(raw).hexdigest(),
        summary=dossier['summary'],scope=SCOPE,executionEligible=False)
    temporary=root/('latest.'+identifier+'.tmp')
    temporary.write_text(json.dumps(record,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    temporary.replace(root/'latest.json')
    return record

def latest(workspace):
    root=evidence_root(workspace).resolve()
    index=root/'latest.json'
    if not index.exists(): return dict(evidence=None)
    if index.stat().st_size>128*1024: raise ValueError('Environment index too large')
    index.resolve().relative_to(root)
    record=json.loads(index.read_text(encoding='utf-8'))
    if record.get('scope')!=SCOPE or record.get('executionEligible') is not False:
        raise ValueError('Environment index scope mismatch')
    identifier=record.get('id')
    if not isinstance(identifier,str) or not re.fullmatch(r'environment-[a-f0-9]{32}',identifier):
        raise ValueError('Invalid environment evidence ID')
    folder=(root/identifier).resolve();folder.relative_to(root)
    path=(folder/'dossier.json').resolve();path.relative_to(folder)
    if path.stat().st_size>32*1024*1024: raise ValueError('Environment dossier too large')
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=record.get('artifactSha256'): raise ValueError('Environment dossier hash mismatch')
    dossier=json.loads(raw)
    if (dossier.get('id')!=identifier or dossier.get('scope')!=SCOPE or dossier.get('executionEligible') is not False or
        dossier.get('summary')!=record.get('summary') or dossier.get('recordedAt')!=record.get('recordedAt')):
        raise ValueError('Environment identity/summary mismatch')
    for item in dossier['artifacts']:
        artifact=(folder/item['file']).resolve();artifact.relative_to(folder)
        if artifact.stat().st_size>32*1024*1024 or file_digest(artifact)!=item['sha256']:
            raise ValueError('Environment source artifact hash mismatch')
    identity=dossier.get('sceneProcessIdentity')
    try: live=bool(identity and generation_alive(identity))
    except (OSError,ValueError,KeyError): live=False
    return dict(evidence=dict(record,currentProcessAssociation='same_process_generation' if live else 'historical_or_unknown'))
