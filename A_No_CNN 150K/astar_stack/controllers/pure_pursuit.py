import math
from typing import List, Tuple


def find_nearest_index(
    path_xy: List[Tuple[float, float]],
    current_xy: Tuple[float, float],
    start_index: int = 0,
) -> int:
    if not path_xy:
        return 0
    start_index = max(0, min(start_index, len(path_xy) - 1))
    best_idx = start_index
    best_dist = float("inf")
    for idx in range(start_index, len(path_xy)):
        px, py = path_xy[idx]
        d = math.hypot(current_xy[0] - px, current_xy[1] - py)
        if d < best_dist:
            best_dist = d
            best_idx = idx
    return best_idx


def compute_path_deviation(
    path_xy: List[Tuple[float, float]],
    current_xy: Tuple[float, float],
    nearest_idx: int,
) -> float:
    if not path_xy:
        return 0.0
    nearest_idx = max(0, min(nearest_idx, len(path_xy) - 1))
    px, py = path_xy[nearest_idx]
    return float(math.hypot(current_xy[0] - px, current_xy[1] - py))


def get_lookahead_target(
    path_xy: List[Tuple[float, float]],
    nearest_idx: int,
    lookahead_m: float,
) -> Tuple[float, float]:
    if not path_xy:
        return 0.0, 0.0
    nearest_idx = max(0, min(nearest_idx, len(path_xy) - 1))
    if nearest_idx == len(path_xy) - 1:
        return path_xy[-1]

    acc = 0.0
    for idx in range(nearest_idx, len(path_xy) - 1):
        a = path_xy[idx]
        b = path_xy[idx + 1]
        seg = math.hypot(b[0] - a[0], b[1] - a[1])
        if acc + seg >= lookahead_m:
            ratio = 0.0 if seg <= 1e-6 else (lookahead_m - acc) / seg
            tx = a[0] + ratio * (b[0] - a[0])
            ty = a[1] + ratio * (b[1] - a[1])
            return float(tx), float(ty)
        acc += seg
    return path_xy[-1]


def compute_velocity_command(
    current_xy: Tuple[float, float],
    yaw_rad: float,
    target_xy: Tuple[float, float],
    speed_mps: float,
    max_yaw_rate_deg: float = 35.0,
) -> Tuple[float, float, float]:
    dx = target_xy[0] - current_xy[0]
    dy = target_xy[1] - current_xy[1]
    dist = math.hypot(dx, dy)
    if dist < 1e-6:
        return 0.0, 0.0, 0.0

    vx = speed_mps * dx / dist
    vy = speed_mps * dy / dist

    desired_yaw = math.atan2(dy, dx)
    yaw_err = desired_yaw - yaw_rad
    while yaw_err > math.pi:
        yaw_err -= 2 * math.pi
    while yaw_err < -math.pi:
        yaw_err += 2 * math.pi

    max_rate = math.radians(max_yaw_rate_deg)
    yaw_rate = max(-max_rate, min(max_rate, 1.6 * yaw_err))
    yaw_rate_deg = math.degrees(yaw_rate)
    return float(vx), float(vy), float(yaw_rate_deg)

