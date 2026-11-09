import argparse
import csv
import json
import math
import random
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import airsim

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

from astar_stack.controllers.pure_pursuit import (  # noqa: E402
    compute_path_deviation,
    compute_velocity_command,
    find_nearest_index,
    get_lookahead_target,
)
from astar_stack.core.astar_planner import AStarPlanningError, path_length, plan_path  # noqa: E402
from astar_stack.core.grid_map import GridMap  # noqa: E402
from astar_stack.local_policy.base import LocalPolicyContext  # noqa: E402
from astar_stack.local_policy.model_adapter import ModelLocalPolicyAdapter  # noqa: E402
from astar_stack.local_policy.rule_policy import RuleBasedLocalPolicy  # noqa: E402
from astar_stack.scripts.build_occupancy_grid import build_grid_from_sampling  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="A* global planning + path following pipeline.")
    parser.add_argument("--z", type=float, default=80.0, help="fixed flight altitude (m)")
    parser.add_argument("--resolution", type=float, default=2.0, help="grid resolution (m)")
    parser.add_argument("--inflate", type=float, default=3.0, help="obstacle inflation radius (m)")
    parser.add_argument("--grid-path", default="astar_stack/maps/generated/city_z80_res2.npz")
    parser.add_argument("--reuse-grid", action="store_true", help="reuse existing grid file if present")
    parser.add_argument(
        "--planning-extra-inflate-m",
        type=float,
        default=4.0,
        help="extra obstacle inflation applied only during planning/following for added clearance",
    )
    parser.add_argument(
        "--allow-empty-grid",
        action="store_true",
        help="allow planning with zero-obstacle grid (debug only; may lead to through-building paths)",
    )
    parser.add_argument("--x-min", type=float, default=None)
    parser.add_argument("--x-max", type=float, default=None)
    parser.add_argument("--y-min", type=float, default=None)
    parser.add_argument("--y-max", type=float, default=None)
    parser.add_argument("--bounds-margin", type=float, default=80.0, help="extra margin around start-goal bounds")

    parser.add_argument("--start-x", type=float, default=None)
    parser.add_argument("--start-y", type=float, default=None)
    parser.add_argument("--goal-x", type=float, default=None)
    parser.add_argument("--goal-y", type=float, default=None)
    parser.add_argument("--goal-min-distance", type=float, default=200.0)
    parser.add_argument("--goal-max-distance", type=float, default=250.0)
    parser.add_argument("--goal-sample-attempts", type=int, default=200)
    parser.add_argument("--goal-los-ratio", type=float, default=0.35)

    parser.add_argument("--lookahead", type=float, default=15.0)
    parser.add_argument("--speed-mps", type=float, default=6.0)
    parser.add_argument("--min-speed-mps", type=float, default=1.8)
    parser.add_argument("--turn-slowdown-angle-deg", type=float, default=35.0)
    parser.add_argument("--turn-slowdown-min-speed-mps", type=float, default=1.2)
    parser.add_argument("--max-accel-mps2", type=float, default=2.2)
    parser.add_argument("--adaptive-speed", dest="adaptive_speed", action="store_true", default=True)
    parser.add_argument("--no-adaptive-speed", dest="adaptive_speed", action="store_false")
    parser.add_argument(
        "--goal-brake-radius-m",
        type=float,
        default=35.0,
        help="start braking when dist-to-goal is below this radius (m)",
    )
    parser.add_argument(
        "--goal-brake-speed-mps",
        type=float,
        default=1.0,
        help="target low speed near goal to reduce overshoot",
    )
    parser.add_argument("--path-densify-step-m", type=float, default=6.0)
    parser.add_argument("--dt", type=float, default=0.2)
    parser.add_argument("--accept-radius", type=float, default=5.0)
    parser.add_argument("--max-seconds", type=float, default=900.0)
    parser.add_argument(
        "--yaw-mode",
        choices=["hold", "rate"],
        default="hold",
        help="hold: keep current heading to avoid spinning, rate: follow controller yaw-rate",
    )
    parser.add_argument("--max-yaw-rate-deg", type=float, default=20.0, help="yaw-rate clamp for rate mode")
    parser.add_argument("--strict-altitude-lock", dest="strict_altitude_lock", action="store_true", default=True)
    parser.add_argument("--no-strict-altitude-lock", dest="strict_altitude_lock", action="store_false")
    parser.add_argument("--altitude-tolerance", type=float, default=0.35, help="max allowed altitude error (m)")
    parser.add_argument("--altitude-correction-speed", type=float, default=2.0, help="z correction speed (m/s)")
    parser.add_argument(
        "--altitude-vz-kp",
        type=float,
        default=2.5,
        help="P gain for vertical velocity compensation in strict lock",
    )
    parser.add_argument(
        "--altitude-vz-max",
        type=float,
        default=3.0,
        help="max absolute vertical speed command (m/s, NED frame)",
    )
    parser.add_argument(
        "--altitude-lock-mode",
        choices=["clamp", "move_to_z"],
        default="clamp",
        help="clamp: enforce z directly by pose clamp, move_to_z: correction via moveToZAsync",
    )

    parser.add_argument("--local-policy", choices=["rule", "model_stub", "none"], default="none")
    parser.add_argument("--replan-cooldown-sec", type=float, default=4.0)
    parser.add_argument("--stuck-replan-sec", type=float, default=8.0)
    parser.add_argument("--progress-epsilon-m", type=float, default=2.0)
    parser.add_argument("--vehicle-name", default="")
    parser.add_argument("--start-ground-z", type=float, default=0.0, help="ground/start z used before takeoff")
    parser.add_argument("--plot-start-goal", dest="plot_start_goal", action="store_true", default=True)
    parser.add_argument("--no-plot-start-goal", dest="plot_start_goal", action="store_false")
    parser.add_argument("--plot-path", dest="plot_path", action="store_true", default=True)
    parser.add_argument("--no-plot-path", dest="plot_path", action="store_false")
    parser.add_argument("--plot-duration", type=float, default=0.0, help="marker duration seconds, 0=persistent")
    parser.add_argument("--plot-point-size", type=float, default=25.0, help="start/goal marker size")
    parser.add_argument("--plot-line-thickness", type=float, default=12.0, help="planned path line thickness")
    parser.add_argument("--clear-old-markers", dest="clear_old_markers", action="store_true", default=True)
    parser.add_argument("--keep-old-markers", dest="clear_old_markers", action="store_false")

    parser.add_argument("--log-root", default="logs/astar_runs")
    parser.add_argument("--seed", type=int, default=42)
    
    # Takeoff and landing options
    parser.add_argument("--takeoff", dest="takeoff", action="store_true", default=True,
                        help="Enable takeoff phase from ground to target altitude (default: True)")
    parser.add_argument("--no-takeoff", dest="takeoff", action="store_false",
                        help="Disable takeoff phase")
    parser.add_argument("--takeoff-speed", type=float, default=3.0,
                        help="Vertical speed for takeoff (m/s)")
    parser.add_argument("--takeoff-altitude", type=float, default=None,
                        help="Initial takeoff altitude in meters (default: same as --z)")
    
    parser.add_argument("--landing", dest="landing", action="store_true", default=True,
                        help="Enable landing phase at goal (default: True)")
    parser.add_argument("--no-landing", dest="landing", action="store_false",
                        help="Disable landing phase")
    parser.add_argument("--landing-speed", type=float, default=2.0,
                        help="Vertical speed for landing (m/s)")
    parser.add_argument("--landing-altitude", type=float, default=0.0,
                        help="Optional approach altitude before final landing (m)")
    
    return parser.parse_args()


def quat_to_yaw_rad(q: airsim.Quaternionr) -> float:
    siny_cosp = 2.0 * (q.w_val * q.z_val + q.x_val * q.y_val)
    cosy_cosp = 1.0 - 2.0 * (q.y_val * q.y_val + q.z_val * q.z_val)
    return float(math.atan2(siny_cosp, cosy_cosp))


def get_current_xyz_yaw(
    client: airsim.MultirotorClient, vehicle_name: str = ""
) -> Tuple[Tuple[float, float, float], float]:
    pose = client.simGetVehiclePose(vehicle_name=vehicle_name)
    x = float(pose.position.x_val)
    y = float(pose.position.y_val)
    z = float(-pose.position.z_val)
    yaw = quat_to_yaw_rad(pose.orientation)
    return (x, y, z), yaw


def clamp_vehicle_altitude(
    client: airsim.MultirotorClient,
    target_z_m: float,
    vehicle_name: str = "",
) -> None:
    pose = client.simGetVehiclePose(vehicle_name=vehicle_name)
    pose.position.z_val = float(-target_z_m)
    client.simSetVehiclePose(pose, True, vehicle_name=vehicle_name)


def set_vehicle_pose_and_wait(
    client: airsim.MultirotorClient,
    x_m: float,
    y_m: float,
    z_m: float,
    vehicle_name: str = "",
    timeout_sec: float = 1.5,
    pos_tol_m: float = 0.5,
    z_tol_m: float = 1.0,
) -> None:
    pose = client.simGetVehiclePose(vehicle_name=vehicle_name)
    pose.position.x_val = float(x_m)
    pose.position.y_val = float(y_m)
    pose.position.z_val = float(-z_m)
    client.simSetVehiclePose(pose, True, vehicle_name=vehicle_name)

    deadline = time.time() + float(timeout_sec)
    while time.time() < deadline:
        cur = client.simGetVehiclePose(vehicle_name=vehicle_name)
        cur_x = float(cur.position.x_val)
        cur_y = float(cur.position.y_val)
        cur_z = float(-cur.position.z_val)
        if (
            math.hypot(cur_x - float(x_m), cur_y - float(y_m)) <= float(pos_tol_m)
            and abs(cur_z - float(z_m)) <= float(z_tol_m)
        ):
            return
        time.sleep(0.02)

    cur = client.simGetVehiclePose(vehicle_name=vehicle_name)
    raise RuntimeError(
        "failed to set vehicle pose "
        f"to ({float(x_m):.2f}, {float(y_m):.2f}, {float(z_m):.2f}) within {float(timeout_sec):.1f}s; "
        f"actual=({float(cur.position.x_val):.2f}, {float(cur.position.y_val):.2f}, {float(-cur.position.z_val):.2f})"
    )


def maybe_enforce_constant_altitude(
    client: airsim.MultirotorClient,
    args: argparse.Namespace,
) -> None:
    if not args.strict_altitude_lock:
        return
    if args.altitude_lock_mode == "clamp":
        clamp_vehicle_altitude(client, float(args.z), vehicle_name=args.vehicle_name)


def compute_vertical_velocity_ned(
    current_z_m: float,
    target_z_m: float,
    kp: float,
    max_abs_vz: float,
) -> float:
    # AirSim NED: positive vz means descending (altitude decreases).
    err = float(target_z_m) - float(current_z_m)
    vz = -float(kp) * err
    lim = abs(float(max_abs_vz))
    return float(max(-lim, min(lim, vz)))


def validate_coordinate_pair(x_val: Optional[float], y_val: Optional[float], label: str) -> None:
    if (x_val is None) != (y_val is None):
        raise ValueError(f"{label} coordinates must include both x and y values")


def validate_args(args: argparse.Namespace) -> None:
    validate_coordinate_pair(args.start_x, args.start_y, "start")
    validate_coordinate_pair(args.goal_x, args.goal_y, "goal")

    if float(args.takeoff_speed) <= 0:
        raise ValueError("takeoff-speed must be positive")
    if float(args.landing_speed) <= 0:
        raise ValueError("landing-speed must be positive")
    if args.takeoff_altitude is not None and float(args.takeoff_altitude) < 0:
        raise ValueError("takeoff-altitude must be non-negative")
    if float(args.landing_altitude) < 0:
        raise ValueError("landing-altitude must be non-negative")


def takeoff(
    client: airsim.MultirotorClient,
    target_z_m: float,
    speed_mps: float = 3.0,
    vehicle_name: str = "",
    timeout_sec: float = 60.0,
) -> None:
    """Take off from ground to target altitude.
    
    Args:
        client: AirSim client
        target_z_m: Target altitude in meters (positive = above ground)
        speed_mps: Vertical speed for takeoff
        vehicle_name: Vehicle name
        timeout_sec: Timeout in seconds
    """
    target_z_m = float(target_z_m)
    speed_mps = float(speed_mps)
    if target_z_m < 0:
        raise ValueError("target_z_m must be non-negative")
    if speed_mps <= 0:
        raise ValueError("speed_mps must be positive")

    print(f"[takeoff] Taking off to altitude {target_z_m}m at {speed_mps}m/s...")
    
    # Get current position
    current_xyz, _ = get_current_xyz_yaw(client, vehicle_name=vehicle_name)
    current_z = current_xyz[2]
    
    if current_z >= target_z_m - 0.5:
        print(f"[takeoff] Already at altitude {current_z:.1f}m, skipping takeoff")
        return

    if current_z <= 0.5 and hasattr(client, "takeoffAsync"):
        client.takeoffAsync(timeout_sec=timeout_sec, vehicle_name=vehicle_name).join()

    client.moveToZAsync(
        -target_z_m,
        speed_mps,
        timeout_sec=timeout_sec,
        vehicle_name=vehicle_name,
    ).join()

    current_xyz, _ = get_current_xyz_yaw(client, vehicle_name=vehicle_name)
    current_z = current_xyz[2]
    if current_z < target_z_m - 1.0:
        raise RuntimeError(
            f"takeoff failed to reach target altitude {target_z_m:.1f}m; current altitude is {current_z:.1f}m"
        )
    print(f"[takeoff] Reached altitude {current_z:.1f}m")


def land(
    client: airsim.MultirotorClient,
    landing_z_m: float = 0.0,
    speed_mps: float = 2.0,
    target_xy: Optional[Tuple[float, float]] = None,
    vehicle_name: str = "",
    timeout_sec: float = 60.0,
) -> None:
    """Land the drone on the ground, with an optional pre-landing descent.
    
    Args:
        client: AirSim client
        landing_z_m: Optional approach altitude before final ground landing
        speed_mps: Vertical speed for landing
        vehicle_name: Vehicle name
        timeout_sec: Timeout in seconds
    """
    landing_z_m = float(landing_z_m)
    speed_mps = float(speed_mps)
    if landing_z_m < 0:
        raise ValueError("landing_z_m must be non-negative")
    if speed_mps <= 0:
        raise ValueError("speed_mps must be positive")

    print(f"[landing] Landing to altitude {landing_z_m}m at {speed_mps}m/s...")

    current_xyz, _ = get_current_xyz_yaw(client, vehicle_name=vehicle_name)
    current_z = current_xyz[2]

    # Snap to the exact goal XY before descending so the final landing point is concrete.
    if target_xy is not None and hasattr(client, "moveToPositionAsync"):
        client.moveToPositionAsync(
            float(target_xy[0]),
            float(target_xy[1]),
            float(-current_z),
            max(1.0, min(3.0, speed_mps)),
            timeout_sec=timeout_sec,
            vehicle_name=vehicle_name,
        ).join()

    client.moveToZAsync(
        -landing_z_m,
        speed_mps,
        timeout_sec=timeout_sec,
        vehicle_name=vehicle_name,
    ).join()

    current_xyz, _ = get_current_xyz_yaw(client, vehicle_name=vehicle_name)
    if current_xyz[2] > landing_z_m + 0.8:
        raise RuntimeError(
            f"landing did not reach requested altitude {landing_z_m:.1f}m; final altitude is {current_xyz[2]:.1f}m"
        )
    print(f"[landing] Final altitude {current_xyz[2]:.1f}m")
    print("[landing] Disarming...")
    client.armDisarm(False, vehicle_name=vehicle_name)
    print("[landing] Landed successfully")


def maybe_plot_plan(
    client: airsim.MultirotorClient,
    start_xy: Tuple[float, float],
    goal_xy: Tuple[float, float],
    path_xy: List[Tuple[float, float]],
    z_m: float,
    args: argparse.Namespace,
) -> None:
    if not (args.plot_start_goal or args.plot_path):
        return
    try:
        if args.clear_old_markers and hasattr(client, "simFlushPersistentMarkers"):
            client.simFlushPersistentMarkers()

        duration = float(args.plot_duration)
        is_persistent = duration <= 0.0

        if args.plot_start_goal and hasattr(client, "simPlotPoints"):
            start_pt = airsim.Vector3r(float(start_xy[0]), float(start_xy[1]), float(-z_m))
            goal_pt = airsim.Vector3r(float(goal_xy[0]), float(goal_xy[1]), float(-z_m))
            client.simPlotPoints(
                [start_pt],
                color_rgba=[0.0, 1.0, 0.0, 1.0],
                size=float(args.plot_point_size),
                duration=duration,
                is_persistent=is_persistent,
            )
            client.simPlotPoints(
                [goal_pt],
                color_rgba=[1.0, 0.0, 0.0, 1.0],
                size=float(args.plot_point_size),
                duration=duration,
                is_persistent=is_persistent,
            )

        if args.plot_path and hasattr(client, "simPlotLineStrip") and len(path_xy) >= 2:
            pts = [airsim.Vector3r(float(x), float(y), float(-z_m)) for x, y in path_xy]
            client.simPlotLineStrip(
                pts,
                color_rgba=[0.1, 0.6, 1.0, 1.0],
                thickness=float(args.plot_line_thickness),
                duration=duration,
                is_persistent=is_persistent,
            )
    except Exception as exc:
        print(f"[plot] warning: failed to plot markers/path: {exc}")


def ensure_flight_altitude(
    client: airsim.MultirotorClient,
    args: argparse.Namespace,
    speed_mps: float,
) -> None:
    current_xyz, _ = get_current_xyz_yaw(client, vehicle_name=args.vehicle_name)
    current_z = current_xyz[2]
    target_z = float(args.z)
    tolerance = max(0.5, float(args.altitude_tolerance))

    if abs(current_z - target_z) <= tolerance:
        return

    if current_z <= 0.5 and not bool(args.takeoff):
        raise RuntimeError(
            "--no-takeoff was specified, but the vehicle is still on or near the ground. "
            "Either enable --takeoff or start the vehicle airborne before running the pipeline."
        )

    client.moveToZAsync(
        -target_z,
        float(speed_mps),
        vehicle_name=args.vehicle_name,
    ).join()


def test_line_of_sight(
    client: airsim.MultirotorClient,
    start_xy: Tuple[float, float],
    goal_xy: Tuple[float, float],
    z_m: float,
) -> bool:
    if not hasattr(client, "simTestLineOfSightBetweenPoints"):
        return True
    s = airsim.Vector3r(start_xy[0], start_xy[1], -z_m)
    g = airsim.Vector3r(goal_xy[0], goal_xy[1], -z_m)
    return bool(client.simTestLineOfSightBetweenPoints(s, g))


def choose_goal_xy(
    client: airsim.MultirotorClient,
    grid_map: GridMap,
    start_xy: Tuple[float, float],
    args: argparse.Namespace,
) -> Tuple[float, float]:
    if args.goal_x is not None and args.goal_y is not None:
        return float(args.goal_x), float(args.goal_y)

    rng = random.Random(args.seed)
    for _ in range(max(1, int(args.goal_sample_attempts))):
        dist = rng.uniform(float(args.goal_min_distance), float(args.goal_max_distance))
        angle = rng.uniform(-math.pi, math.pi)
        gx = start_xy[0] + dist * math.cos(angle)
        gy = start_xy[1] + dist * math.sin(angle)
        if not grid_map.is_free_world(gx, gy):
            continue
        if args.goal_los_ratio > 0 and rng.random() < float(args.goal_los_ratio):
            if not test_line_of_sight(client, start_xy, (gx, gy), float(args.z)):
                continue
        return float(gx), float(gy)
    raise RuntimeError("failed to sample a valid goal point from configured range")


def resolve_bounds(
    start_xy: Tuple[float, float],
    goal_xy: Optional[Tuple[float, float]],
    args: argparse.Namespace,
) -> Tuple[float, float, float, float]:
    if None not in (args.x_min, args.x_max, args.y_min, args.y_max):
        return float(args.x_min), float(args.x_max), float(args.y_min), float(args.y_max)

    margin = float(args.bounds_margin)
    if goal_xy is None:
        span = float(args.goal_max_distance) + margin
        return (
            start_xy[0] - span,
            start_xy[0] + span,
            start_xy[1] - span,
            start_xy[1] + span,
        )
    return (
        min(start_xy[0], goal_xy[0]) - margin,
        max(start_xy[0], goal_xy[0]) + margin,
        min(start_xy[1], goal_xy[1]) - margin,
        max(start_xy[1], goal_xy[1]) + margin,
    )


def get_local_policy(args: argparse.Namespace):
    if args.local_policy == "none":
        return None
    if args.local_policy == "model_stub":
        return ModelLocalPolicyAdapter()
    return RuleBasedLocalPolicy()


def write_csv(file_path: Path, header: List[str], rows: List[List[object]]) -> None:
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with file_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def ensure_non_empty_occupancy(grid_map: GridMap, allow_empty: bool) -> float:
    occ_ratio = float(grid_map.occupancy.astype("float32").mean())
    if occ_ratio <= 1e-6 and not allow_empty:
        raise RuntimeError(
            "occupancy grid has zero obstacles. "
            "Refusing to run planning because obstacle data is likely invalid. "
            "If this is intentional, pass --allow-empty-grid."
        )
    return occ_ratio


def densify_path(path_xy: List[Tuple[float, float]], step_m: float) -> List[Tuple[float, float]]:
    if len(path_xy) <= 1 or step_m <= 0:
        return path_xy[:]
    out: List[Tuple[float, float]] = [path_xy[0]]
    s = float(step_m)
    for a, b in zip(path_xy[:-1], path_xy[1:]):
        dx = float(b[0] - a[0])
        dy = float(b[1] - a[1])
        seg = float(math.hypot(dx, dy))
        if seg <= 1e-6:
            continue
        n = int(seg // s)
        for k in range(1, n + 1):
            t = min(1.0, (k * s) / seg)
            out.append((float(a[0] + t * dx), float(a[1] + t * dy)))
        if out[-1] != b:
            out.append((float(b[0]), float(b[1])))
    if out[-1] != path_xy[-1]:
        out.append(path_xy[-1])
    return out


def compute_adaptive_speed_mps(
    base_speed_mps: float,
    min_speed_mps: float,
    nearest_obstacle_m: float,
    path_deviation_m: float,
    dist_goal_m: float,
    lookahead_m: float,
    accept_radius_m: float,
    goal_brake_radius_m: float,
    goal_brake_speed_mps: float,
) -> float:
    base = max(float(base_speed_mps), 0.1)
    vmin = max(0.1, min(float(min_speed_mps), base))

    obs_scale = max(0.30, min(1.0, (float(nearest_obstacle_m) - 1.5) / 10.0))
    dev_ref = max(8.0, 2.0 * float(lookahead_m))
    dev_scale = max(0.35, min(1.0, 1.0 - float(path_deviation_m) / dev_ref))
    goal_ref = max(12.0, 6.0 * float(accept_radius_m))
    goal_scale = max(0.45, min(1.0, float(dist_goal_m) / goal_ref))

    v = base * min(obs_scale, dev_scale, goal_scale)
    v_cmd = float(max(vmin, min(base, v)))

    # Extra braking in terminal region to avoid overshoot and oscillatory corrections.
    brake_r = max(float(accept_radius_m) + 1.0, float(goal_brake_radius_m))
    brake_v = max(0.4, min(base, float(goal_brake_speed_mps)))
    if float(dist_goal_m) <= brake_r:
        t = max(0.0, min(1.0, (float(dist_goal_m) - float(accept_radius_m)) / (brake_r - float(accept_radius_m))))
        goal_cap = brake_v + t * (base - brake_v)
        v_cmd = min(v_cmd, goal_cap)

    return float(max(0.4, min(base, v_cmd)))


def compute_turn_angle_deg(
    path_xy: List[Tuple[float, float]],
    path_idx: int,
    gap_points: int = 3,
) -> float:
    if len(path_xy) < 3:
        return 0.0
    a_idx = max(0, min(path_idx, len(path_xy) - 1))
    b_idx = min(len(path_xy) - 1, a_idx + max(1, gap_points))
    c_idx = min(len(path_xy) - 1, b_idx + max(1, gap_points))
    if a_idx == b_idx or b_idx == c_idx:
        return 0.0

    ax, ay = path_xy[a_idx]
    bx, by = path_xy[b_idx]
    cx, cy = path_xy[c_idx]
    v1x, v1y = float(bx - ax), float(by - ay)
    v2x, v2y = float(cx - bx), float(cy - by)
    n1 = math.hypot(v1x, v1y)
    n2 = math.hypot(v2x, v2y)
    if n1 <= 1e-6 or n2 <= 1e-6:
        return 0.0
    dot = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (n1 * n2)))
    return float(math.degrees(math.acos(dot)))


def apply_turn_slowdown(
    speed_mps: float,
    min_speed_mps: float,
    turn_angle_deg: float,
    trigger_angle_deg: float,
) -> float:
    if turn_angle_deg <= float(trigger_angle_deg):
        return float(speed_mps)
    base = float(speed_mps)
    floor = max(0.4, min(base, float(min_speed_mps)))
    excess = min(1.0, (float(turn_angle_deg) - float(trigger_angle_deg)) / 90.0)
    return float(max(floor, base - excess * (base - floor)))


def limit_velocity_change(
    prev_vx: float,
    prev_vy: float,
    desired_vx: float,
    desired_vy: float,
    dt: float,
    max_accel_mps2: float,
) -> Tuple[float, float]:
    if max_accel_mps2 <= 0 or dt <= 0:
        return float(desired_vx), float(desired_vy)
    dvx = float(desired_vx - prev_vx)
    dvy = float(desired_vy - prev_vy)
    dnorm = math.hypot(dvx, dvy)
    max_delta = float(max_accel_mps2) * float(dt)
    if dnorm <= max_delta or dnorm <= 1e-6:
        return float(desired_vx), float(desired_vy)
    scale = max_delta / dnorm
    return float(prev_vx + dvx * scale), float(prev_vy + dvy * scale)


def main() -> int:
    args = parse_args()
    validate_args(args)
    random.seed(args.seed)

    client = airsim.MultirotorClient()
    client.confirmConnection()
    client.enableApiControl(True, vehicle_name=args.vehicle_name)
    client.armDisarm(True, vehicle_name=args.vehicle_name)

    if args.start_x is not None and args.start_y is not None:
        start_init_z = float(args.start_ground_z) if args.takeoff else float(args.z)
        set_vehicle_pose_and_wait(
            client=client,
            x_m=float(args.start_x),
            y_m=float(args.start_y),
            z_m=start_init_z,
            vehicle_name=args.vehicle_name,
        )

    # Takeoff phase. When a start point is provided, takeoff now happens from that start pose.
    if args.takeoff:
        takeoff_altitude = args.takeoff_altitude if args.takeoff_altitude is not None else args.z
        takeoff(
            client=client,
            target_z_m=takeoff_altitude,
            speed_mps=args.takeoff_speed,
            vehicle_name=args.vehicle_name,
        )

    start_xyz, _ = get_current_xyz_yaw(client, vehicle_name=args.vehicle_name)
    start_xy = (start_xyz[0], start_xyz[1])
    requested_goal = None
    if args.goal_x is not None and args.goal_y is not None:
        requested_goal = (float(args.goal_x), float(args.goal_y))

    x_min, x_max, y_min, y_max = resolve_bounds(start_xy, requested_goal, args)
    if x_max <= x_min or y_max <= y_min:
        raise ValueError("invalid bounds for occupancy grid")

    grid_path = Path(args.grid_path)
    if args.reuse_grid and grid_path.exists():
        grid_map = GridMap.load_npz(str(grid_path))
        print(f"[astar] reuse grid: {grid_path.resolve()}")
    else:
        print("[astar] building occupancy grid from AirSim probing...")
        grid_map = build_grid_from_sampling(
            client=client,
            z_m=float(args.z),
            resolution_m=float(args.resolution),
            x_min=float(x_min),
            x_max=float(x_max),
            y_min=float(y_min),
            y_max=float(y_max),
            inflate_radius_m=float(args.inflate),
            vehicle_name=args.vehicle_name,
        )
        grid_path.parent.mkdir(parents=True, exist_ok=True)
        grid_map.save_npz(str(grid_path))
        print(f"[astar] saved grid: {grid_path.resolve()}")
    occupied_ratio = ensure_non_empty_occupancy(grid_map, allow_empty=bool(args.allow_empty_grid))
    print(f"[astar] occupancy_ratio={occupied_ratio:.4f}")
    planning_grid = grid_map
    planning_extra_inflate_m = max(0.0, float(args.planning_extra_inflate_m))
    if planning_extra_inflate_m > 0:
        planning_grid = grid_map.inflate(planning_extra_inflate_m)
        planning_occ_ratio = float(planning_grid.occupancy.astype("float32").mean())
        print(
            f"[astar] planning_grid extra_inflate={planning_extra_inflate_m:.1f}m "
            f"occ_ratio={planning_occ_ratio:.4f}"
        )

    goal_xy = choose_goal_xy(client, planning_grid, start_xy, args)
    print(f"[astar] start={start_xy} goal={goal_xy} z={args.z}")

    try:
        planned_path = plan_path(planning_grid, start_xy, goal_xy, smooth=True)
    except AStarPlanningError as e:
        raise RuntimeError(f"A* planning failed: {e.code} - {str(e)}")
    planned_path = densify_path(planned_path, step_m=float(args.path_densify_step_m))
    print(f"[astar] planned points={len(planned_path)} length={path_length(planned_path):.1f}m")
    maybe_plot_plan(
        client=client,
        start_xy=start_xy,
        goal_xy=goal_xy,
        path_xy=planned_path,
        z_m=float(args.z),
        args=args,
    )

    ensure_flight_altitude(client, args, speed_mps=float(args.speed_mps))
    maybe_enforce_constant_altitude(client, args)

    local_policy = get_local_policy(args)
    last_replan_ts = 0.0
    path_xy = planned_path[:]
    path_idx = 0
    started = time.time()
    traj_rows: List[List[object]] = []
    local_policy_hits = 0
    replans = 0
    min_obstacle = float("inf")
    max_altitude_error = 0.0
    altitude_corrections = 0
    best_dist_goal = float("inf")
    last_progress_ts = started
    prev_vx_cmd = 0.0
    prev_vy_cmd = 0.0
    success = False
    end_reason = "timeout"

    while True:
        now = time.time()
        elapsed = now - started
        if elapsed > float(args.max_seconds):
            end_reason = "timeout"
            break

        maybe_enforce_constant_altitude(client, args)
        current_xyz, yaw = get_current_xyz_yaw(client, vehicle_name=args.vehicle_name)
        current_xy = (current_xyz[0], current_xyz[1])
        current_z = current_xyz[2]
        z_err = abs(current_z - float(args.z))
        max_altitude_error = max(max_altitude_error, z_err)
        if args.strict_altitude_lock and z_err > float(args.altitude_tolerance):
            altitude_corrections += 1
            if args.altitude_lock_mode == "clamp":
                clamp_vehicle_altitude(client, float(args.z), vehicle_name=args.vehicle_name)
            else:
                client.moveToZAsync(
                    -float(args.z),
                    float(args.altitude_correction_speed),
                    vehicle_name=args.vehicle_name,
                ).join()
            current_xyz, yaw = get_current_xyz_yaw(client, vehicle_name=args.vehicle_name)
            current_xy = (current_xyz[0], current_xyz[1])
            current_z = current_xyz[2]
            z_err = abs(current_z - float(args.z))
            max_altitude_error = max(max_altitude_error, z_err)
        dist_goal = math.hypot(current_xy[0] - goal_xy[0], current_xy[1] - goal_xy[1])
        if dist_goal + float(args.progress_epsilon_m) < best_dist_goal:
            best_dist_goal = dist_goal
            last_progress_ts = now
        if dist_goal <= float(args.accept_radius):
            success = True
            end_reason = "goal_reached"
            break

        nearest_idx = find_nearest_index(path_xy, current_xy, start_index=max(0, path_idx))
        path_idx = max(path_idx, nearest_idx)
        deviation = compute_path_deviation(path_xy, current_xy, path_idx)
        nominal_target = get_lookahead_target(path_xy, path_idx, float(args.lookahead))
        nearest_obs = grid_map.min_obstacle_distance(current_xy[0], current_xy[1], max_search_m=30.0)
        min_obstacle = min(min_obstacle, nearest_obs)

        active_local = False
        target_xy = nominal_target
        if local_policy is not None:
            ctx = LocalPolicyContext(
                current_xy=current_xy,
                goal_xy=goal_xy,
                path_index=path_idx,
                path_deviation_m=deviation,
                nearest_obstacle_m=nearest_obs,
                current_target_xy=nominal_target,
                grid_map=grid_map,
            )
            if local_policy.should_activate(ctx):
                active_local = True
                local_policy_hits += 1
                override = local_policy.compute_override_target(ctx)
                if override is not None:
                    target_xy = override

                if now - last_replan_ts >= float(args.replan_cooldown_sec):
                    try:
                        path_xy = densify_path(
                            plan_path(planning_grid, current_xy, goal_xy, smooth=True),
                            step_m=float(args.path_densify_step_m),
                        )
                        path_idx = 0
                        replans += 1
                        last_replan_ts = now
                    except AStarPlanningError:
                        # Keep current path when replanning fails.
                        pass

        stuck = (now - last_progress_ts) >= float(args.stuck_replan_sec)
        need_replan = stuck or deviation > max(20.0, 2.0 * float(args.lookahead))
        if need_replan and (now - last_replan_ts) >= float(args.replan_cooldown_sec):
            try:
                path_xy = densify_path(
                    plan_path(planning_grid, current_xy, goal_xy, smooth=True),
                    step_m=float(args.path_densify_step_m),
                )
                path_idx = 0
                replans += 1
                last_replan_ts = now
                if stuck:
                    last_progress_ts = now
            except AStarPlanningError:
                pass

        speed_cmd = float(args.speed_mps)
        if args.adaptive_speed:
            speed_cmd = compute_adaptive_speed_mps(
                base_speed_mps=float(args.speed_mps),
                min_speed_mps=float(args.min_speed_mps),
                nearest_obstacle_m=float(nearest_obs),
                path_deviation_m=float(deviation),
                dist_goal_m=float(dist_goal),
                lookahead_m=float(args.lookahead),
                accept_radius_m=float(args.accept_radius),
                goal_brake_radius_m=float(args.goal_brake_radius_m),
                goal_brake_speed_mps=float(args.goal_brake_speed_mps),
            )
            if stuck:
                speed_cmd = max(float(args.min_speed_mps), 0.65 * speed_cmd)
        turn_angle_deg = compute_turn_angle_deg(path_xy, path_idx)
        speed_cmd = apply_turn_slowdown(
            speed_mps=float(speed_cmd),
            min_speed_mps=float(args.turn_slowdown_min_speed_mps),
            turn_angle_deg=float(turn_angle_deg),
            trigger_angle_deg=float(args.turn_slowdown_angle_deg),
        )

        desired_vx, desired_vy, yaw_rate_deg = compute_velocity_command(
            current_xy=current_xy,
            yaw_rad=yaw,
            target_xy=target_xy,
            speed_mps=float(speed_cmd),
        )
        vx, vy = limit_velocity_change(
            prev_vx=prev_vx_cmd,
            prev_vy=prev_vy_cmd,
            desired_vx=desired_vx,
            desired_vy=desired_vy,
            dt=float(args.dt),
            max_accel_mps2=float(args.max_accel_mps2),
        )
        prev_vx_cmd = float(vx)
        prev_vy_cmd = float(vy)
        if args.yaw_mode == "hold":
            yaw_rate_cmd = 0.0
        else:
            lim = abs(float(args.max_yaw_rate_deg))
            yaw_rate_cmd = max(-lim, min(lim, float(yaw_rate_deg)))

        if args.strict_altitude_lock:
            vz_ned = compute_vertical_velocity_ned(
                current_z_m=current_z,
                target_z_m=float(args.z),
                kp=float(args.altitude_vz_kp),
                max_abs_vz=float(args.altitude_vz_max),
            )
            client.moveByVelocityAsync(
                vx,
                vy,
                vz_ned,
                float(args.dt),
                drivetrain=airsim.DrivetrainType.MaxDegreeOfFreedom,
                yaw_mode=airsim.YawMode(is_rate=True, yaw_or_rate=yaw_rate_cmd),
                vehicle_name=args.vehicle_name,
            ).join()
        else:
            client.moveByVelocityZAsync(
                vx,
                vy,
                -float(args.z),
                float(args.dt),
                drivetrain=airsim.DrivetrainType.MaxDegreeOfFreedom,
                yaw_mode=airsim.YawMode(is_rate=True, yaw_or_rate=yaw_rate_cmd),
                vehicle_name=args.vehicle_name,
            ).join()
        maybe_enforce_constant_altitude(client, args)

        traj_rows.append(
            [
                round(elapsed, 3),
                current_xy[0],
                current_xy[1],
                current_z,
                dist_goal,
                deviation,
                nearest_obs,
                int(active_local),
                target_xy[0],
                target_xy[1],
                vx,
                vy,
                yaw_rate_cmd,
                z_err,
            ]
        )

    client.moveByVelocityZAsync(
        0.0,
        0.0,
        -float(args.z),
        0.5,
        drivetrain=airsim.DrivetrainType.MaxDegreeOfFreedom,
        yaw_mode=airsim.YawMode(is_rate=True, yaw_or_rate=0.0),
        vehicle_name=args.vehicle_name,
    ).join()
    maybe_enforce_constant_altitude(client, args)

    # Landing phase
    if args.landing:
        land(
            client=client,
            landing_z_m=args.landing_altitude,
            speed_mps=args.landing_speed,
            target_xy=goal_xy,
            vehicle_name=args.vehicle_name,
        )

    end_xyz, _ = get_current_xyz_yaw(client, vehicle_name=args.vehicle_name)
    end_xy = (end_xyz[0], end_xyz[1])
    final_distance = float(math.hypot(end_xy[0] - goal_xy[0], end_xy[1] - goal_xy[1]))
    runtime_sec = float(time.time() - started)

    run_dir = Path(args.log_root) / time.strftime("%Y%m%d_%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)

    write_csv(
        run_dir / "planned_path.csv",
        ["x", "y"],
        [[p[0], p[1]] for p in planned_path],
    )
    write_csv(
        run_dir / "trajectory.csv",
        [
            "t_sec",
            "x",
            "y",
            "z_m",
            "dist_goal_m",
            "path_deviation_m",
            "nearest_obstacle_m",
            "local_policy_active",
            "target_x",
            "target_y",
            "cmd_vx",
            "cmd_vy",
            "cmd_yaw_rate_deg",
            "altitude_error_m",
        ],
        traj_rows,
    )

    metrics: Dict[str, object] = {
        "success": success,
        "end_reason": end_reason,
        "runtime_sec": runtime_sec,
        "steps": len(traj_rows),
        "start_xy": [start_xy[0], start_xy[1]],
        "goal_xy": [goal_xy[0], goal_xy[1]],
        "final_xy": [end_xy[0], end_xy[1]],
        "final_z_m": end_xyz[2],
        "final_distance_to_goal_m": final_distance,
        "planned_waypoints": len(planned_path),
        "planned_length_m": path_length(planned_path),
        "min_obstacle_distance_m": (None if min_obstacle == float("inf") else float(min_obstacle)),
        "local_policy_hits": int(local_policy_hits),
        "replans": int(replans),
        "max_altitude_error_m": float(max_altitude_error),
        "altitude_corrections": int(altitude_corrections),
        "grid_path": str(grid_path.resolve()),
        "z_m": float(args.z),
        "resolution_m": float(args.resolution),
        "inflate_m": float(args.inflate),
        "planning_extra_inflate_m": float(planning_extra_inflate_m),
        "occupied_ratio": float(occupied_ratio),
        "args": vars(args),
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"[astar] finished: success={success}, reason={end_reason}, "
        f"final_distance={final_distance:.2f}m, max_alt_err={max_altitude_error:.2f}m, "
        f"alt_corrections={altitude_corrections}"
    )
    print(f"[astar] logs: {run_dir.resolve()}")
    return 0


_unguarded_main = main


def main() -> int:
    workspace = ROOT.parent
    sys.path.insert(0, str(workspace))
    from autms_runtime.control_lock import workspace_lock
    with workspace_lock(workspace):
        return _unguarded_main()


if __name__ == "__main__":
    raise SystemExit(main())
