import argparse
import json
from pathlib import Path
from typing import Any, Dict, List


ROOT = Path(__file__).resolve().parents[2]


def _load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _format_number(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return str(value)


def _build_command(profile: Dict[str, Any], altitude_m: float) -> str:
    defaults = profile["depth_scan_defaults"]
    bounds = profile["bounds_world_xy_m"]
    script_path = defaults["script_path"]
    output_npz = str(profile["output_pattern"]["npz"]).format(z=_format_number(altitude_m))
    return (
        "conda run -n airsim_project python "
        f"{script_path} "
        f"--z {_format_number(altitude_m)} "
        f"--resolution {_format_number(defaults['resolution_m'])} "
        f"--inflate {_format_number(defaults['inflate_m'])} "
        f"--x-min {_format_number(bounds['x_min'])} "
        f"--x-max {_format_number(bounds['x_max'])} "
        f"--y-min {_format_number(bounds['y_min'])} "
        f"--y-max {_format_number(bounds['y_max'])} "
        f"--scan-step {_format_number(defaults['scan_step_m'])} "
        f"--yaw-step-deg {_format_number(defaults['yaw_step_deg'])} "
        f"--camera-id {defaults['camera_id']} "
        f"--horizon-band-px {int(defaults['horizon_band_px'])} "
        f"--column-stride-px {int(defaults['column_stride_px'])} "
        f"--min-depth {_format_number(defaults['min_depth_m'])} "
        f"--max-depth {_format_number(defaults['max_depth_m'])} "
        f"--settle-time-sec {_format_number(defaults['settle_time_sec'])} "
        f"--output-npz {output_npz}"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Emit depth-scan commands for all expected altitudes in a profile.")
    parser.add_argument(
        "--profile",
        default="planning_foundation/profiles/city_environ_scan_profile.json",
        help="scan profile json",
    )
    parser.add_argument(
        "--altitudes",
        nargs="*",
        type=float,
        default=None,
        help="override altitude list",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    profile_path = (ROOT / args.profile).resolve()
    profile = _load_json(profile_path)
    altitudes: List[float] = args.altitudes or [float(v) for v in profile["expected_altitudes_m"]]
    print(f"# Profile: {profile['profile_id']}")
    print(f"# Map: {profile['map_id']}")
    for altitude in altitudes:
        print(_build_command(profile, altitude))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
