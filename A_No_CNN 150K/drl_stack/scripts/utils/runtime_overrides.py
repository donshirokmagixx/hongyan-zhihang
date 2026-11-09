import math
import random
from typing import Any, Dict, List, Tuple

import airsim


def _get_base_env(env: Any) -> Any:
    return getattr(env, "unwrapped", env)


def _is_multirotor_2d(cfg: Any, target_env_name: str) -> Tuple[bool, str]:
    env_name = cfg.get("options", "env_name", fallback="")
    dynamic_name = cfg.get("options", "dynamic_name", fallback="")
    navigation_3d = cfg.getboolean("options", "navigation_3d", fallback=False)

    if env_name != target_env_name:
        return False, f"env_name={env_name} != {target_env_name}"
    if dynamic_name != "Multirotor":
        return False, f"dynamic_name={dynamic_name} is not Multirotor"
    if navigation_3d:
        return False, "navigation_3d=True"
    return True, "ok"


def _goal_in_xy_workspace(env: Any, gx: float, gy: float, margin: float) -> bool:
    if not hasattr(env, "work_space_x") or not hasattr(env, "work_space_y"):
        return True
    wsx = getattr(env, "work_space_x", None)
    wsy = getattr(env, "work_space_y", None)
    if not (isinstance(wsx, list) and len(wsx) >= 2 and isinstance(wsy, list) and len(wsy) >= 2):
        return True
    return (
        gx >= wsx[0] + margin
        and gx <= wsx[1] - margin
        and gy >= wsy[0] + margin
        and gy <= wsy[1] - margin
    )


def _probe_goal_collision(client: Any, gx: float, gy: float, gz: float) -> bool:
    old_pose = client.simGetVehiclePose()
    try:
        probe_pose = client.simGetVehiclePose()
        probe_pose.position.x_val = float(gx)
        probe_pose.position.y_val = float(gy)
        probe_pose.position.z_val = float(-gz)
        client.simSetVehiclePose(probe_pose, True)
        return bool(client.simGetCollisionInfo().has_collided)
    finally:
        client.simSetVehiclePose(old_pose, True)


def _probe_line_of_sight(
    client: Any, start_xyz: List[float], goal_xyz: List[float]
) -> bool:
    if not hasattr(client, "simTestLineOfSightBetweenPoints"):
        return True
    start = airsim.Vector3r(float(start_xyz[0]), float(start_xyz[1]), float(-start_xyz[2]))
    goal = airsim.Vector3r(float(goal_xyz[0]), float(goal_xyz[1]), float(-goal_xyz[2]))
    return bool(client.simTestLineOfSightBetweenPoints(start, goal))


def _install_goal_sampling_guard(cfg: Any, env: Any, prefix: str) -> None:
    section = "goal_sampling"
    if not cfg.has_section(section):
        print(f"{prefix} goal_guard skip: [{section}] not found.")
        return

    enabled = cfg.getboolean(section, "enable_goal_sampling_guard", fallback=False)
    if not enabled:
        print(f"{prefix} goal_guard skip: enable_goal_sampling_guard=False.")
        return

    target_env_name = cfg.get(section, "apply_env_name", fallback="SimpleAvoid")
    ok, reason = _is_multirotor_2d(cfg, target_env_name)
    if not ok:
        print(f"{prefix} goal_guard skip: {reason}.")
        return

    base_env = _get_base_env(env)
    dynamic_model = getattr(base_env, "dynamic_model", None)
    if dynamic_model is None or not hasattr(dynamic_model, "update_goal_pose"):
        print(f"{prefix} goal_guard skip: dynamic_model.update_goal_pose not found.")
        return
    if getattr(dynamic_model, "_goal_sampling_guard_installed", False):
        return

    min_distance = cfg.getfloat(section, "min_goal_distance_m", fallback=45.0)
    max_distance = cfg.getfloat(section, "max_goal_distance_m", fallback=85.0)
    if max_distance < min_distance:
        min_distance, max_distance = max_distance, min_distance

    max_attempts = cfg.getint(section, "goal_sampling_max_attempts", fallback=40)
    xy_margin = cfg.getfloat(section, "goal_candidate_xy_margin_m", fallback=2.0)
    require_los = cfg.getboolean(section, "require_line_of_sight", fallback=True)
    los_ratio_default = 1.0 if require_los else 0.0
    los_enforce_ratio = cfg.getfloat(
        section, "line_of_sight_enforce_ratio", fallback=los_ratio_default
    )
    los_enforce_ratio = min(1.0, max(0.0, los_enforce_ratio))
    require_collision_free = cfg.getboolean(
        section, "require_collision_free_probe", fallback=True
    )
    sync_workspace_xy = cfg.getboolean(
        section, "sync_workspace_xy_with_goal_max_distance", fallback=False
    )
    workspace_xy_padding = max(
        0.0, cfg.getfloat(section, "workspace_xy_padding_m", fallback=10.0)
    )
    log_every_n = cfg.getint(section, "log_every_n_resets", fallback=0)

    if (
        sync_workspace_xy
        and hasattr(base_env, "work_space_x")
        and hasattr(base_env, "work_space_y")
        and isinstance(getattr(base_env, "work_space_x", None), list)
        and isinstance(getattr(base_env, "work_space_y", None), list)
        and len(base_env.work_space_x) >= 2
        and len(base_env.work_space_y) >= 2
        and hasattr(dynamic_model, "start_position")
        and isinstance(dynamic_model.start_position, list)
        and len(dynamic_model.start_position) >= 2
    ):
        sx, sy = float(dynamic_model.start_position[0]), float(dynamic_model.start_position[1])
        span = max_distance + workspace_xy_padding
        old_workspace_xy = [list(base_env.work_space_x), list(base_env.work_space_y)]
        base_env.work_space_x[0] = min(base_env.work_space_x[0], sx - span)
        base_env.work_space_x[1] = max(base_env.work_space_x[1], sx + span)
        base_env.work_space_y[0] = min(base_env.work_space_y[0], sy - span)
        base_env.work_space_y[1] = max(base_env.work_space_y[1], sy + span)
        print(
            f"{prefix} goal_guard workspace_xy expanded: "
            f"x {old_workspace_xy[0]}->{base_env.work_space_x}, "
            f"y {old_workspace_xy[1]}->{base_env.work_space_y}"
        )

    original_update_goal_pose = dynamic_model.update_goal_pose
    client = dynamic_model.client

    def guarded_update_goal_pose() -> None:
        start_position = dynamic_model.start_position
        sx, sy, sz = start_position
        reject_reasons: Dict[str, int] = {}
        enforce_los_this_reset = require_los and (random.random() < los_enforce_ratio)

        for attempt in range(1, max_attempts + 1):
            distance = random.uniform(min_distance, max_distance)
            angle = random.uniform(-math.pi, math.pi)
            gx = sx + distance * math.cos(angle)
            gy = sy + distance * math.sin(angle)
            gz = sz

            if not _goal_in_xy_workspace(base_env, gx, gy, xy_margin):
                reject_reasons["workspace_xy"] = reject_reasons.get("workspace_xy", 0) + 1
                continue

            if enforce_los_this_reset and not _probe_line_of_sight(
                client, [sx, sy, sz], [gx, gy, gz]
            ):
                reject_reasons["line_of_sight"] = reject_reasons.get("line_of_sight", 0) + 1
                continue

            if require_collision_free and _probe_goal_collision(client, gx, gy, gz):
                reject_reasons["collision"] = reject_reasons.get("collision", 0) + 1
                continue

            dynamic_model.goal_position[0] = gx
            dynamic_model.goal_position[1] = gy
            dynamic_model.goal_position[2] = gz
            dynamic_model.goal_distance = distance
            dynamic_model._goal_sampling_guard_counter += 1
            dynamic_model._goal_sampling_guard_last = {
                "attempt": attempt,
                "goal_position": [gx, gy, gz],
                "distance": distance,
                "enforce_los_this_reset": enforce_los_this_reset,
            }

            if log_every_n > 0 and dynamic_model._goal_sampling_guard_counter % log_every_n == 0:
                print(
                    f"{prefix} goal_guard stats: reset={dynamic_model._goal_sampling_guard_counter}, "
                    f"distance={distance:.2f}, goal=({gx:.2f},{gy:.2f},{gz:.2f}), "
                    f"enforce_los={enforce_los_this_reset}, rejected={reject_reasons}"
                )
            return

        original_update_goal_pose()
        dynamic_model._goal_sampling_guard_counter += 1
        dynamic_model._goal_sampling_guard_last = {
            "fallback": True,
            "enforce_los_this_reset": enforce_los_this_reset,
            "rejected": reject_reasons,
        }
        print(
            f"{prefix} goal_guard fallback: attempts={max_attempts}, "
            f"enforce_los={enforce_los_this_reset}, rejected={reject_reasons}"
        )

    dynamic_model.update_goal_pose = guarded_update_goal_pose
    dynamic_model._goal_sampling_guard_installed = True
    dynamic_model._goal_sampling_guard_counter = 0
    dynamic_model._goal_sampling_guard_original_update_goal_pose = original_update_goal_pose

    print(
        f"{prefix} goal_guard installed: env={target_env_name}, "
        f"distance_range=[{min_distance},{max_distance}], "
        f"attempts={max_attempts}, los={require_los}, "
        f"los_ratio={los_enforce_ratio}, collision_probe={require_collision_free}"
    )


def _apply_fixed_altitude_override(cfg: Any, env: Any, prefix: str) -> None:
    section = "training_runtime"
    if not cfg.has_section(section):
        print(f"{prefix} altitude skip: [{section}] not found.")
        return

    enabled = cfg.getboolean(section, "enable_fixed_altitude_override", fallback=False)
    if not enabled:
        print(f"{prefix} altitude skip: enable_fixed_altitude_override=False.")
        return

    target_env_name = cfg.get(section, "apply_env_name", fallback="SimpleAvoid")
    ok, reason = _is_multirotor_2d(cfg, target_env_name)
    if not ok:
        print(f"{prefix} altitude skip: {reason}.")
        return

    fixed_altitude_m = cfg.getfloat(section, "fixed_altitude_m", fallback=40.0)
    workspace_margin = cfg.getfloat(section, "workspace_z_upper_margin_m", fallback=20.0)

    base_env = _get_base_env(env)
    dynamic_model = getattr(base_env, "dynamic_model", None)
    if dynamic_model is None or not hasattr(dynamic_model, "start_position"):
        print(f"{prefix} altitude skip: env.dynamic_model.start_position not found.")
        return

    start_position = dynamic_model.start_position
    if not isinstance(start_position, list) or len(start_position) < 3:
        print(f"{prefix} altitude skip: invalid start_position={start_position}.")
        return

    old_start_alt = start_position[2]
    dynamic_model.start_position[2] = fixed_altitude_m

    old_goal_alt = None
    if hasattr(dynamic_model, "goal_position"):
        goal_position = dynamic_model.goal_position
        if isinstance(goal_position, list) and len(goal_position) >= 3:
            old_goal_alt = goal_position[2]
            dynamic_model.goal_position[2] = fixed_altitude_m

    old_workspace = getattr(base_env, "work_space_z", None)
    if isinstance(old_workspace, list) and len(old_workspace) >= 2:
        workspace_lower = cfg.getfloat(
            section, "workspace_z_lower_bound_m", fallback=float(base_env.work_space_z[0])
        )
        base_env.work_space_z[0] = workspace_lower
        base_env.work_space_z[1] = max(base_env.work_space_z[1], fixed_altitude_m + workspace_margin)

    old_max_episode_steps = getattr(base_env, "max_episode_steps", None)
    max_episode_steps_override = cfg.getint(section, "max_episode_steps_override", fallback=0)
    if isinstance(old_max_episode_steps, int) and max_episode_steps_override > 0:
        base_env.max_episode_steps = max_episode_steps_override

    print(
        f"{prefix} altitude applied: "
        f"start_z {old_start_alt}->{dynamic_model.start_position[2]}, "
        f"goal_z {old_goal_alt}->{getattr(dynamic_model, 'goal_position', [None, None, None])[2]}, "
        f"work_space_z={getattr(base_env, 'work_space_z', None)}, "
        f"max_episode_steps {old_max_episode_steps}->{getattr(base_env, 'max_episode_steps', None)}"
    )


def _sync_altitude_targets(dynamic_model: Any, fixed_altitude_m: float) -> None:
    if hasattr(dynamic_model, "start_position"):
        start_position = getattr(dynamic_model, "start_position", None)
        if isinstance(start_position, list) and len(start_position) >= 3:
            start_position[2] = fixed_altitude_m
    if hasattr(dynamic_model, "goal_position"):
        goal_position = getattr(dynamic_model, "goal_position", None)
        if isinstance(goal_position, list) and len(goal_position) >= 3:
            goal_position[2] = fixed_altitude_m


def _correct_vehicle_altitude(
    dynamic_model: Any,
    fixed_altitude_m: float,
    correction_tolerance_m: float,
    correction_speed_mps: float,
    log_every_n: int,
    prefix: str,
) -> None:
    client = getattr(dynamic_model, "client", None)
    if client is None or not hasattr(client, "simGetVehiclePose"):
        return

    try:
        pose = client.simGetVehiclePose()
        current_altitude_m = -float(pose.position.z_val)
        if abs(current_altitude_m - fixed_altitude_m) <= correction_tolerance_m:
            return

        if hasattr(client, "simPause"):
            client.simPause(False)
        if hasattr(client, "moveToZAsync"):
            client.moveToZAsync(-fixed_altitude_m, correction_speed_mps).join()
        if hasattr(client, "simPause"):
            client.simPause(True)

        dynamic_model._constant_altitude_lock_corrections += 1
        if (
            log_every_n > 0
            and dynamic_model._constant_altitude_lock_corrections % log_every_n == 0
        ):
            print(
                f"{prefix} altitude_lock corrected: "
                f"current_z={current_altitude_m:.3f}, target_z={fixed_altitude_m:.3f}, "
                f"count={dynamic_model._constant_altitude_lock_corrections}"
            )
    except Exception as exc:
        print(f"{prefix} altitude_lock correction warning: {exc}")


def _install_constant_altitude_lock(cfg: Any, env: Any, prefix: str) -> None:
    section = "training_runtime"
    if not cfg.has_section(section):
        print(f"{prefix} altitude_lock skip: [{section}] not found.")
        return

    fixed_altitude_enabled = cfg.getboolean(
        section, "enable_fixed_altitude_override", fallback=False
    )
    if not fixed_altitude_enabled:
        print(f"{prefix} altitude_lock skip: enable_fixed_altitude_override=False.")
        return

    lock_enabled = cfg.getboolean(section, "enable_constant_altitude_lock", fallback=True)
    if not lock_enabled:
        print(f"{prefix} altitude_lock skip: enable_constant_altitude_lock=False.")
        return

    target_env_name = cfg.get(section, "apply_env_name", fallback="SimpleAvoid")
    ok, reason = _is_multirotor_2d(cfg, target_env_name)
    if not ok:
        print(f"{prefix} altitude_lock skip: {reason}.")
        return

    base_env = _get_base_env(env)
    dynamic_model = getattr(base_env, "dynamic_model", None)
    if dynamic_model is None:
        print(f"{prefix} altitude_lock skip: env.dynamic_model not found.")
        return
    if getattr(dynamic_model, "_constant_altitude_lock_installed", False):
        return

    fixed_altitude_m = cfg.getfloat(section, "fixed_altitude_m", fallback=40.0)
    correction_tolerance_m = max(
        0.0, cfg.getfloat(section, "altitude_correction_tolerance_m", fallback=0.15)
    )
    correction_speed_mps = max(
        0.1, cfg.getfloat(section, "altitude_correction_speed_mps", fallback=2.0)
    )
    log_every_n = cfg.getint(section, "altitude_correction_log_every_n", fallback=0)

    original_get_position = getattr(dynamic_model, "get_position", None)
    if not callable(original_get_position):
        print(f"{prefix} altitude_lock skip: dynamic_model.get_position not callable.")
        return

    def locked_get_position():
        position = original_get_position()
        if isinstance(position, (list, tuple)) and len(position) >= 3:
            position = list(position)
            position[2] = fixed_altitude_m
        return position

    dynamic_model._constant_altitude_lock_corrections = 0
    dynamic_model._constant_altitude_lock_original_get_position = original_get_position
    dynamic_model.get_position = locked_get_position

    original_reset = getattr(dynamic_model, "reset", None)
    if callable(original_reset):

        def locked_reset():
            _sync_altitude_targets(dynamic_model, fixed_altitude_m)
            original_reset()
            _sync_altitude_targets(dynamic_model, fixed_altitude_m)
            _correct_vehicle_altitude(
                dynamic_model=dynamic_model,
                fixed_altitude_m=fixed_altitude_m,
                correction_tolerance_m=correction_tolerance_m,
                correction_speed_mps=correction_speed_mps,
                log_every_n=log_every_n,
                prefix=prefix,
            )

        dynamic_model._constant_altitude_lock_original_reset = original_reset
        dynamic_model.reset = locked_reset

    original_set_action = getattr(dynamic_model, "set_action", None)
    if callable(original_set_action):

        def locked_set_action(action):
            _sync_altitude_targets(dynamic_model, fixed_altitude_m)
            original_set_action(action)
            _correct_vehicle_altitude(
                dynamic_model=dynamic_model,
                fixed_altitude_m=fixed_altitude_m,
                correction_tolerance_m=correction_tolerance_m,
                correction_speed_mps=correction_speed_mps,
                log_every_n=log_every_n,
                prefix=prefix,
            )

        dynamic_model._constant_altitude_lock_original_set_action = original_set_action
        dynamic_model.set_action = locked_set_action

    dynamic_model._constant_altitude_lock_installed = True
    print(
        f"{prefix} altitude_lock installed: "
        f"target_z={fixed_altitude_m}, tolerance={correction_tolerance_m}, "
        f"speed={correction_speed_mps}"
    )


def apply_training_runtime_overrides(cfg: Any, env: Any) -> None:
    """
    Apply runtime-only training overrides.

    This function intentionally does NOT read/write AirSim global settings
    (e.g. ClockSpeed in Documents/AirSim/settings.json).
    """
    prefix = "[runtime_overrides]"
    if cfg is None or env is None:
        print(f"{prefix} skip: cfg or env is None.")
        return

    _apply_fixed_altitude_override(cfg, env, prefix)
    _install_constant_altitude_lock(cfg, env, prefix)
    _install_goal_sampling_guard(cfg, env, prefix)
