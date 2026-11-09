#!/usr/bin/env python3
import argparse
import json
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from tensorboard.backend.event_processing.event_accumulator import EventAccumulator


METRIC_KEYS = {
    "fps": "time/fps",
    "ep_rew_mean": "rollout/ep_rew_mean",
    "ep_len_mean": "rollout/ep_len_mean",
    "success_rate": "rollout/success_rate",
    "crash_rate": "rollout/crash_rate",
}


def pick_latest_run(log_root: Path) -> Path:
    runs = [p for p in log_root.iterdir() if p.is_dir()]
    if not runs:
        raise RuntimeError(f"No run folder found under: {log_root}")
    runs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return runs[0]


def pick_tb_leaf(run_dir: Path) -> Path:
    tb_root = run_dir / "tb_logs"
    if not tb_root.exists():
        raise RuntimeError(f"Missing tb_logs directory: {tb_root}")
    children = [p for p in tb_root.iterdir() if p.is_dir()]
    if not children:
        return tb_root
    children.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return children[0]


def read_snapshot(tb_dir: Path) -> dict:
    ea = EventAccumulator(str(tb_dir))
    ea.Reload()
    tags = set(ea.Tags().get("scalars", []))
    out = {}
    latest_step = 0
    for short_name, tag in METRIC_KEYS.items():
        if tag not in tags:
            continue
        values = ea.Scalars(tag)
        if not values:
            continue
        item = values[-1]
        out[short_name] = float(item.value)
        latest_step = max(latest_step, int(item.step))
    out["step"] = latest_step
    return out


def status_from_history(history: deque) -> str:
    if len(history) < 3:
        return "warming_up"
    a, b, c = history[-3], history[-2], history[-1]
    if c["step"] <= b["step"] <= a["step"]:
        return "stalled"
    succ = [x.get("success_rate") for x in (a, b, c)]
    crash = [x.get("crash_rate") for x in (a, b, c)]
    rew = [x.get("ep_rew_mean") for x in (a, b, c)]
    if all(v is not None and v <= 0.0 for v in succ) and all(v is not None and v >= 0.8 for v in crash):
        if rew[0] is not None and rew[-1] is not None and rew[-1] <= rew[0] + 1.0:
            return "bad"
    return "ok"


def main() -> None:
    parser = argparse.ArgumentParser(description="Monitor AirSim RL training health from TensorBoard logs.")
    parser.add_argument("--log-root", default="logs/SimpleAvoid", help="Root folder that contains timestamp run dirs.")
    parser.add_argument("--run-dir", default="", help="Specific run folder. If empty, use latest run.")
    parser.add_argument("--interval-sec", type=int, default=180, help="Polling interval in seconds.")
    parser.add_argument("--history-size", type=int, default=6, help="Number of snapshots used for trend check.")
    parser.add_argument("--once", action="store_true", help="Read once and exit.")
    parser.add_argument("--out-jsonl", default="logs/training_health_monitor.jsonl", help="Append snapshots to this file.")
    args = parser.parse_args()

    log_root = Path(args.log_root)
    run_dir = Path(args.run_dir) if args.run_dir else pick_latest_run(log_root)
    tb_dir = pick_tb_leaf(run_dir)

    print(f"monitor run: {run_dir}")
    print(f"monitor tb:  {tb_dir}")
    print(f"interval:    {args.interval_sec}s")

    history = deque(maxlen=max(3, args.history_size))
    out_path = Path(args.out_jsonl)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    while True:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            snap = read_snapshot(tb_dir)
            history.append(snap)
            status = status_from_history(history)
            record = {
                "time": now,
                "status": status,
                "run_dir": str(run_dir),
                **snap,
            }
            line = json.dumps(record, ensure_ascii=False)
            print(line, flush=True)
            with out_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception as exc:  # pylint: disable=broad-except
            err = {
                "time": now,
                "status": "error",
                "run_dir": str(run_dir),
                "error": str(exc),
            }
            line = json.dumps(err, ensure_ascii=False)
            print(line, flush=True)
            with out_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")

        if args.once:
            break
        time.sleep(max(5, args.interval_sec))


if __name__ == "__main__":
    main()
