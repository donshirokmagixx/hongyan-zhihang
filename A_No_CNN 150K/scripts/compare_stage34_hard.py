import argparse
import json
import time
from configparser import ConfigParser
from pathlib import Path

import gym
import gym_env
from stable_baselines3 import SAC

from utils.runtime_overrides import apply_training_runtime_overrides


DEFAULT_EPISODES = 2
MIN_DIST = 200.0
MAX_DIST = 250.0
LOS_RATIO = 0.35

CANDIDATES = [
    {
        "name": "Stage3_260k",
        "run_dir": Path(r"logs/SimpleAvoid/2026_03_04_19_08_Multirotor_No_CNN_SAC"),
        "model": Path(r"logs/SimpleAvoid/2026_03_04_19_08_Multirotor_No_CNN_SAC/models/model_checkpoint_260000_steps.zip"),
    },
    {
        "name": "Stage4_380k",
        "run_dir": Path(r"logs/SimpleAvoid/2026_03_05_18_24_Multirotor_No_CNN_SAC"),
        "model": Path(r"logs/SimpleAvoid/2026_03_05_18_24_Multirotor_No_CNN_SAC/models/model_checkpoint_380000_steps.zip"),
    },
]


def evaluate_one(config_path: Path, model_path: Path, episodes: int) -> dict:
    cfg = ConfigParser()
    cfg.read(config_path, encoding="utf-8")
    if not cfg.has_section("goal_sampling"):
        cfg.add_section("goal_sampling")

    cfg.set("goal_sampling", "enable_goal_sampling_guard", "true")
    cfg.set("goal_sampling", "apply_env_name", cfg.get("options", "env_name", fallback="SimpleAvoid"))
    cfg.set("goal_sampling", "min_goal_distance_m", str(MIN_DIST))
    cfg.set("goal_sampling", "max_goal_distance_m", str(MAX_DIST))
    cfg.set("goal_sampling", "require_line_of_sight", "true")
    cfg.set("goal_sampling", "line_of_sight_enforce_ratio", str(LOS_RATIO))
    cfg.set("goal_sampling", "require_collision_free_probe", "true")
    cfg.set("goal_sampling", "goal_sampling_max_attempts", "160")
    cfg.set("goal_sampling", "sync_workspace_xy_with_goal_max_distance", "true")
    cfg.set("goal_sampling", "workspace_xy_padding_m", "40.0")
    cfg.set("goal_sampling", "log_every_n_resets", "0")

    env = gym.make("airsim-env-v0")
    env.set_config(cfg)
    apply_training_runtime_overrides(cfg, env)
    model = SAC.load(str(model_path), env=env, device="cpu")

    succ = 0
    crash = 0
    oow = 0
    timeout = 0
    total_steps = 0
    total_reward = 0.0

    for ep in range(episodes):
        obs = env.reset()
        done = False
        ep_steps = 0
        ep_reward = 0.0
        info = {}
        while not done:
            action, _ = model.predict(obs, deterministic=True)
            obs, reward, done, info = env.step(action)
            ep_steps += 1
            ep_reward += float(reward)

        is_success = bool(info.get("is_success", False))
        is_crash = bool(info.get("is_crash", False))
        is_oow = bool(info.get("is_not_in_workspace", False))
        succ += int(is_success)
        crash += int(is_crash)
        oow += int(is_oow)
        if not is_success and not is_crash and not is_oow:
            timeout += 1
        total_steps += ep_steps
        total_reward += ep_reward
        print(
            f"ep={ep + 1}/{episodes} success={is_success} crash={is_crash} "
            f"oow={is_oow} steps={ep_steps} reward={ep_reward:.2f}",
            flush=True,
        )

    env.close()

    return {
        "episodes": episodes,
        "success_rate": succ / episodes,
        "crash_rate": crash / episodes,
        "out_workspace_rate": oow / episodes,
        "timeout_rate": timeout / episodes,
        "avg_steps": total_steps / episodes,
        "avg_reward": total_reward / episodes,
    }


def main():
    parser = argparse.ArgumentParser(description="Compare stage-3 vs stage-4 checkpoints on hard setting.")
    parser.add_argument("--episodes", type=int, default=DEFAULT_EPISODES, help="Episodes per candidate.")
    args = parser.parse_args()

    report = {
        "evaluated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "scenario": {
            "name": "Hard",
            "distance_range_m": [MIN_DIST, MAX_DIST],
            "los_ratio": LOS_RATIO,
            "episodes": args.episodes,
        },
        "results": [],
    }

    for cand in CANDIDATES:
        print(f"===== {cand['name']} =====", flush=True)
        config_path = cand["run_dir"] / "config" / "config.ini"
        model_path = cand["model"]
        if not config_path.exists():
            raise FileNotFoundError(config_path)
        if not model_path.exists():
            raise FileNotFoundError(model_path)

        metrics = evaluate_one(config_path, model_path, args.episodes)
        result = {
            "name": cand["name"],
            "run_dir": str(cand["run_dir"].resolve()),
            "model": str(model_path.resolve()),
            **metrics,
        }
        report["results"].append(result)
        print("MODEL_SUMMARY", json.dumps(result, ensure_ascii=False), flush=True)

    ranking = sorted(
        report["results"],
        key=lambda x: (x["success_rate"], -x["timeout_rate"], -x["crash_rate"], x["avg_reward"]),
        reverse=True,
    )
    report["best"] = ranking[0]

    out_dir = Path("logs/model_comparison")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"stage34_hard_compare_{int(time.time())}.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("BEST", json.dumps(report["best"], ensure_ascii=False), flush=True)
    print("REPORT_PATH", str(out_path.resolve()), flush=True)


if __name__ == "__main__":
    main()
