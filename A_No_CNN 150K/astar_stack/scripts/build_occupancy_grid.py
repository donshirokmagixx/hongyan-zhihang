import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Dict, Optional

import airsim
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

from astar_stack.core.grid_map import GridMap  # noqa: E402


def _probe_collision(
    client: airsim.MultirotorClient,
    x: float,
    y: float,
    z_m: float,
    probe_half_height_m: float,
    probe_span_m: float,
    vehicle_name: str = "",
) -> bool:
    if hasattr(client, "simTestLineOfSightBetweenPoints"):
        # Probe a small 3D cross around (x, y, z). Any blocked short segment means occupied.
        z_top = float(z_m + probe_half_height_m)
        z_bottom = float(z_m - probe_half_height_m)
        r = float(max(0.2, probe_span_m))

        segments = [
            ((x, y, z_top), (x, y, z_bottom)),
            ((x - r, y, z_m), (x + r, y, z_m)),
            ((x, y - r, z_m), (x, y + r, z_m)),
            ((x - 0.7 * r, y - 0.7 * r, z_m), (x + 0.7 * r, y + 0.7 * r, z_m)),
            ((x - 0.7 * r, y + 0.7 * r, z_m), (x + 0.7 * r, y - 0.7 * r, z_m)),
        ]
        for a, b in segments:
            p1 = airsim.Vector3r(float(a[0]), float(a[1]), float(-a[2]))
            p2 = airsim.Vector3r(float(b[0]), float(b[1]), float(-b[2]))
            if not bool(client.simTestLineOfSightBetweenPoints(p1, p2)):
                return True
        return False

    # Fallback for environments without LOS API.
    old_pose = client.simGetVehiclePose(vehicle_name=vehicle_name)
    try:
        probe_pose = client.simGetVehiclePose(vehicle_name=vehicle_name)
        probe_pose.position.x_val = float(x)
        probe_pose.position.y_val = float(y)
        probe_pose.position.z_val = float(-z_m)
        client.simSetVehiclePose(probe_pose, True, vehicle_name=vehicle_name)
        return bool(client.simGetCollisionInfo(vehicle_name=vehicle_name).has_collided)
    finally:
        client.simSetVehiclePose(old_pose, True, vehicle_name=vehicle_name)


def build_grid_from_sampling(
    client: airsim.MultirotorClient,
    z_m: float,
    resolution_m: float,
    x_min: float,
    x_max: float,
    y_min: float,
    y_max: float,
    inflate_radius_m: float,
    vehicle_name: str = "",
    progress_every_rows: int = 8,
) -> GridMap:
    nx = int(math.floor((x_max - x_min) / resolution_m)) + 1
    ny = int(math.floor((y_max - y_min) / resolution_m)) + 1
    occupancy = np.zeros((ny, nx), dtype=bool)
    probe_span_m = max(0.5, min(2.0, 0.45 * float(resolution_m)))
    probe_half_height_m = max(0.6, min(2.5, 0.35 * float(resolution_m) + 0.5))

    started = time.time()
    for i in range(ny):
        y = y_min + i * resolution_m
        for j in range(nx):
            x = x_min + j * resolution_m
            occupancy[i, j] = _probe_collision(
                client,
                x,
                y,
                z_m,
                probe_half_height_m=probe_half_height_m,
                probe_span_m=probe_span_m,
                vehicle_name=vehicle_name,
            )
        if i % max(1, progress_every_rows) == 0 or i == ny - 1:
            pct = 100.0 * float(i + 1) / float(ny)
            elapsed = time.time() - started
            print(f"[grid_sampling] row={i + 1}/{ny} ({pct:.1f}%) elapsed={elapsed:.1f}s")

    grid_map = GridMap(
        origin_x=float(x_min),
        origin_y=float(y_min),
        resolution=float(resolution_m),
        occupancy=occupancy,
    )
    if inflate_radius_m > 0:
        grid_map = grid_map.inflate(inflate_radius_m)
    return grid_map


def _save_preview_png(grid_map: GridMap, png_path: Path) -> None:
    try:
        import cv2  # type: ignore
    except Exception:
        print("[grid_sampling] cv2 not available, skip png preview")
        return

    png_path.parent.mkdir(parents=True, exist_ok=True)
    # obstacle=0 (black), free=255 (white)
    img = np.where(grid_map.occupancy, 0, 255).astype(np.uint8)
    cv2.imwrite(str(png_path), img)


def _write_meta(meta_path: Path, meta: Dict[str, object]) -> None:
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build occupancy grid by probing collisions at a fixed altitude.")
    parser.add_argument("--z", type=float, default=80.0, help="fixed flight altitude in meters")
    parser.add_argument("--resolution", type=float, default=2.0, help="grid resolution in meters")
    parser.add_argument("--inflate", type=float, default=3.0, help="obstacle inflation radius in meters")
    parser.add_argument("--x-min", type=float, required=True)
    parser.add_argument("--x-max", type=float, required=True)
    parser.add_argument("--y-min", type=float, required=True)
    parser.add_argument("--y-max", type=float, required=True)
    parser.add_argument(
        "--output-npz",
        default="astar_stack/maps/generated/city_z80_res2.npz",
        help="output occupancy npz file",
    )
    parser.add_argument(
        "--output-png",
        default="astar_stack/maps/generated/city_z80_res2.png",
        help="preview png path",
    )
    parser.add_argument(
        "--vehicle-name",
        default="",
        help="AirSim vehicle name, empty for default multirotor",
    )
    parser.add_argument(
        "--allow-empty-occupancy",
        action="store_true",
        help="allow zero-obstacle occupancy map (not recommended for obstacle-avoidance planning)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.x_max <= args.x_min or args.y_max <= args.y_min:
        raise ValueError("invalid map bounds")
    if args.resolution <= 0:
        raise ValueError("resolution must be positive")

    client = airsim.MultirotorClient()
    client.confirmConnection()

    grid = build_grid_from_sampling(
        client=client,
        z_m=float(args.z),
        resolution_m=float(args.resolution),
        x_min=float(args.x_min),
        x_max=float(args.x_max),
        y_min=float(args.y_min),
        y_max=float(args.y_max),
        inflate_radius_m=float(args.inflate),
        vehicle_name=str(args.vehicle_name),
    )

    out_npz = Path(args.output_npz)
    out_png = Path(args.output_png)
    out_meta = out_npz.with_suffix(".meta.json")
    out_npz.parent.mkdir(parents=True, exist_ok=True)
    grid.save_npz(str(out_npz))
    _save_preview_png(grid, out_png)

    occupied_ratio = float(np.mean(grid.occupancy.astype(np.float32)))
    meta = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "z_m": float(args.z),
        "resolution_m": float(args.resolution),
        "inflate_m": float(args.inflate),
        "x_min": float(args.x_min),
        "x_max": float(args.x_max),
        "y_min": float(args.y_min),
        "y_max": float(args.y_max),
        "grid_width": grid.width,
        "grid_height": grid.height,
        "occupied_ratio": occupied_ratio,
        "output_npz": str(out_npz.resolve()),
        "output_png": str(out_png.resolve()),
    }
    _write_meta(out_meta, meta)

    if occupied_ratio <= 1e-6 and not args.allow_empty_occupancy:
        raise RuntimeError(
            "occupancy map is empty (occupied_ratio=0). "
            "This map/profile is not providing obstacle occupancy to sampler. "
            "Use --allow-empty-occupancy only for debugging."
        )

    print("[grid_sampling] done")
    print(f"[grid_sampling] npz={out_npz.resolve()}")
    print(f"[grid_sampling] png={out_png.resolve()}")
    print(f"[grid_sampling] meta={out_meta.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
