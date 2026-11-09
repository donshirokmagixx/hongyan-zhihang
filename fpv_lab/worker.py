"""One experiment per process; cancellation is cooperative and process bounded."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

from .artifacts import atomic_json, write_result


def execute(directory: Path) -> None:
    config = json.loads((directory / 'config.json').read_text(encoding='utf-8'))
    def cancelled() -> bool:
        return (directory / 'cancel.requested').exists()
    last_update = [0.0]
    def progress(value: float) -> None:
        now = time.monotonic()
        if now - last_update[0] > 0.15 or value >= 1:
            atomic_json(directory / 'progress.json', {'progress': value})
            last_update[0] = now
    if cancelled():
        raise InterruptedError('实验已取消')
    if config.get('kind') == 'trajectory_evaluation':
        from .trajectory import parse_trajectory, evaluate_trajectories
        payload = json.loads((directory / 'input.json').read_text(encoding='utf-8'))
        reference = parse_trajectory(payload['referenceText'])
        estimate = parse_trajectory(payload['estimateText'])
        result = evaluate_trajectories(reference, estimate, max_diff_s=config['maxDiffS'],
                                       alignment=config['alignment'], threshold_m=config['failureThresholdM'])
        result.setdefault('engineVersion', '0.1.0')
        result.setdefault('sourceKind', 'imported_trajectory')
        result.setdefault('sourceLabel', '用户导入参考与估计轨迹，来源需按原数据核实')
        result.setdefault('limitations', [])
        progress(1.0)
    else:
        from .engine import evaluate
        result = evaluate(config, cancel_check=cancelled, progress_callback=progress)
    if cancelled():
        raise InterruptedError('实验已取消')
    write_result(directory, config, result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    execute(args.directory)
