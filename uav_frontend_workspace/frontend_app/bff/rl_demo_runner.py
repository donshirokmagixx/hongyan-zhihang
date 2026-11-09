import argparse
import json
import math
import os
import shutil
import sys
import time
from configparser import ConfigParser
from pathlib import Path

import numpy as np


CURRENT_DIR = Path(__file__).resolve().parent


def parse_args():
    parser = argparse.ArgumentParser(description="Headless RL demo runner for frontend integration.")
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--run-root", required=True)
    parser.add_argument("--config-template", required=True)
    parser.add_argument("--model-file", required=True)
    parser.add_argument("--mission-id", required=True)
    parser.add_argument("--goal-poi-id", required=True)
    parser.add_argument("--current-task-title", required=True)
    parser.add_argument("--start-x", required=True, type=float)
    parser.add_argument("--start-y", required=True, type=float)
    parser.add_argument("--goal-x", required=True, type=float)
    parser.add_argument("--goal-y", required=True, type=float)
    parser.add_argument("--cruise-z", required=True, type=float)
    parser.add_argument("--eval-eps", default=1, type=int)
    parser.add_argument("--land-after-success", action="store_true")
    return parser.parse_args()


def ensure_imports(repo_root: Path):
    sys.path.insert(0, str(repo_root))
    sys.path.insert(0, str(repo_root / "scripts"))
    import gym_env  # noqa: F401
    import gym
    import airsim
    from stable_baselines3 import PPO, SAC, TD3

    return gym, airsim, {"TD3": TD3, "SAC": SAC, "PPO": PPO}


def hardlink_or_copy(source: Path, target: Path):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        return
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def prepare_demo_config(args, run_root: Path):
    config = ConfigParser()
    config.read(args.config_template, encoding="utf-8")

    if not config.has_section("environment"):
        raise RuntimeError("Config template is missing [environment].")

    env = "environment"
    config.set(env, "city_random_route", "True")
    config.set(env, "city_sampling_mode", "rect")
    config.set(env, "city_min_start_goal_distance", "0")
    config.set(env, "city_sample_max_tries", "1")
    config.set(env, "city_start_x_min", str(args.start_x))
    config.set(env, "city_start_x_max", str(args.start_x))
    config.set(env, "city_start_y_min", str(args.start_y))
    config.set(env, "city_start_y_max", str(args.start_y))
    config.set(env, "city_goal_x_min", str(args.goal_x))
    config.set(env, "city_goal_x_max", str(args.goal_x))
    config.set(env, "city_goal_y_min", str(args.goal_y))
    config.set(env, "city_goal_y_max", str(args.goal_y))
    config.set(env, "city_start_z", "0.5")
    config.set(env, "reset_min_z", "0.5")
    config.set(env, "city_goal_z", str(args.cruise_z))
    config.set(env, "hold_altitude_z", str(args.cruise_z))
    config.set(env, "hold_altitude_tol", "2")
    config.set(env, "hold_altitude_mode", "p")
    config.set(env, "airsim_connect_retries", "40")
    config.set(env, "airsim_connect_wait_s", "1.0")
    config.set(env, "use_airsim_reset", "False")

    config_dir = run_root / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    config_path = config_dir / "config.ini"
    with config_path.open("w", encoding="utf-8") as handle:
        config.write(handle)
    return config, config_path


def emit_status(status_path: Path, payload: dict):
    payload["updatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())
    status_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"RL_STATUS:{json.dumps(payload, ensure_ascii=False)}", flush=True)


def sample_points(points, limit=180):
    if len(points) <= limit:
        return points
    stride = math.ceil(len(points) / limit)
    return points[::stride]


def to_point(values):
    return {
        "x": float(values[0]),
        "y": float(values[1]),
        "z": float(values[2]) if len(values) > 2 else 0.0,
    }


def save_numpy_outputs(run_root: Path, env_name: str, dynamic_name: str, payload: dict):
    eval_folder = run_root / f"eval_{payload['evalEpisodes']}_{env_name}_{dynamic_name}"
    eval_folder.mkdir(parents=True, exist_ok=True)

    np.save(eval_folder / "traj_eval.npy", np.array(payload["trajEpisodes"], dtype=object))
    np.save(eval_folder / "action_eval.npy", np.array(payload["actionEpisodes"], dtype=object))
    np.save(eval_folder / "state_eval.npy", np.array(payload["stateEpisodes"], dtype=object))
    np.save(eval_folder / "results.npy", np.array(payload["results"], dtype=float))

    return eval_folder


def load_model(algo_name: str, model_classes: dict, model_path: Path, env):
    if algo_name not in model_classes:
        raise RuntimeError(f"Unsupported RL algorithm for demo runner: {algo_name}")
    return model_classes[algo_name].load(str(model_path), env=env)


def run():
    args = parse_args()
    repo_root = Path(args.repo_root).resolve()
    run_root = Path(args.run_root).resolve()
    model_path = Path(args.model_file).resolve()
    run_root.mkdir(parents=True, exist_ok=True)
    status_path = run_root / "frontend_status.json"

    gym, airsim, model_classes = ensure_imports(repo_root)

    prepare_demo_config(args, run_root)
    hardlink_or_copy(model_path, run_root / "models" / "model_sb3.zip")

    config_path = run_root / "config" / "config.ini"
    config = ConfigParser()
    config.read(config_path, encoding="utf-8")

    emit_status(
        status_path,
        {
            "runId": run_root.name,
            "missionId": args.mission_id,
            "goalPoiId": args.goal_poi_id,
            "currentTaskTitle": args.current_task_title,
            "state": "starting",
            "note": "RL 演示任务已锁定，系统正在准备城市环境与固定目标航线。",
            "reportReady": False,
            "progress": 0.02,
            "currentPosition": None,
            "trajectoryPreview": [],
            "result": None,
        },
    )

    env = gym.make("airsim-env-v0")
    env.set_config(config)
    algo_name = config.get("options", "algo")
    model = load_model(algo_name, model_classes, run_root / "models" / "model_sb3.zip", env)
    env.model = model

    emit_status(
        status_path,
        {
            "runId": run_root.name,
            "missionId": args.mission_id,
            "goalPoiId": args.goal_poi_id,
            "currentTaskTitle": args.current_task_title,
            "state": "ground_ready",
            "note": "飞行器已完成地面就绪检查，等待进入起飞与爬升流程。",
            "reportReady": False,
            "progress": 0.08,
            "currentPosition": None,
            "trajectoryPreview": [],
            "result": None,
        },
    )

    emit_status(
        status_path,
        {
            "runId": run_root.name,
            "missionId": args.mission_id,
            "goalPoiId": args.goal_poi_id,
            "currentTaskTitle": args.current_task_title,
            "state": "takeoff",
            "note": "飞行器正在起飞，系统将自动建立演示所需的巡航高度。",
            "reportReady": False,
            "progress": 0.14,
            "currentPosition": None,
            "trajectoryPreview": [],
            "result": None,
        },
    )

    obs = env.reset()
    initial_position = env.dynamic_model.get_position()

    emit_status(
        status_path,
        {
            "runId": run_root.name,
            "missionId": args.mission_id,
            "goalPoiId": args.goal_poi_id,
            "currentTaskTitle": args.current_task_title,
            "state": "climb_to_cruise",
            "note": "飞行器已离地，正在稳定到任务巡航高度。",
            "reportReady": False,
            "progress": 0.24,
            "currentPosition": to_point(initial_position),
            "trajectoryPreview": [to_point(initial_position)],
            "result": None,
        },
    )

    actual_start = list(env.dynamic_model.start_position)
    actual_goal = list(env.dynamic_model.goal_position)
    initial_goal_distance = max(env.dynamic_model.get_distance_to_goal_2d(), 1.0)
    traj_list_all = []
    action_list_all = []
    state_list_all = []
    reward_sum = []
    episode_successes = []
    episode_crashes = []
    success_step_nums = []
    start_wall = time.monotonic()
    last_status_emit = start_wall
    latest_points = [initial_position]
    min_clearance = float("inf")
    final_distance = initial_goal_distance
    final_position = initial_position
    episode_num = 0

    while episode_num < args.eval_eps:
        episode_reward = 0.0
        traj_list = []
        action_list = []
        state_raw_list = []
        step_num = 0

        while True:
            action, _ = model.predict(obs, deterministic=True)
            new_obs, reward, done, info = env.step(action)

            step_num += 1
            position = env.dynamic_model.get_position()
            distance_now = env.dynamic_model.get_distance_to_goal_2d()
            final_distance = float(distance_now)
            final_position = position
            traj_list.append(position)
            action_list.append(action)
            state_raw_list.append(np.copy(env.dynamic_model.state_raw))
            latest_points.append(position)
            min_clearance = min(min_clearance, float(env.min_distance_to_obstacles))
            episode_reward += float(reward)
            obs = new_obs

            now = time.monotonic()
            if now - last_status_emit >= 0.8:
                progress = max(0.28, min(0.92, 1.0 - (distance_now / initial_goal_distance)))
                emit_status(
                    status_path,
                    {
                        "runId": run_root.name,
                        "missionId": args.mission_id,
                        "goalPoiId": args.goal_poi_id,
                        "currentTaskTitle": args.current_task_title,
                        "state": "rl_cruise",
                        "note": "策略正在接管城市主航段，并持续根据环境反馈修正航迹。",
                        "reportReady": False,
                        "progress": progress,
                        "currentPosition": to_point(position),
                        "trajectoryPreview": [to_point(point) for point in sample_points(latest_points)],
                        "result": None,
                    },
                )
                last_status_emit = now

            if done:
                is_success = bool(info.get("is_success"))
                is_crash = bool(info.get("is_crash"))
                outcome_flag = 1 if is_success else 2 if is_crash else 3
                traj_list.append(outcome_flag)
                action_list.append(outcome_flag)
                traj_list_all.append(traj_list)
                action_list_all.append(action_list)
                state_list_all.append(state_raw_list)
                reward_sum.append(episode_reward)
                episode_successes.append(1.0 if is_success else 0.0)
                episode_crashes.append(1.0 if is_crash else 0.0)
                if is_success:
                    success_step_nums.append(info.get("step_num", step_num))
                episode_num += 1
                break

        break

    runtime_sec = time.monotonic() - start_wall
    crash = bool(episode_crashes and episode_crashes[0] > 0)
    success = bool(episode_successes and episode_successes[0] > 0 and not crash)
    step_count = len([point for point in traj_list_all[0] if not isinstance(point, (int, float, np.integer, np.floating))])

    emit_status(
        status_path,
        {
            "runId": run_root.name,
            "missionId": args.mission_id,
            "goalPoiId": args.goal_poi_id,
            "currentTaskTitle": args.current_task_title,
            "state": "goal_reached" if success else "failed",
            "note": "系统已完成主体巡航，正在整理本次任务结果。" if success else "本次 RL 演示未完成既定任务，系统正在保留结果记录。",
            "reportReady": False,
            "progress": 0.96 if success else 0.72,
            "currentPosition": to_point(final_position),
            "trajectoryPreview": [to_point(point) for point in sample_points(latest_points)],
            "result": None,
        },
    )

    landing_note = None
    if success and args.land_after_success:
        emit_status(
            status_path,
            {
                "runId": run_root.name,
                "missionId": args.mission_id,
                "goalPoiId": args.goal_poi_id,
                "currentTaskTitle": args.current_task_title,
                "state": "scripted_landing",
                "note": "系统正在执行脚本降落，准备完成本次城市演示收尾。",
                "reportReady": False,
                "progress": 0.99,
                "currentPosition": to_point(final_position),
                "trajectoryPreview": [to_point(point) for point in sample_points(latest_points)],
                "result": None,
            },
        )
        try:
            client = env.dynamic_model.client
            client.simPause(False)
            client.moveToZAsync(-2, 1).join()
            client.landAsync().join()
            landing_note = "脚本降落已完成，本次 RL 演示已形成完整执行闭环。"
            final_position = env.dynamic_model.get_position()
        except Exception as error:  # pragma: no cover - runtime dependent
            landing_note = f"脚本降落已尝试执行，当前演示结果已保留。({error})"

    results = [
        float(np.mean(reward_sum)) if reward_sum else 0.0,
        float(np.mean(episode_successes)) if episode_successes else 0.0,
        float(np.mean(episode_crashes)) if episode_crashes else 0.0,
        float(np.mean(success_step_nums)) if success_step_nums else 0.0,
    ]

    env_name = config.get("options", "env_name")
    dynamic_name = config.get("options", "dynamic_name")
    save_payload = {
        "evalEpisodes": args.eval_eps,
        "trajEpisodes": traj_list_all,
        "actionEpisodes": action_list_all,
        "stateEpisodes": state_list_all,
        "results": results,
    }
    eval_folder = save_numpy_outputs(run_root, env_name, dynamic_name, save_payload)

    actual_points = [to_point(point) for point in sample_points([point for point in traj_list_all[0] if not isinstance(point, (int, float, np.integer, np.floating))])]
    final_summary = {
        "runId": run_root.name,
        "missionId": args.mission_id,
        "goalPoiId": args.goal_poi_id,
        "currentTaskTitle": args.current_task_title,
        "success": success,
        "crashed": crash,
        "runtimeSec": float(runtime_sec),
        "rewardMean": float(results[0]),
        "successRate": float(results[1]),
        "crashRate": float(results[2]),
        "averageSuccessStepNum": float(results[3]),
        "stepCount": int(step_count),
        "minObstacleDistanceM": float(min_clearance if math.isfinite(min_clearance) else 0.0),
        "finalDistanceToGoalM": float(final_distance),
        "cruiseAltitudeM": float(args.cruise_z),
        "startPoint": {"x": float(actual_start[0]), "y": float(actual_start[1]), "z": float(actual_start[2])},
        "goalPoint": {"x": float(actual_goal[0]), "y": float(actual_goal[1]), "z": float(actual_goal[2])},
        "plannedPath": {
            "points": [
                {"x": float(actual_start[0]), "y": float(actual_start[1]), "z": float(actual_goal[2])},
                {"x": float(actual_goal[0]), "y": float(actual_goal[1]), "z": float(actual_goal[2])},
            ],
            "pointCount": 2,
        },
        "actualPath": {
            "points": actual_points,
            "pointCount": len(actual_points),
        },
        "livePoint": to_point(final_position),
        "sourcePath": str(run_root).replace("\\", "/"),
        "trajectoryPath": str((eval_folder / "traj_eval.npy").resolve()).replace("\\", "/"),
        "statePath": str((eval_folder / "state_eval.npy").resolve()).replace("\\", "/"),
        "resultsPath": str((eval_folder / "results.npy").resolve()).replace("\\", "/"),
        "landingNote": landing_note,
    }

    summary_path = run_root / "frontend_summary.json"
    summary_path.write_text(json.dumps(final_summary, ensure_ascii=False, indent=2), encoding="utf-8")

    emit_status(
        status_path,
        {
            "runId": run_root.name,
            "missionId": args.mission_id,
            "goalPoiId": args.goal_poi_id,
            "currentTaskTitle": args.current_task_title,
            "state": "completed" if success else "failed",
            "note": landing_note
            or (
                "本次 RL 演示已完成，结果正在回写到任务报告页。"
                if success
                else "本次 RL 演示已结束，系统已保留当前任务结果以便复盘。"
            ),
            "reportReady": True,
            "progress": 1.0 if success else 0.76,
            "currentPosition": to_point(final_position),
            "trajectoryPreview": actual_points,
            "result": final_summary,
        },
    )

    print(json.dumps({"ok": True, "summaryPath": str(summary_path)}, ensure_ascii=False), flush=True)


_unguarded_run = run


def run():
    workspace = CURRENT_DIR.parents[2]
    sys.path.insert(0, str(workspace))
    from autms_runtime.control_lock import workspace_lock
    with workspace_lock(workspace):
        return _unguarded_run()


if __name__ == "__main__":
    try:
        run()
    except KeyboardInterrupt:
        print("RL_STATUS:{\"state\":\"stopped\",\"note\":\"RL 演示已由外部终止。\",\"reportReady\":false}", flush=True)
        raise
    except Exception as error:
        print(
            "RL_STATUS:" + json.dumps(
                {
                    "state": "failed",
                    "note": f"RL 演示未能完成启动：{error}",
                    "reportReady": False,
                    "result": None,
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        raise
