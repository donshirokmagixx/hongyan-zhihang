import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List


ROOT = Path(__file__).resolve().parents[2]


def _load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _format_number(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return str(value)


def _run(cmd: List[str], cwd: Path) -> None:
    print("[run]", " ".join(cmd))
    subprocess.run(cmd, cwd=str(cwd), check=True)


def _scan_command(profile: Dict[str, Any], altitude_m: float, conda_env: str) -> List[str]:
    defaults = profile["depth_scan_defaults"]
    bounds = profile["bounds_world_xy_m"]
    output_npz = str(profile["output_pattern"]["npz"]).format(z=_format_number(altitude_m))
    output_png = str(profile["output_pattern"]["png"]).format(z=_format_number(altitude_m))
    cmd = [
        "conda",
        "run",
        "-n",
        conda_env,
        "python",
        str(defaults["script_path"]),
        "--z",
        _format_number(altitude_m),
        "--resolution",
        _format_number(defaults["resolution_m"]),
        "--inflate",
        _format_number(defaults["inflate_m"]),
        "--x-min",
        _format_number(bounds["x_min"]),
        "--x-max",
        _format_number(bounds["x_max"]),
        "--y-min",
        _format_number(bounds["y_min"]),
        "--y-max",
        _format_number(bounds["y_max"]),
        "--scan-step",
        _format_number(defaults["scan_step_m"]),
        "--yaw-step-deg",
        _format_number(defaults["yaw_step_deg"]),
        "--camera-id",
        str(defaults["camera_id"]),
        "--horizon-band-px",
        str(int(defaults["horizon_band_px"])),
        "--column-stride-px",
        str(int(defaults["column_stride_px"])),
        "--min-depth",
        _format_number(defaults["min_depth_m"]),
        "--max-depth",
        _format_number(defaults["max_depth_m"]),
        "--settle-time-sec",
        _format_number(defaults["settle_time_sec"]),
        "--output-npz",
        output_npz,
        "--output-png",
        output_png,
    ]
    if bool(defaults.get("unknown_as_obstacle", False)):
        cmd.append("--unknown-as-obstacle")
    return cmd


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run depth-scan collection for all altitude slices in a scan profile.")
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
    parser.add_argument("--conda-env", default="airsim_project")
    parser.add_argument(
        "--manifest-output",
        default="planning_foundation/data/manifests/city_environ_layers.json",
        help="manifest output path",
    )
    parser.add_argument("--sleep-sec-between-runs", type=float, default=2.0)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    profile_path = (ROOT / args.profile).resolve()
    profile = _load_json(profile_path)
    altitudes = args.altitudes or [float(v) for v in profile["expected_altitudes_m"]]

    print(f"[profile_scan] profile={profile['profile_id']}")
    print(f"[profile_scan] altitudes={altitudes}")

    for altitude in altitudes:
        _run(_scan_command(profile, float(altitude), str(args.conda_env)), ROOT)
        if args.sleep_sec_between_runs > 0:
            time.sleep(float(args.sleep_sec_between_runs))

    manifest_cmd = [
        "python",
        "planning_foundation/scripts/build_map_layer_manifest.py",
        "--profile",
        str(args.profile),
        "--output",
        str(args.manifest_output),
    ]
    _run(manifest_cmd, ROOT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
