import argparse
import json
import re
from pathlib import Path
from typing import Dict, Optional, Tuple


CHECKPOINT_PATTERN = re.compile(r"model_checkpoint_(\d+)_steps\.zip$")


def _pick_latest_checkpoint(models_dir: Path) -> Optional[Tuple[Path, int]]:
    best_path = None
    best_steps = -1

    for path in models_dir.glob("model_checkpoint_*_steps.zip"):
        match = CHECKPOINT_PATTERN.match(path.name)
        if match is None:
            continue
        step = int(match.group(1))
        if step > best_steps:
            best_steps = step
            best_path = path

    if best_path is None:
        return None
    return best_path, best_steps


def _build_result(run_dir: Path) -> Dict[str, object]:
    models_dir = run_dir / "models"
    if not models_dir.exists():
        raise FileNotFoundError(f"models directory not found: {models_dir}")

    picked = _pick_latest_checkpoint(models_dir)
    if picked is not None:
        checkpoint_path, completed_steps = picked
        return {
            "run_dir": str(run_dir.resolve()),
            "checkpoint_path": str(checkpoint_path.resolve()),
            "completed_timesteps": completed_steps,
            "source": "model_checkpoint",
        }

    model_sb3 = models_dir / "model_sb3.zip"
    if model_sb3.exists():
        return {
            "run_dir": str(run_dir.resolve()),
            "checkpoint_path": str(model_sb3.resolve()),
            "completed_timesteps": None,
            "source": "model_sb3",
        }

    raise FileNotFoundError(
        f"No checkpoint found in {models_dir}. "
        "Expected model_checkpoint_*_steps.zip or model_sb3.zip"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Find latest checkpoint in a run directory.")
    parser.add_argument("--run-dir", required=True, help="Training run directory path.")
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print JSON payload instead of only checkpoint path.",
    )
    parser.add_argument(
        "--json-output",
        default="",
        help="Optional path to write JSON payload.",
    )
    args = parser.parse_args()

    run_dir = Path(args.run_dir).expanduser().resolve()
    if not run_dir.exists():
        raise FileNotFoundError(f"run_dir not found: {run_dir}")

    result = _build_result(run_dir)
    if args.json_output:
        json_output = Path(args.json_output).expanduser().resolve()
        json_output.parent.mkdir(parents=True, exist_ok=True)
        with json_output.open("w", encoding="utf-8") as fp:
            json.dump(result, fp, indent=2, ensure_ascii=False)
            fp.write("\n")

    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(result["checkpoint_path"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
