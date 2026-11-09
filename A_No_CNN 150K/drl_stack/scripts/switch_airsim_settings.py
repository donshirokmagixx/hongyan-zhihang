import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Optional


REQUIRED_KEYS = ("SettingsVersion", "SimMode", "ViewMode", "CameraDefaults")


def _validate_template(data: dict, template_path: Path) -> None:
    missing = [key for key in REQUIRED_KEYS if key not in data]
    if missing:
        raise ValueError(
            f"Template missing required keys: {missing}. template={template_path}"
        )


def _load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as fp:
        return json.load(fp)


def _backup_target_if_exists(target: Path, backup_dir: Path) -> Optional[Path]:
    if not target.exists():
        return None

    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = backup_dir / f"{target.stem}_{timestamp}{target.suffix}"
    serial = 1
    while backup_path.exists():
        backup_path = backup_dir / f"{target.stem}_{timestamp}_{serial}{target.suffix}"
        serial += 1

    backup_path.write_bytes(target.read_bytes())
    return backup_path


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    with temp_path.open("w", encoding="utf-8") as fp:
        json.dump(data, fp, indent=2, ensure_ascii=False)
        fp.write("\n")
    temp_path.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Switch AirSim settings.json from a template with backup."
    )
    parser.add_argument("--template", required=True, help="Template settings JSON path.")
    parser.add_argument(
        "--target",
        default=str(Path.home() / "Documents" / "AirSim" / "settings.json"),
        help="Target AirSim settings.json path.",
    )
    parser.add_argument(
        "--backup-dir",
        default="logs/settings_backups",
        help="Directory to store previous target backups.",
    )
    args = parser.parse_args()

    template_path = Path(args.template).expanduser().resolve()
    target_path = Path(args.target).expanduser().resolve()
    backup_dir = Path(args.backup_dir).expanduser().resolve()

    if not template_path.exists():
        raise FileNotFoundError(f"Template not found: {template_path}")

    template_json = _load_json(template_path)
    _validate_template(template_json, template_path)

    backup_path = _backup_target_if_exists(target_path, backup_dir)
    _write_json(target_path, template_json)

    print(f"template={template_path}")
    print(f"target={target_path}")
    if backup_path is None:
        print("backup=none (target did not exist)")
    else:
        print(f"backup={backup_path}")
    print("switch_status=ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
