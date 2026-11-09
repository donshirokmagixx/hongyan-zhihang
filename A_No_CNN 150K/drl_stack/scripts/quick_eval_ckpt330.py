import json
import time
from configparser import ConfigParser
from pathlib import Path

import gym
import gym_env
from stable_baselines3 import SAC

from utils.runtime_overrides import apply_training_runtime_overrides


RUN_DIR = Path(r"logs/SimpleAvoid/2026_03_04_22_06_Multirotor_No_CNN_SAC")
CONFIG_PATH = RUN_DIR / "config" / "config.ini"
MODEL_PATH = RUN_DIR / "models" / "model_checkpoint_330000_steps.zip"
EPISODES_PER_BUCKET = 3

SCENARIOS = [
    ("Easy", 80.0, 120.0, 1.0),
    ("Medium", 120.0, 200.0, 0.7),
    ("Hard", 200.0, 250.0, 0.35),
]


def run_eval(name: str, min_d: float, max_d: float, los_ratio: float) -> dict:
    cfg = ConfigParser()
    cfg.read(CONFIG_PATH, encoding="utf-8")

    if not cfg.has_section("goal_sampling"):
        cfg.add_section("goal_sampling")

    cfg.set("goal_sampling", "enable_goal_sampling_guard", "true")
    cfg.set("goal_sampling", "apply_env_name", cfg.get("options", "env_name", fallback="SimpleAvoid"))
    cfg.set("goal_sampling", "min_goal_distance_m", str(min_d))
    cfg.set("goal_sampling", "max_goal_distance_m", str(max_d))
    cfg.set("goal_sampling", "require_line_of_sight", "true")
    cfg.set("goal_sampling", "line_of_sight_enforce_ratio", str(los_ratio))
    cfg.set("goal_sampling", "require_collision_free_probe", "true")
    cfg.set("goal_sampling", "goal_sampling_max_attempts", "160")
    cfg.set("goal_sampling", "sync_workspace_xy_with_goal_max_distance", "true")
    cfg.set("goal_sampling", "workspace_xy_padding_m", "40.0")
    cfg.set("goal_sampling", "log_every_n_resets", "0")

    env = gym.make("airsim-env-v0")
    env.set_config(cfg)
    apply_training_runtime_overrides(cfg, env)

    model = SAC.load(str(MODEL_PATH), env=env, device="cpu")

    successes = 0
    crashes = 0
    out_workspace = 0
    timeouts = 0
    total_steps = 0
    total_reward = 0.0

    for ep in range(EPISODES_PER_BUCKET):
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

        success = bool(info.get("is_success", False))
        crash = bool(info.get("is_crash", False))
        oow = bool(info.get("is_not_in_workspace", False))

        successes += int(success)
        crashes += int(crash)
        out_workspace += int(oow)
        if not success and not crash and not oow:
            timeouts += 1

        total_steps += ep_steps
        total_reward += ep_reward

        print(
            f"[{name}] ep={ep + 1}/{EPISODES_PER_BUCKET} "
            f"success={success} crash={crash} oow={oow} steps={ep_steps} reward={ep_reward:.2f}"
        )

    env.close()

    return {
        "scenario": name,
        "distance_range_m": [min_d, max_d],
        "los_ratio": los_ratio,
        "episodes": EPISODES_PER_BUCKET,
        "success_rate": successes / EPISODES_PER_BUCKET,
        "crash_rate": crashes / EPISODES_PER_BUCKET,
        "out_workspace_rate": out_workspace / EPISODES_PER_BUCKET,
        "timeout_rate": timeouts / EPISODES_PER_BUCKET,
        "avg_steps": total_steps / EPISODES_PER_BUCKET,
        "avg_reward": total_reward / EPISODES_PER_BUCKET,
    }


def main() -> int:
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(f"Missing config: {CONFIG_PATH}")
    if not MODEL_PATH.exists():
        raise FileNotFoundError(f"Missing model: {MODEL_PATH}")

    summary = {
        "run_dir": str(RUN_DIR.resolve()),
        "model": str(MODEL_PATH.resolve()),
        "episodes_per_bucket": EPISODES_PER_BUCKET,
        "scenarios": [],
        "evaluated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }

    for name, min_d, max_d, los_ratio in SCENARIOS:
        result = run_eval(name, min_d, max_d, los_ratio)
        summary["scenarios"].append(result)
        print("SCENARIO_SUMMARY", json.dumps(result, ensure_ascii=False))

    report_dir = RUN_DIR / "eval_quick"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"quick_eval_ckpt330_{int(time.time())}.json"
    report_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("FINAL_SUMMARY", json.dumps(summary, ensure_ascii=False))
    print("REPORT_PATH", str(report_path.resolve()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
