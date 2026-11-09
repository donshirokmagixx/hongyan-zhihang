"""Deterministic sensor-level latency experiments, not visual-inertial odometry.

The generator owns the reference trajectory. Estimators receive only measured
world-frame acceleration, timestamped position observations and an explicitly
known initial state. Delayed observations are delivered at arrival time.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import time
from typing import Callable

import numpy as np


ENGINE_VERSION = "0.1.0"
DT = 0.02
POSITION_STRIDE = 5
DEFAULT_CONFIG = {
    "templateId": "slalom", "algorithm": "naive", "durationS": 30,
    "seed": 42, "delayMs": 180, "dropoutRate": 0.15,
    "positionNoiseM": 0.15, "accelNoiseMps2": 0.15,
    "accelBiasMps2": 0.08, "failureThresholdM": 1.0, "blackout": False,
}
LIMITS = {
    "durationS": (10, 90), "seed": (0, 2147483647), "delayMs": (0, 600),
    "dropoutRate": (0, 0.7), "positionNoiseM": (0, 2),
    "accelNoiseMps2": (0, 1), "accelBiasMps2": (0, 0.5),
    "failureThresholdM": (0.1, 10),
}


class ExperimentCancelled(RuntimeError):
    """The caller requested cooperative cancellation."""


def validate_config(config: dict) -> dict:
    if not isinstance(config, dict):
        raise ValueError("实验配置必须是 JSON 对象")
    unknown = set(config) - set(DEFAULT_CONFIG)
    if unknown:
        raise ValueError("不支持的配置字段：" + ", ".join(sorted(unknown)))
    normalized = dict(DEFAULT_CONFIG)
    normalized.update(config)
    if normalized["templateId"] not in ("slalom", "figure8"):
        raise ValueError("templateId 必须是 slalom 或 figure8")
    if normalized["algorithm"] not in ("naive", "timestamp_replay"):
        raise ValueError("algorithm 必须是 naive 或 timestamp_replay")
    if type(normalized["blackout"]) is not bool:
        raise ValueError("blackout 必须是布尔值")
    for key, (lower, upper) in LIMITS.items():
        value = normalized[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(key + " 必须是数值")
        if value < lower or value > upper or not math.isfinite(value):
            raise ValueError(f"{key} 必须在 {lower}..{upper} 范围内")
        if key == "seed":
            if type(value) is not int:
                raise ValueError("seed 必须是整数")
        else:
            normalized[key] = float(value)
    return normalized


@dataclass(frozen=True)
class PositionObservation:
    capture_index: int
    arrival_index: int
    value: np.ndarray


@dataclass
class GeneratedScenario:
    times: np.ndarray
    reference_positions: np.ndarray
    reference_velocities: np.ndarray
    accelerations: np.ndarray
    observations: list[PositionObservation]
    initial_state: np.ndarray
    observation_digest: str
    dropped_count: int
    pending_count: int


def _motion(template: str, t: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if template == "slalom":
        amplitude = np.array([18.0, 16.0, 0.6])
        frequency = np.array([0.4, 0.8, 0.7])
    else:
        amplitude = np.array([18.0, 10.0, 0.8])
        frequency = np.array([0.65, 1.3, 0.5])
    phase = frequency * t
    position = amplitude * np.sin(phase) + np.array([0.0, 0.0, 3.0])
    velocity = amplitude * frequency * np.cos(phase)
    acceleration = -amplitude * frequency**2 * np.sin(phase)
    return position, velocity, acceleration


def generate_scenario(config: dict) -> GeneratedScenario:
    """Generate once; algorithm and failure threshold cannot alter sensor draws."""
    config = validate_config(config)
    # Configuration duration is represented by an exact uniform sampling grid.
    count = int(round(config["durationS"] / DT)) + 1
    times = np.arange(count, dtype=np.float64) * DT
    p0, v0, _ = _motion(config["templateId"], 0.0)
    positions = np.empty((count, 3), dtype=np.float64)
    velocities = np.empty_like(positions)
    true_acceleration = np.zeros_like(positions)
    positions[0], velocities[0] = p0, v0
    for index in range(1, count):
        # Reference motion obeys the same discrete kinematics, so the ideal
        # sensor test checks the estimator rather than integration mismatch.
        _, _, acceleration = _motion(config["templateId"], times[index] - DT / 2)
        true_acceleration[index] = acceleration
        positions[index] = positions[index - 1] + velocities[index - 1] * DT + 0.5 * acceleration * DT**2
        velocities[index] = velocities[index - 1] + acceleration * DT

    seeds = np.random.SeedSequence(config["seed"]).spawn(3)
    acceleration_rng, position_rng, dropout_rng = [np.random.default_rng(seed) for seed in seeds]
    bias_direction = np.array([0.8, -0.5, 0.3], dtype=np.float64)
    bias_direction /= np.linalg.norm(bias_direction)
    accelerations = true_acceleration + config["accelBiasMps2"] * bias_direction
    accelerations = accelerations + acceleration_rng.normal(0, config["accelNoiseMps2"], positions.shape)
    sample_indices = np.arange(0, count, POSITION_STRIDE)
    measurement_values = positions[sample_indices] + position_rng.normal(0, config["positionNoiseM"], (len(sample_indices), 3))
    drop_draws = dropout_rng.random(len(sample_indices))
    delay_steps = int(math.ceil(config["delayMs"] / 1000 / DT - 1e-10))
    observations = []
    dropped_count = 0
    pending_count = 0
    digest = hashlib.sha256()
    sensor_config = {key: value for key, value in config.items() if key not in ("algorithm", "failureThresholdM")}
    digest.update(json.dumps(sensor_config, sort_keys=True, separators=(",", ":")).encode())
    digest.update(accelerations.astype("<f8").tobytes())
    for number, capture_index in enumerate(sample_indices):
        blackout = config["blackout"] and times[capture_index] >= config["durationS"] * 0.4 and times[capture_index] < config["durationS"] * 0.6
        dropped = bool(drop_draws[number] < config["dropoutRate"] or blackout)
        arrival_index = int(capture_index + delay_steps)
        digest.update(np.array([capture_index, arrival_index, int(dropped)], dtype="<i8").tobytes())
        digest.update(measurement_values[number].astype("<f8").tobytes())
        if dropped:
            dropped_count += 1
        elif arrival_index >= count:
            pending_count += 1
        else:
            observations.append(PositionObservation(int(capture_index), arrival_index, measurement_values[number].copy()))
    return GeneratedScenario(times, positions, velocities, accelerations,
                             observations, np.concatenate([p0, v0]), digest.hexdigest(),
                             dropped_count, pending_count)


def _predict(state, covariance, acceleration, transition, control, process_noise):
    return (transition @ state + control @ acceleration,
            transition @ covariance @ transition.T + process_noise)


def _correct(state, covariance, position, observation_noise):
    innovation_covariance = covariance[:3, :3] + observation_noise
    gain = np.linalg.solve(innovation_covariance, covariance[:3, :]).T
    corrected = state + gain @ (position - state[:3])
    residual = np.eye(6)
    residual[:, :3] -= gain
    posterior = residual @ covariance @ residual.T + gain @ observation_noise @ gain.T
    return corrected, (posterior + posterior.T) / 2


def estimate_measurements(accelerations: np.ndarray, observations: list[PositionObservation],
                          initial_state: np.ndarray, *, algorithm: str,
                          position_noise_m: float, acceleration_noise_mps2: float,
                          cancel_check: Callable[[], bool] | None = None,
                          progress_callback: Callable[[float], None] | None = None):
    """Causal filtering. No reference positions or reference velocities accepted.

    timestamp_replay corrects the saved posterior at the observation's capture
    index then replays already received acceleration up to the present. With a
    constant position latency, arrivals retain capture order, so no later
    position updates can be lost while rebuilding this fixed-lag segment.
    """
    if algorithm not in ("naive", "timestamp_replay"):
        raise ValueError("不支持的估计器")
    count = len(accelerations)
    transition = np.eye(6)
    transition[:3, 3:] = np.eye(3) * DT
    control = np.vstack([np.eye(3) * 0.5 * DT**2, np.eye(3) * DT])
    process_noise = control @ (np.eye(3) * acceleration_noise_mps2**2) @ control.T + np.eye(6) * 1e-12
    observation_noise = np.eye(3) * max(position_noise_m**2, 1e-12)
    states = np.zeros((count, 6), dtype=np.float64)
    covariances = np.zeros((count, 6, 6), dtype=np.float64)
    states[0] = initial_state.copy()
    covariances[0] = np.diag([max(position_noise_m**2, 1e-8)] * 3 + [0.01] * 3)
    # Output is copied at each decision time; future replay cannot retroactively
    # improve the already-emitted trajectory used for evaluation.
    emitted = np.empty((count, 3), dtype=np.float64)
    ages = []
    observed = np.zeros(count, dtype=bool)
    compute_ms = np.zeros(count, dtype=np.float64)
    next_observation = 0
    latest_capture = None
    last_capture_seen = -1
    for index in range(count):
        if index % 25 == 0:
            if cancel_check and cancel_check():
                raise ExperimentCancelled("实验已取消，尚未生成完整结果")
            if progress_callback:
                progress_callback(0.1 + 0.8 * index / max(count - 1, 1))
        start = time.perf_counter()
        if index:
            states[index], covariances[index] = _predict(states[index - 1], covariances[index - 1], accelerations[index], transition, control, process_noise)
        while next_observation < len(observations) and observations[next_observation].arrival_index <= index:
            measurement = observations[next_observation]
            if measurement.capture_index > index or measurement.capture_index < last_capture_seen:
                raise ValueError("位置观测必须按采集顺序到达，且不得来自未来")
            target = index if algorithm == "naive" else measurement.capture_index
            states[target], covariances[target] = _correct(states[target], covariances[target], measurement.value, observation_noise)
            if algorithm == "timestamp_replay":
                for replay_index in range(target + 1, index + 1):
                    states[replay_index], covariances[replay_index] = _predict(states[replay_index - 1], covariances[replay_index - 1], accelerations[replay_index], transition, control, process_noise)
            latest_capture = measurement.capture_index
            last_capture_seen = measurement.capture_index
            observed[index] = True
            next_observation += 1
        emitted[index] = states[index, :3].copy()
        ages.append(None if latest_capture is None else (index - latest_capture) * DT * 1000)
        compute_ms[index] = (time.perf_counter() - start) * 1000
    return emitted, ages, observed, compute_ms


def find_failure_windows(times: np.ndarray, errors: np.ndarray, threshold: float) -> list[dict]:
    """Left-endpoint interval convention, including final unrecovered interval."""
    flags = errors[:-1] > threshold
    windows = []
    start = None
    for index in range(len(flags) + 1):
        active = index < len(flags) and bool(flags[index])
        if active and start is None:
            start = index
        elif not active and start is not None:
            windows.append({"startS": float(times[start]), "endS": float(times[index]),
                            "peakErrorM": float(np.max(errors[start:index])),
                            "label": "位置误差超过阈值"})
            start = None
    return windows


def evaluate(config: dict, cancel_check=None, progress_callback=None) -> dict:
    config = validate_config(config)
    if cancel_check and cancel_check():
        raise ExperimentCancelled("实验已取消")
    if progress_callback:
        progress_callback(0.02)
    scenario = generate_scenario(config)
    estimated, ages, observed, compute_ms = estimate_measurements(
        scenario.accelerations, scenario.observations, scenario.initial_state,
        algorithm=config["algorithm"], position_noise_m=config["positionNoiseM"],
        acceleration_noise_mps2=config["accelNoiseMps2"],
        cancel_check=cancel_check, progress_callback=progress_callback)
    errors = np.linalg.norm(estimated - scenario.reference_positions, axis=1)
    windows = find_failure_windows(scenario.times, errors, config["failureThresholdM"])
    failure_duration = sum(window["endS"] - window["startS"] for window in windows)
    recovered_durations = [w["endS"] - w["startS"] for w in windows if w["endS"] < scenario.times[-1] - 1e-9]
    metrics = {
        "rmseM": float(np.sqrt(np.mean(errors**2))),
        "p95ErrorM": float(np.percentile(errors, 95)),
        "maxErrorM": float(np.max(errors)),
        "failureDurationS": float(failure_duration),
        "failureRate": float(failure_duration / scenario.times[-1]),
        "recoveryTimeS": float(np.mean(recovered_durations)) if recovered_durations else None,
        "meanComputeMs": float(np.mean(compute_ms)),
        "p95ComputeMs": float(np.percentile(compute_ms, 95)),
        "measurementCount": int(np.count_nonzero(observed)),
        "droppedCount": scenario.dropped_count,
        "trajectoryLengthM": float(np.sum(np.linalg.norm(np.diff(scenario.reference_positions, axis=0), axis=1))),
    }
    samples = [{"t": float(t), "reference": scenario.reference_positions[index].tolist(),
                "estimate": estimated[index].tolist(), "errorM": float(errors[index]),
                "speedMps": float(np.linalg.norm(scenario.reference_velocities[index])),
                "measurementAgeMs": ages[index], "observed": bool(observed[index])}
               for index, t in enumerate(scenario.times)]
    if progress_callback:
        progress_callback(1.0)
    return {
        "sourceKind": "synthetic_sensor_replay",
        "sourceLabel": "合成轨迹与加速度／位置观测 · 传感器级教学实验",
        "limitations": [
            "轨迹由运动学模型生成；位置观测为合成外部位置测量，不是相机图像推算的 VIO。",
            "使用已知初始位置和速度；加速度位于世界坐标系，未建模姿态、重力补偿、曝光及相机标定。",
            "参考真值仅用于观测生成与评价；估计器仅接收已到达观测及历史加速度，不接收未来真值。",
            "延迟按 20ms 采样网格向上取整；timestamp_replay 适用于固定延迟、按采集顺序到达的位置观测。",
            "超差时长按相邻采样区间的起点误差计；recoveryTimeS 为已恢复超差片段的平均持续时间，未恢复片段不计入该平均值。",
            "计算耗时为本机各估计步骤实测，包含重放，不含场景生成；离线重放不等于闭环飞行或实时保证。",
        ],
        "metrics": metrics, "samples": samples, "failureWindows": windows,
        "observationDigest": scenario.observation_digest,
        "engineVersion": ENGINE_VERSION,
        "sensorSummary": {"sampleRateHz": 50, "positionRateHz": 10,
                          "actualDelayMs": int(math.ceil(config["delayMs"] / 20 - 1e-10)) * 20,
                          "pendingAtEndCount": scenario.pending_count,
                          "blackoutIntervalS": [config["durationS"] * 0.4, config["durationS"] * 0.6] if config["blackout"] else None,
                          "frame": "local right-handed z-up; meters; seconds"},
    }
