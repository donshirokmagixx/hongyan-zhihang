import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple

import airsim
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

from astar_stack.core.grid_map import GridMap  # noqa: E402


def _frange(start: float, end: float, step: float) -> List[float]:
    vals: List[float] = []
    x = float(start)
    while x <= float(end) + 1e-6:
        vals.append(float(x))
        x += float(step)
    if vals and vals[-1] < float(end) - 1e-6:
        vals.append(float(end))
    return vals


def _set_pose(
    client: airsim.MultirotorClient,
    x_m: float,
    y_m: float,
    z_m: float,
    yaw_rad: float,
    vehicle_name: str = "",
) -> None:
    pose = client.simGetVehiclePose(vehicle_name=vehicle_name)
    pose.position.x_val = float(x_m)
    pose.position.y_val = float(y_m)
    pose.position.z_val = float(-z_m)
    pose.orientation = airsim.to_quaternion(0.0, 0.0, float(yaw_rad))
    client.simSetVehiclePose(pose, True, vehicle_name=vehicle_name)


def _get_depth_image(
    client: airsim.MultirotorClient,
    camera_id: str,
    vehicle_name: str = "",
) -> np.ndarray:
    req = airsim.ImageRequest(camera_id, airsim.ImageType.DepthPerspective, True, False)
    resp = client.simGetImages([req], vehicle_name=vehicle_name)[0]
    if resp.width <= 0 or resp.height <= 0:
        raise RuntimeError("invalid depth image size")
    if len(resp.image_data_float) != int(resp.width * resp.height):
        raise RuntimeError("depth image payload size mismatch")
    depth = np.array(resp.image_data_float, dtype=np.float32).reshape(resp.height, resp.width)
    return depth


def _mark_free(
    grid: GridMap,
    seen_free: np.ndarray,
    x: float,
    y: float,
) -> None:
    i, j = grid.world_to_grid(x, y)
    if grid.in_bounds(i, j):
        seen_free[i, j] = True


def _mark_occ(
    grid: GridMap,
    seen_occ: np.ndarray,
    x: float,
    y: float,
) -> None:
    i, j = grid.world_to_grid(x, y)
    if grid.in_bounds(i, j):
        seen_occ[i, j] = True


def build_grid_from_depth_scan(
    client: airsim.MultirotorClient,
    z_m: float,
    resolution_m: float,
    x_min: float,
    x_max: float,
    y_min: float,
    y_max: float,
    inflate_radius_m: float,
    scan_step_m: float,
    yaw_step_deg: float,
    camera_id: str,
    horizon_band_px: int,
    column_stride_px: int,
    min_depth_m: float,
    max_depth_m: float,
    settle_time_sec: float,
    unknown_as_obstacle: bool,
    vehicle_name: str = "",
) -> Tuple[GridMap, Dict[str, float], np.ndarray]:
    nx = int(math.floor((x_max - x_min) / resolution_m)) + 1
    ny = int(math.floor((y_max - y_min) / resolution_m)) + 1
    seen_free = np.zeros((ny, nx), dtype=bool)
    seen_occ = np.zeros((ny, nx), dtype=bool)

    grid = GridMap(
        origin_x=float(x_min),
        origin_y=float(y_min),
        resolution=float(resolution_m),
        occupancy=np.zeros((ny, nx), dtype=bool),
    )

    cam_info = client.simGetCameraInfo(camera_id, vehicle_name=vehicle_name)
    fov_deg = float(cam_info.fov)

    xs = _frange(float(x_min), float(x_max), float(scan_step_m))
    ys = _frange(float(y_min), float(y_max), float(scan_step_m))
    yaw_vals = _frange(0.0, 360.0 - float(yaw_step_deg), float(yaw_step_deg))
    total_scan_poses = len(xs) * len(ys) * len(yaw_vals)
    if total_scan_poses <= 0:
        raise ValueError("no scan poses generated")

    ray_step_m = max(0.6 * float(resolution_m), 0.8)
    scans_done = 0
    started = time.time()

    for yi, y in enumerate(ys):
        for xi, x in enumerate(xs):
            for yaw_deg in yaw_vals:
                yaw_rad = math.radians(float(yaw_deg))
                _set_pose(client, x, y, z_m, yaw_rad, vehicle_name=vehicle_name)
                if settle_time_sec > 0:
                    time.sleep(float(settle_time_sec))

                depth = _get_depth_image(client, camera_id=camera_id, vehicle_name=vehicle_name)
                h, w = depth.shape
                cx = 0.5 * (w - 1)
                fx = (0.5 * w) / math.tan(math.radians(fov_deg) * 0.5)
                row_mid = h // 2
                r0 = max(0, row_mid - int(horizon_band_px))
                r1 = min(h, row_mid + int(horizon_band_px) + 1)
                band = depth[r0:r1, :]

                for u in range(0, w, max(1, int(column_stride_px))):
                    col = band[:, u]
                    valid = np.isfinite(col)
                    if not bool(valid.any()):
                        continue
                    d = float(np.median(col[valid]))
                    if d < float(min_depth_m):
                        continue

                    horiz_ang = math.atan((float(u) - cx) / fx)
                    bearing = yaw_rad + horiz_ang
                    c = math.cos(bearing)
                    s = math.sin(bearing)

                    free_until = min(d, float(max_depth_m))
                    n_free = int(free_until / ray_step_m)
                    for k in range(1, n_free):
                        rx = float(x) + k * ray_step_m * c
                        ry = float(y) + k * ray_step_m * s
                        _mark_free(grid, seen_free, rx, ry)

                    if d < float(max_depth_m):
                        ex = float(x) + free_until * c
                        ey = float(y) + free_until * s
                        _mark_occ(grid, seen_occ, ex, ey)

                scans_done += 1

            if (xi + yi * len(xs)) % 4 == 0 or (yi == len(ys) - 1 and xi == len(xs) - 1):
                pct = 100.0 * float(scans_done) / float(total_scan_poses)
                elapsed = time.time() - started
                print(
                    f"[depth_scan] base={yi * len(xs) + xi + 1}/{len(xs) * len(ys)} "
                    f"scan={scans_done}/{total_scan_poses} ({pct:.1f}%) elapsed={elapsed:.1f}s"
                )

    unknown = ~(seen_free | seen_occ)
    occupancy = seen_occ.copy()
    if unknown_as_obstacle:
        occupancy[unknown] = True

    out_grid = GridMap(
        origin_x=float(x_min),
        origin_y=float(y_min),
        resolution=float(resolution_m),
        occupancy=occupancy,
    )
    if inflate_radius_m > 0:
        out_grid = out_grid.inflate(float(inflate_radius_m))

    stats = {
        "occupied_ratio_raw": float(np.mean(seen_occ.astype(np.float32))),
        "unknown_ratio_raw": float(np.mean(unknown.astype(np.float32))),
        "occupied_ratio_final": float(np.mean(out_grid.occupancy.astype(np.float32))),
        "scan_positions": float(total_scan_poses),
        "scan_bases": float(len(xs) * len(ys)),
    }
    return out_grid, stats, unknown


def _save_preview_png(
    occupancy: np.ndarray,
    unknown: np.ndarray,
    out_png: Path,
    out_debug_png: Path,
) -> None:
    try:
        import cv2  # type: ignore
    except Exception:
        print("[depth_scan] cv2 not available, skip png preview")
        return

    out_png.parent.mkdir(parents=True, exist_ok=True)

    # binary occupancy: obstacle=0 free=255
    img = np.where(occupancy, 0, 255).astype(np.uint8)
    cv2.imwrite(str(out_png), img)

    # tri-state debug: obstacle=0 unknown=127 free=255
    debug = np.full_like(img, 255, dtype=np.uint8)
    debug[unknown] = 127
    debug[occupancy] = 0
    cv2.imwrite(str(out_debug_png), debug)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build occupancy grid by depth-camera scanning at fixed altitude.")
    parser.add_argument("--z", type=float, default=80.0, help="fixed altitude in meters")
    parser.add_argument("--resolution", type=float, default=2.0, help="output grid resolution (m)")
    parser.add_argument("--inflate", type=float, default=3.0, help="obstacle inflate radius (m)")
    parser.add_argument("--x-min", type=float, required=True)
    parser.add_argument("--x-max", type=float, required=True)
    parser.add_argument("--y-min", type=float, required=True)
    parser.add_argument("--y-max", type=float, required=True)
    parser.add_argument("--scan-step", type=float, default=16.0, help="base scanning stride (m)")
    parser.add_argument("--yaw-step-deg", type=float, default=45.0, help="yaw sweep step (deg)")
    parser.add_argument("--camera-id", default="0", help="airsim camera id")
    parser.add_argument("--horizon-band-px", type=int, default=2, help="pixels above/below image center")
    parser.add_argument("--column-stride-px", type=int, default=2, help="image column stride")
    parser.add_argument("--min-depth", type=float, default=2.5, help="ignore smaller depth (self/noise)")
    parser.add_argument("--max-depth", type=float, default=160.0, help="max ray distance (m)")
    parser.add_argument("--settle-time-sec", type=float, default=0.03, help="sleep after teleport per scan")
    parser.add_argument("--unknown-as-obstacle", action="store_true", help="treat unobserved cells as obstacles")
    parser.add_argument(
        "--output-npz",
        default="astar_stack/maps/generated/city_depthscan_z80_res2.npz",
        help="output grid npz",
    )
    parser.add_argument(
        "--output-png",
        default="astar_stack/maps/generated/city_depthscan_z80_res2.png",
        help="output binary occupancy png",
    )
    parser.add_argument("--vehicle-name", default="", help="AirSim vehicle name")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.x_max <= args.x_min or args.y_max <= args.y_min:
        raise ValueError("invalid bounds")
    if args.resolution <= 0 or args.scan_step <= 0:
        raise ValueError("resolution/scan-step must be positive")
    if args.yaw_step_deg <= 0 or args.yaw_step_deg > 180:
        raise ValueError("yaw-step-deg must be in (0, 180]")

    client = airsim.MultirotorClient()
    client.confirmConnection()
    client.enableApiControl(True, vehicle_name=args.vehicle_name)
    client.armDisarm(True, vehicle_name=args.vehicle_name)

    old_pose = client.simGetVehiclePose(vehicle_name=args.vehicle_name)
    try:
        grid, stats, unknown = build_grid_from_depth_scan(
            client=client,
            z_m=float(args.z),
            resolution_m=float(args.resolution),
            x_min=float(args.x_min),
            x_max=float(args.x_max),
            y_min=float(args.y_min),
            y_max=float(args.y_max),
            inflate_radius_m=float(args.inflate),
            scan_step_m=float(args.scan_step),
            yaw_step_deg=float(args.yaw_step_deg),
            camera_id=str(args.camera_id),
            horizon_band_px=int(args.horizon_band_px),
            column_stride_px=int(args.column_stride_px),
            min_depth_m=float(args.min_depth),
            max_depth_m=float(args.max_depth),
            settle_time_sec=float(args.settle_time_sec),
            unknown_as_obstacle=bool(args.unknown_as_obstacle),
            vehicle_name=str(args.vehicle_name),
        )
    finally:
        client.simSetVehiclePose(old_pose, True, vehicle_name=args.vehicle_name)

    out_npz = Path(args.output_npz)
    out_png = Path(args.output_png)
    out_debug_png = out_png.with_name(out_png.stem + ".debug.png")
    out_meta = out_npz.with_suffix(".meta.json")
    out_npz.parent.mkdir(parents=True, exist_ok=True)

    grid.save_npz(str(out_npz))
    _save_preview_png(grid.occupancy, unknown, out_png, out_debug_png)

    meta: Dict[str, object] = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "method": "depth_scan_slice",
        "z_m": float(args.z),
        "resolution_m": float(args.resolution),
        "inflate_m": float(args.inflate),
        "scan_step_m": float(args.scan_step),
        "yaw_step_deg": float(args.yaw_step_deg),
        "camera_id": str(args.camera_id),
        "horizon_band_px": int(args.horizon_band_px),
        "column_stride_px": int(args.column_stride_px),
        "min_depth_m": float(args.min_depth),
        "max_depth_m": float(args.max_depth),
        "unknown_as_obstacle": bool(args.unknown_as_obstacle),
        "x_min": float(args.x_min),
        "x_max": float(args.x_max),
        "y_min": float(args.y_min),
        "y_max": float(args.y_max),
        "grid_width": int(grid.width),
        "grid_height": int(grid.height),
        "occupied_ratio_raw": float(stats["occupied_ratio_raw"]),
        "unknown_ratio_raw": float(stats["unknown_ratio_raw"]),
        "occupied_ratio_final": float(stats["occupied_ratio_final"]),
        "scan_positions": int(stats["scan_positions"]),
        "scan_bases": int(stats["scan_bases"]),
        "output_npz": str(out_npz.resolve()),
        "output_png": str(out_png.resolve()),
        "output_debug_png": str(out_debug_png.resolve()),
    }
    out_meta.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    if float(meta["occupied_ratio_final"]) <= 1e-6:
        raise RuntimeError(
            "depth scan produced empty occupancy map. "
            "Please verify scene rendering and depth camera settings."
        )

    print("[depth_scan] done")
    print(f"[depth_scan] npz={out_npz.resolve()}")
    print(f"[depth_scan] png={out_png.resolve()}")
    print(f"[depth_scan] debug_png={out_debug_png.resolve()}")
    print(f"[depth_scan] meta={out_meta.resolve()}")
    print(
        "[depth_scan] ratios "
        f"occ_raw={meta['occupied_ratio_raw']:.4f} "
        f"unknown_raw={meta['unknown_ratio_raw']:.4f} "
        f"occ_final={meta['occupied_ratio_final']:.4f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
