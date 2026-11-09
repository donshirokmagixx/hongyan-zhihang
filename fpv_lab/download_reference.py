"""Re-fetch the two small official reference files from a pinned upstream commit.

No sensor recordings, algorithm estimates or training weights are downloaded.
Run: python -m fpv_lab.download_reference
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import urllib.request

from .trajectory import parse_trajectory, trajectory_overview

COMMIT = '69488123ed9362dd44b6f28e7f4680abbff1442b'
DATA_ROOT = Path(__file__).resolve().parent / 'data' / 'uzh_fpv'
SOURCES = (
    ('indoor_forward_5_reference.tum', 'ov_data/uzhfpv_indoor/indoor_forward_5_snapdragon_with_gt.txt', 'UZH-FPV Indoor Forward 5 · 官方可用参考区间'),
    ('outdoor_forward_5_reference.tum', 'ov_data/uzhfpv_outdoor/outdoor_forward_5_snapdragon_with_gt.txt', 'UZH-FPV Outdoor Forward 5 · 官方可用参考区间'),
)


def build_manifest():
    records = []
    for filename, relative, label in SOURCES:
        path = DATA_ROOT / filename
        if not path.is_file():
            continue
        content = path.read_bytes()
        rows = parse_trajectory(content.decode('utf-8-sig'))
        records.append({
            'id': filename.removesuffix('_reference.tum'), 'name': label,
            'file': filename, 'sourceKind': 'public_reference_only', 'hasEstimate': False,
            'url': f'https://raw.githubusercontent.com/rpng/open_vins/{COMMIT}/{relative}',
            'upstreamCommit': COMMIT, 'sha256': hashlib.sha256(content).hexdigest(), 'bytes': len(content),
            'license': 'UZH-FPV: CC BY-NC-SA 3.0; upstream OpenVINS repository: GPL-3.0',
            'homepage': 'https://fpv.ifi.uzh.ch/', 'documentation': 'https://docs.openvins.com/gs-datasets.html',
            'coordinateFrame': 'source_as_published; matching frame/body origin required for evaluation',
            'timeUnit': 'seconds; preserve original clock, do not independently zero estimate timestamps',
            'notes': ['只有参考轨迹，没有本地或作者现成算法估计，不能计算算法精度。',
                      '文件覆盖的是公开有效参考区间，不代表整段相机录制长度。',
                      'UZH-FPV姿态真值存在已知限制，本平台仅支持位置ATE诊断。'],
            **trajectory_overview(rows),
        })
    manifest = {'dataset': 'UZH-FPV reference trajectories', 'retrievedOn': '2026-10-27',
                'sourceKind': 'public_reference_only', 'records': records}
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    (DATA_ROOT / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return manifest


def main():
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    for filename, relative, _ in SOURCES:
        target = DATA_ROOT / filename
        if target.exists():
            print('Preserving existing reference:', filename)
            continue
        url = f'https://raw.githubusercontent.com/rpng/open_vins/{COMMIT}/{relative}'
        with urllib.request.urlopen(url, timeout=30) as response:
            payload = response.read(4 * 1024 * 1024 + 1)
        if len(payload) > 4 * 1024 * 1024:
            raise RuntimeError('Reference exceeds download limit')
        parse_trajectory(payload.decode('utf-8-sig'))
        target.write_bytes(payload)
        print('Saved reference:', filename, len(payload), 'bytes')
    print('Reference records:', len(build_manifest()['records']))


if __name__ == '__main__':
    main()
