"""Import and independently evaluate position trajectories, never run a VIO algorithm.

Rows use {"t": seconds, "position": [x, y, z]} in the source's metric frame.
No quaternion, scale, camera-body extrinsic or gravity assumptions are made.
"""
from __future__ import annotations

import bisect
import csv
import hashlib
import io
import json
import math
from typing import Iterable

import numpy as np

MAX_ROWS = 100_000
MAX_TEXT_BYTES = 12 * 1024 * 1024


def _finite(value, label):
    if isinstance(value, bool):
        raise ValueError(label + " must be a finite number")
    try:
        number = float(value)
    except (ValueError, TypeError):
        raise ValueError(label + " must be a finite number") from None
    if not math.isfinite(number):
        raise ValueError(label + " must be a finite number")
    return number


def validate_rows(rows: Iterable[dict]) -> list[dict]:
    validated = []
    for i, row in enumerate(rows):
        if i >= MAX_ROWS:
            raise ValueError("trajectory exceeds 100000 rows")
        if not isinstance(row, dict) or "t" not in row:
            raise ValueError("rows require t and position")
        position = row.get("position")
        if not isinstance(position, (list, tuple)) or len(position) != 3:
            raise ValueError("position must contain exactly three coordinates")
        timestamp = _finite(row["t"], "timestamp")
        if validated and timestamp <= validated[-1]["t"]:
            raise ValueError("timestamps must be strictly increasing; duplicates are rejected")
        validated.append({"t": timestamp, "position": [_finite(x, "position") for x in position]})
    if len(validated) < 2:
        raise ValueError("trajectory requires at least two samples")
    return validated


def parse_trajectory(text: str) -> list[dict]:
    """Accept TUM text (t x y z [qx qy qz qw]) or a named CSV.

    CSV headers: t/timestamp/timestamp_s plus x/y/z, tx/ty/tz or px/py/pz.
    timestamp_ns explicitly converts nanoseconds. No magnitude-based guessing.
    """
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_TEXT_BYTES:
        raise ValueError("trajectory text is missing or larger than 12 MiB")
    lines = [line.strip() for line in text.lstrip("\ufeff").splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    if not lines:
        raise ValueError("trajectory has no data rows")
    output = []
    if "," in lines[0]:
        reader = csv.DictReader(io.StringIO("\n".join(lines)))
        fields = [str(x).strip().lower() for x in (reader.fieldnames or [])]
        reader.fieldnames = fields
        time_key = next((key for key in ("t", "timestamp", "timestamp_s", "timestamp_ns") if key in fields), None)
        position_keys = next((keys for keys in (("x", "y", "z"), ("tx", "ty", "tz"), ("px", "py", "pz"))
                              if all(key in fields for key in keys)), None)
        if not time_key or not position_keys:
            raise ValueError("CSV requires named timestamp and x/y/z columns")
        for i, row in enumerate(reader):
            if i >= MAX_ROWS:
                raise ValueError("trajectory exceeds 100000 rows")
            timestamp = _finite(row.get(time_key), "timestamp")
            if time_key == "timestamp_ns":
                timestamp /= 1e9
            output.append({"t": timestamp, "position": [row.get(key) for key in position_keys]})
    else:
        if len(lines) > MAX_ROWS:
            raise ValueError("trajectory exceeds 100000 rows")
        for line in lines:
            fields = line.split()
            if len(fields) < 4:
                raise ValueError("TUM rows require timestamp x y z")
            output.append({"t": fields[0], "position": fields[1:4]})
    return validate_rows(output)


def trajectory_overview(rows: Iterable[dict]) -> dict:
    rows = validate_rows(rows)
    points = np.asarray([row["position"] for row in rows], dtype=float)
    times = np.asarray([row["t"] for row in rows], dtype=float)
    steps = np.linalg.norm(np.diff(points, axis=0), axis=1)
    return {
        "sampleCount": len(rows), "durationS": float(times[-1] - times[0]),
        "startTimestampS": float(times[0]), "endTimestampS": float(times[-1]),
        "trajectoryLengthM": float(steps.sum()),
        "medianSampleIntervalS": float(np.median(np.diff(times))),
        "positionBoundsM": {"min": points.min(axis=0).tolist(), "max": points.max(axis=0).tolist()},
    }


def _associate(reference, estimate, max_diff_s):
    # Global nearest-pair selection with one-to-one timestamps. Reference gaps
    # are not filled and no interpolation/extrapolation invents missing poses.
    ref_times = [row["t"] for row in reference]
    candidates = []
    for ei, row in enumerate(estimate):
        insertion = bisect.bisect_left(ref_times, row["t"])
        for ri in (insertion - 1, insertion):
            if 0 <= ri < len(reference):
                difference = abs(ref_times[ri] - row["t"])
                if difference <= max_diff_s:
                    candidates.append((difference, ei, ri))
    used_ref, used_est, pairs = set(), set(), []
    for difference, ei, ri in sorted(candidates):
        if ri not in used_ref and ei not in used_est:
            used_ref.add(ri)
            used_est.add(ei)
            pairs.append((ei, ri, difference))
    return sorted(pairs)


def evaluate_trajectories(reference_rows, estimate_rows, *, max_diff_s=0.02,
                          alignment="none", threshold_m=1.0, max_gap_s=0.2):
    """Position-only ATE diagnostic over explicitly associated samples.

    alignment='se3' computes one proper rigid transform (no scale), offline.
    Imported files cannot provide runtime or actual sensor loss statistics.
    """
    reference = validate_rows(reference_rows)
    estimate = validate_rows(estimate_rows)
    for value, name in ((max_diff_s, "max_diff_s"), (threshold_m, "threshold_m"), (max_gap_s, "max_gap_s")):
        if _finite(value, name) <= 0:
            raise ValueError(name + " must be positive")
    max_diff_s, threshold_m, max_gap_s = float(max_diff_s), float(threshold_m), float(max_gap_s)
    if alignment not in ("none", "se3"):
        raise ValueError("alignment must be none or se3")
    pairs = _associate(reference, estimate, float(max_diff_s))
    if len(pairs) < 2:
        raise ValueError("fewer than two timestamp associations within tolerance; check units and clock domains")
    reference_positions = np.array([reference[ri]["position"] for _, ri, _ in pairs])
    estimates = np.array([estimate[ei]["position"] for ei, _, _ in pairs])
    transform = {"rotation": np.eye(3).tolist(), "translation": [0., 0., 0.], "scale": 1.0}
    if alignment == "se3":
        centered_est = estimates - estimates.mean(axis=0)
        centered_ref = reference_positions - reference_positions.mean(axis=0)
        if np.linalg.matrix_rank(centered_est, tol=1e-9) < 2 or np.linalg.matrix_rank(centered_ref, tol=1e-9) < 2:
            raise ValueError("SE3 alignment needs at least three non-collinear positions")
        u, _, vt = np.linalg.svd(centered_est.T @ centered_ref)
        correction = np.eye(3)
        correction[-1, -1] = 1 if np.linalg.det(vt.T @ u.T) >= 0 else -1
        rotation = vt.T @ correction @ u.T
        translation = reference_positions.mean(axis=0) - rotation @ estimates.mean(axis=0)
        estimates = estimates @ rotation.T + translation
        transform = {"rotation": rotation.tolist(), "translation": translation.tolist(), "scale": 1.0}
    errors = np.linalg.norm(estimates - reference_positions, axis=1)
    absolute_times = np.array([estimate[ei]["t"] for ei, _, _ in pairs])
    reference_times = np.array([reference[ri]["t"] for _, ri, _ in pairs])
    relative_times = absolute_times - absolute_times[0]
    dts = np.diff(absolute_times)
    reference_dts = np.diff(reference_times)
    gaps = (dts > max_gap_s) | (reference_dts > max_gap_s) | (reference_dts <= 0)
    # Do not count unobserved gaps as successful tracking or recovered failure.
    intervals = np.where(~gaps, dts, 0.)
    measured_duration = float(intervals.sum())
    failure_duration = float(intervals[errors[:-1] > threshold_m].sum()) if measured_duration else None
    samples, windows = [], []
    start = None
    peak = 0.
    for i, (time_s, error) in enumerate(zip(relative_times, errors)):
        gap_before = bool(i > 0 and gaps[i - 1])
        if start is not None and (gap_before or error <= threshold_m):
            windows.append({"startS": start, "endS": float(relative_times[i - 1] if gap_before else time_s),
                            "peakErrorM": peak, "label": "位置误差超过阈值", "recovered": not gap_before})
            start, peak = None, 0.
        if error > threshold_m:
            if start is None:
                start = float(time_s)
            peak = max(peak, float(error))
        speed = 0. if i == 0 or gap_before else float(np.linalg.norm(reference_positions[i] - reference_positions[i - 1]) / reference_dts[i - 1])
        samples.append({"t": float(time_s), "reference": reference_positions[i].tolist(),
                        "estimate": estimates[i].tolist(), "errorM": float(error), "speedMps": speed,
                        "measurementAgeMs": None, "observed": True, "gapBefore": gap_before})
    if start is not None:
        windows.append({"startS": start, "endS": float(relative_times[-1]), "peakErrorM": peak,
                        "label": "位置误差超过阈值", "recovered": False})
    recovered = [window["endS"] - window["startS"] for window in windows if window["recovered"]]
    valid_distances = np.linalg.norm(np.diff(reference_positions, axis=0), axis=1)[~gaps]
    digest = hashlib.sha256(json.dumps({"reference": reference, "estimate": estimate}, sort_keys=True).encode()).hexdigest()
    return {
        "sourceKind": "imported_trajectory", "sourceLabel": "用户提供的参考与估计轨迹 · 离线位置评价",
        "limitations": ["导入轨迹不代表本平台已经运行图像/IMU定位算法。", "仅评价位置；原始坐标单位必须为米，时间必须为秒且处于同一时钟域。",
                        "无传感器画面、计算耗时和实际丢测率；无匹配区间不纳入精度统计。", "SE3对齐如启用，为整段离线评价变换，不使用尺度校正。"],
        "engineVersion": "0.1.0", "observationDigest": digest,
        "metrics": {"rmseM": float(np.sqrt(np.mean(errors ** 2))), "p95ErrorM": float(np.percentile(errors, 95)),
                    "maxErrorM": float(errors.max()), "failureDurationS": failure_duration,
                    "failureRate": failure_duration / measured_duration if measured_duration else None,
                    "recoveryTimeS": float(np.mean(recovered)) if recovered else None,
                    "meanComputeMs": None, "p95ComputeMs": None, "measurementCount": None, "droppedCount": None,
                    "trajectoryLengthM": float(valid_distances.sum())},
        "samples": samples, "failureWindows": windows,
        "association": {"referenceCount": len(reference), "estimateCount": len(estimate), "matchedCount": len(pairs),
                        "estimateCoverage": len(pairs) / len(estimate), "referenceCoverage": len(pairs) / len(reference),
                        "maxDifferenceS": float(max(x[2] for x in pairs)), "toleranceS": float(max_diff_s),
                        "evaluatedDurationS": measured_duration, "matchedTimeSpanS": float(relative_times[-1]),
                        "gapCount": int(np.sum(gaps)), "maxGapS": float(max_gap_s),
                        "referenceStartTimestampS": reference[0]["t"], "referenceEndTimestampS": reference[-1]["t"],
                        "estimateStartTimestampS": estimate[0]["t"], "estimateEndTimestampS": estimate[-1]["t"],
                        "matchedReferenceStartTimestampS": float(reference_times[0]),
                        "matchedReferenceEndTimestampS": float(reference_times[-1]),
                        "matchedEstimateStartTimestampS": float(absolute_times[0]),
                        "matchedEstimateEndTimestampS": float(absolute_times[-1]),
                        "alignment": alignment, "transform": transform},
    }
