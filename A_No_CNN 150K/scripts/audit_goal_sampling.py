import argparse
import math
from configparser import ConfigParser
from typing import Dict, List, Tuple

import airsim
import gym
import gym_env

from utils.runtime_overrides import apply_training_runtime_overrides


def _probe_goal_collision(client: airsim.MultirotorClient, goal: List[float]) -> bool:
    old_pose = client.simGetVehiclePose()
    try:
        probe_pose = client.simGetVehiclePose()
        probe_pose.position.x_val = float(goal[0])
        probe_pose.position.y_val = float(goal[1])
        probe_pose.position.z_val = float(-goal[2])
        client.simSetVehiclePose(probe_pose, True)
        return bool(client.simGetCollisionInfo().has_collided)
    finally:
        client.simSetVehiclePose(old_pose, True)


def _probe_line_of_sight(
    client: airsim.MultirotorClient, start: List[float], goal: List[float]
) -> bool:
    if not hasattr(client, "simTestLineOfSightBetweenPoints"):
        return True
    start_vec = airsim.Vector3r(float(start[0]), float(start[1]), float(-start[2]))
    goal_vec = airsim.Vector3r(float(goal[0]), float(goal[1]), float(-goal[2]))
    return bool(client.simTestLineOfSightBetweenPoints(start_vec, goal_vec))


def _distance_2d(a: List[float], b: List[float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _quantile(values: List[float], q: float) -> float:
    if not values:
        return 0.0
    sorted_values = sorted(values)
    idx = int((len(sorted_values) - 1) * q)
    return sorted_values[idx]


def run_audit(config_path: str, episodes: int) -> None:
    cfg = ConfigParser()
    cfg.read(config_path)

    env = gym.make("airsim-env-v0")
    env.set_config(cfg)
    apply_training_runtime_overrides(cfg, env)
    client = env.dynamic_model.client

    distances: List[float] = []
    reject: Dict[str, int] = {"collision": 0, "line_of_sight": 0}

    for _ in range(episodes):
        env.reset()
        start = list(env.dynamic_model.start_position)
        goal = list(env.dynamic_model.goal_position)
        distances.append(_distance_2d(goal, start))

        collided = _probe_goal_collision(client, goal)
        los_ok = _probe_line_of_sight(client, start, goal)

        if collided:
            reject["collision"] += 1
        if not los_ok:
            reject["line_of_sight"] += 1

    valid = episodes - reject["collision"] - reject["line_of_sight"]
    valid = max(valid, 0)

    print("========== Goal Sampling Audit ==========")
    print(f"config: {config_path}")
    print(f"episodes: {episodes}")
    print(f"valid_both: {valid}/{episodes}")
    print(f"collision_reject: {reject['collision']}")
    print(f"los_reject: {reject['line_of_sight']}")
    print(
        "distance_2d(m): "
        f"min={min(distances):.2f}, "
        f"p50={_quantile(distances, 0.5):.2f}, "
        f"p90={_quantile(distances, 0.9):.2f}, "
        f"max={max(distances):.2f}, "
        f"mean={sum(distances)/len(distances):.2f}"
    )
    print("=========================================")

    env.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit random goal legality and distance distribution.")
    parser.add_argument("--config", default="train_config.ini", help="Path to ini config file.")
    parser.add_argument("--episodes", type=int, default=200, help="How many sampled resets to audit.")
    args = parser.parse_args()
    run_audit(args.config, args.episodes)


if __name__ == "__main__":
    main()
