import argparse
import re
from configparser import ConfigParser
from pathlib import Path
from typing import Optional


STEP_PATTERN = re.compile(r"_(\d+)_steps\.zip$")


def _infer_completed_timesteps(checkpoint_path: Path) -> int:
    match = STEP_PATTERN.search(checkpoint_path.name)
    if match is None:
        return 0
    return int(match.group(1))


def _resolve_checkpoint_path(raw_checkpoint_path: str, cwd: Path) -> Path:
    checkpoint_path = Path(raw_checkpoint_path).expanduser()
    if checkpoint_path.is_absolute():
        return checkpoint_path.resolve()
    return (cwd / checkpoint_path).resolve()


def main() -> int:
    parser = argparse.ArgumentParser(description="Build runtime config with resume section.")
    parser.add_argument("--base-config", required=True, help="Base INI config path.")
    parser.add_argument("--output-config", required=True, help="Output INI config path.")
    parser.add_argument("--checkpoint-path", required=True, help="Checkpoint path to resume from.")
    parser.add_argument(
        "--completed-timesteps",
        type=int,
        default=None,
        help="Optional completed timesteps. If omitted, infer from checkpoint filename.",
    )
    args = parser.parse_args()

    cwd = Path.cwd()
    base_config_path = Path(args.base_config).expanduser().resolve()
    output_config_path = Path(args.output_config).expanduser().resolve()
    checkpoint_path = _resolve_checkpoint_path(args.checkpoint_path, cwd)

    if not base_config_path.exists():
        raise FileNotFoundError(f"base config not found: {base_config_path}")
    if not checkpoint_path.exists():
        raise FileNotFoundError(f"checkpoint not found: {checkpoint_path}")

    completed_timesteps: Optional[int] = args.completed_timesteps
    if completed_timesteps is None:
        completed_timesteps = _infer_completed_timesteps(checkpoint_path)

    cfg = ConfigParser()
    cfg.read(base_config_path, encoding="utf-8")
    if not cfg.has_section("resume"):
        cfg.add_section("resume")

    cfg.set("resume", "enable_resume", "true")
    cfg.set("resume", "checkpoint_path", str(checkpoint_path))
    cfg.set("resume", "completed_timesteps", str(int(completed_timesteps)))

    output_config_path.parent.mkdir(parents=True, exist_ok=True)
    with output_config_path.open("w", encoding="utf-8") as fp:
        cfg.write(fp)

    print(f"base_config={base_config_path}")
    print(f"output_config={output_config_path}")
    print(f"checkpoint_path={checkpoint_path}")
    print(f"completed_timesteps={int(completed_timesteps)}")
    print("build_status=ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
