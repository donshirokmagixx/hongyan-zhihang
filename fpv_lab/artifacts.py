"""Versioned artifacts for local, reproducible FPV experiments."""
from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path
import platform
import zipfile


def atomic_json(path: Path, data: dict) -> None:
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    temporary.replace(path)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_result(directory: Path, config: dict, result: dict) -> None:
    atomic_json(directory / 'result.json', result)
    with (directory / 'samples.csv').open('w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['t_s', 'ref_x_m', 'ref_y_m', 'ref_z_m', 'est_x_m', 'est_y_m', 'est_z_m',
                         'error_m', 'speed_mps', 'measurement_age_ms', 'observed'])
        for sample in result['samples']:
            writer.writerow([sample['t'], *sample['reference'], *sample['estimate'], sample['errorM'],
                             sample.get('speedMps'), sample.get('measurementAgeMs'), sample.get('observed')])
    atomic_json(directory / 'metrics.json', result['metrics'])
    atomic_json(directory / 'failure_windows.json', {'windows': result['failureWindows']})
    lines = ['# FPV 实验报告', '', f"运行编号：{directory.name}", '',
             f"数据来源：{result.get('sourceLabel', result['sourceKind'])}", '',
             f"引擎版本：{result['engineVersion']}", '', '## 配置', '',
             '```json', json.dumps(config, ensure_ascii=False, indent=2), '```', '',
             '## 评价指标' + ('（关联样本）' if result['sourceKind'] == 'imported_trajectory' else '（完整合成序列）'), '', '| 指标 | 值 |', '|---|---|']
    labels = {'rmseM': '位置 RMSE（m）', 'p95ErrorM': 'P95 位置误差（m）', 'maxErrorM': '最大位置误差（m）',
              'failureDurationS': '误差超阈值时长（s）', 'failureRate': '超阈值比例', 'recoveryTimeS': '恢复时间（s）',
              'meanComputeMs': '平均估计步骤耗时（ms）', 'p95ComputeMs': 'P95 估计步骤耗时（ms）',
              'measurementCount': '位置观测数量', 'droppedCount': '丢失位置观测数量', 'trajectoryLengthM': '参考轨迹长度（m）'}
    for key, value in result['metrics'].items():
        rendered = '未提供/不适用' if value is None else (f'{value:.6g}' if isinstance(value, float) else str(value))
        lines.append(f'| {labels.get(key, key)} | {rendered} |')
    if result.get('association'):
        association = result['association']
        lines += ['', '## 关联与评价范围', '',
                  '指标只覆盖成功关联的参考与估计点；缺口不视为正确跟踪。', '',
                  '```json', json.dumps(association, ensure_ascii=False, indent=2), '```']
    lines += ['', '## 失败区间', '', '失败按误差阈值标记，不能据此自动确认物理原因。', '']
    for window in result['failureWindows']:
        lines.append(f"- {window['startS']:.3f}–{window['endS']:.3f} s；峰值 {window['peakErrorM']:.3f} m。")
    if not result['failureWindows']:
        lines.append('本次没有位置误差超阈值区间。')
    lines += ['', '## 范围与解释', ''] + ['- ' + item for item in result.get('limitations', [])]
    lines += ['', '计算耗时是本机墙钟测量，不是机载设备实时性能。',
              '同条件比较需核对观测摘要和评价配置；一次结果不代表稳定提升。', '',
              '## 复现', '', '在项目根目录运行：', '', '```text',
              f'python -m fpv_lab.reproduce "{directory / "config.json"}" --output fpv_reproduced',
              '```', '', '原始配置、完整样本和各文件 SHA256 随 ZIP 提供。']
    (directory / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    code_files = [p for p in Path(__file__).parent.glob('*.py') if p.is_file()]
    manifest = {'schemaVersion': 1, 'engineVersion': result['engineVersion'],
                'sourceKind': result['sourceKind'], 'observationDigest': result.get('observationDigest'),
                'pythonVersion': platform.python_version(),
                'coordinateFrame': ('source-defined; position in meters, timestamps in seconds; transform in result.association'
                                    if result['sourceKind'] == 'imported_trajectory' else 'local right-handed, z up; SI'),
                'codeHashes': {p.name: digest(p) for p in sorted(code_files)},
                'files': {p.name: digest(p) for p in sorted(directory.iterdir())
                          if p.is_file() and p.name in {'config.json', 'input.json', 'result.json', 'samples.csv',
                                                       'metrics.json', 'failure_windows.json', 'report.md'}}}
    try:
        import numpy
        manifest['numpyVersion'] = numpy.__version__
    except ImportError:
        pass
    atomic_json(directory / 'manifest.json', manifest)


def export_zip(directory: Path) -> bytes:
    manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
    names = list(manifest['files'])
    for name in names:
        if Path(name).name != name or digest(directory / name) != manifest['files'][name]:
            raise ValueError('实验工件校验失败，无法导出：' + name)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name in names + ['manifest.json']:
            archive.write(directory / name, arcname=directory.name + '/' + name)
    return buffer.getvalue()
