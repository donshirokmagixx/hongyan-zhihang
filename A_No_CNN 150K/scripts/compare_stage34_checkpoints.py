import json
import time
from configparser import ConfigParser
from pathlib import Path

import gym
import gym_env
from stable_baselines3 import SAC

from utils.runtime_overrides import apply_training_runtime_overrides


EPISODES_PER_SCENARIO = 2

SCENARIOS = [
    ("Easy", 80.0, 120.0, 1.0),
    ("Medium", 120.0, 200.0, 0.7),
    ("Hard", 200.0, 250.0, 0.35),
]

CANDIDATES = [
    {
        "name": "Stage3_260k",
        "run_dir": Path(r"logs/SimpleAvoid/2026_03_04_19_08_Multirotor_No_CNN_SAC"),
        "model": Path(r"logs/SimpleAvoid/2026_03_04_19_08_Multirotor_No_CNN_SAC/models/model_checkpoint_260000_steps.zip"),
    },
    {
        "name": "Stage4_330k",
        "run_dir": Path(r"logs/SimpleAvoid/2026_03_04_22_06_Multirotor_No_CNN_SAC"),
        "model": Path(r"logs/SimpleAvoid/2026_03_04_22_06_Multirotor_No_CNN_SAC/models/model_checkpoint_330000_steps.zip"),
    },
    {
        "name": "Stage4_380k",
        "run_dir": Path(r"logs/SimpleAvoid/2026_03_05_18_24_Multirotor_No_CNN_SAC"),
        "model": Path(r"logs/SimpleAvoid/2026_03_05_18_24_Multirotor_No_CNN_SAC/models/model_checkpoint_380000_steps.zip"),
    },
]


def eval_one_scenario(config_path: Path, model_path: Path, name: str, min_d: float, max_d: float, los_ratio: float):
    cfg = ConfigParser()
    cfg.read(config_path, encoding="utf-8")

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
    model = SAC.load(str(model_path), env=env, device="cpu")

    successes = 0
    crashes = 0
    out_workspace = 0
    timeouts = 0
    total_steps = 0
    total_reward = 0.0

    for ep in range(EPISODES_PER_SCENARIO):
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

        successes += int(is_success)
        crashes += int(is_crash)
        out_workspace += int(is_oow)
        if not is_success and not is_crash and not is_oow:
            timeouts += 1

        total_steps += ep_steps
        total_reward += ep_reward

        print(
            f"[{name}] {ep + 1}/{EPISODES_PER_SCENARIO} "
            f"success={is_success} crash={is_crash} oow={is_oow} "
            f"steps={ep_steps} reward={ep_reward:.2f}"
        )

    env.close()

    return {
        "scenario": name,
        "distance_range_m": [min_d, max_d],
        "los_ratio": los_ratio,
        "episodes": EPISODES_PER_SCENARIO,
        "success_rate": successes / EPISODES_PER_SCENARIO,
        "crash_rate": crashes / EPISODES_PER_SCENARIO,
        "out_workspace_rate": out_workspace / EPISODES_PER_SCENARIO,
        "timeout_rate": timeouts / EPISODES_PER_SCENARIO,
        "avg_steps": total_steps / EPISODES_PER_SCENARIO,
        "avg_reward": total_reward / EPISODES_PER_SCENARIO,
    }


def weighted_score(results):
    weights = {"Easy": 0.2, "Medium": 0.3, "Hard": 0.5}
    score = 0.0
    for item in results:
        w = weights.get(item["scenario"], 0.0)
        score += w * item["success_rate"]
    return score


def main():
    report = {
        "evaluated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "episodes_per_scenario": EPISODES_PER_SCENARIO,
        "candidates": [],
        "ranking": [],
    }

    for cand in CANDIDATES:
        run_dir = cand["run_dir"]
        config_path = run_dir / "config" / "config.ini"
        model_path = cand["model"]
        if not config_path.exists():
            raise FileNotFoundError(f"missing config: {config_path}")
        if not model_path.exists():
            raise FileNotFoundError(f"missing model: {model_path}")

        print(f"===== Evaluating {cand['name']} =====")
        scenario_results = []
        for s_name, min_d, max_d, los_ratio in SCENARIOS:
            result = eval_one_scenario(config_path, model_path, s_name, min_d, max_d, los_ratio)
            scenario_results.append(result)
            print("SCENARIO_SUMMARY", json.dumps({"candidate": cand["name"], **result}, ensure_ascii=False))

        avg_success = sum(x["success_rate"] for x in scenario_results) / len(scenario_results)
        avg_crash = sum(x["crash_rate"] for x in scenario_results) / len(scenario_results)
        avg_timeout = sum(x["timeout_rate"] for x in scenario_results) / len(scenario_results)
        score = weighted_score(scenario_results)

        candidate_summary = {
            "name": cand["name"],
            "run_dir": str(run_dir.resolve()),
            "model": str(model_path.resolve()),
            "scenarios": scenario_results,
            "avg_success_rate": avg_success,
            "avg_crash_rate": avg_crash,
            "avg_timeout_rate": avg_timeout,
            "weighted_score": score,
        }
        report["candidates"].append(candidate_summary)
        print("CANDIDATE_SUMMARY", json.dumps(candidate_summary, ensure_ascii=False))

    ranking = sorted(report["candidates"], key=lambda x: (x["weighted_score"], x["avg_success_rate"]), reverse=True)
    report["ranking"] = [
        {
            "name": x["name"],
            "weighted_score": x["weighted_score"],
            "avg_success_rate": x["avg_success_rate"],
            "avg_crash_rate": x["avg_crash_rate"],
            "avg_timeout_rate": x["avg_timeout_rate"],
            "model": x["model"],
        }
        for x in ranking
    ]

    report_dir = Path("logs/model_comparison")
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"stage34_compare_{int(time.time())}.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("BEST", json.dumps(report["ranking"][0], ensure_ascii=False))
    print("REPORT_PATH", str(report_path.resolve()))


if __name__ == "__main__":
    main()
