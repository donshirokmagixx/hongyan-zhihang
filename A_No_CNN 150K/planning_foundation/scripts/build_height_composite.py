import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np


ROOT = Path(__file__).resolve().parents[2]


def _load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _to_repo_rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path.resolve())


def _load_grid(npz_path: Path) -> Dict[str, Any]:
    data = np.load(str(npz_path))
    return {
        "origin_x": float(data["origin_x"]),
        "origin_y": float(data["origin_y"]),
        "resolution": float(data["resolution"]),
        "occupancy": data["occupancy"].astype(bool),
    }


def _select_layers(manifest: Dict[str, Any], altitudes: List[float]) -> List[Dict[str, Any]]:
    selected: List[Dict[str, Any]] = []
    for altitude in altitudes:
        matches = [
            layer for layer in manifest.get("occupancy_layers", [])
            if bool(layer.get("usable_for_planning", False))
            and bool(layer.get("recommended_for_altitude", False))
            and abs(float(layer.get("altitude_m", -9999.0)) - float(altitude)) <= 1e-6
        ]
        if not matches:
            raise ValueError(f"no recommended usable layer found for altitude {altitude}")
        selected.append(matches[0])
    return selected


def _validate_common_geometry(grids: List[Dict[str, Any]]) -> Tuple[int, int]:
    first = grids[0]
    shape = tuple(first["occupancy"].shape)
    for grid in grids[1:]:
        if tuple(grid["occupancy"].shape) != shape:
            raise ValueError("all layers must have the same occupancy shape")
        if abs(float(grid["origin_x"]) - float(first["origin_x"])) > 1e-6:
            raise ValueError("all layers must have the same origin_x")
        if abs(float(grid["origin_y"]) - float(first["origin_y"])) > 1e-6:
            raise ValueError("all layers must have the same origin_y")
        if abs(float(grid["resolution"]) - float(first["resolution"])) > 1e-6:
            raise ValueError("all layers must have the same resolution")
    return int(shape[0]), int(shape[1])


def _compose_height_index(altitudes: List[float], grids: List[Dict[str, Any]]) -> np.ndarray:
    height_idx = np.zeros(grids[0]["occupancy"].shape, dtype=np.uint8)
    for idx, grid in enumerate(grids, start=1):
        height_idx[grid["occupancy"]] = np.uint8(idx)
    return height_idx


def _rgba_from_height_index(height_idx: np.ndarray) -> np.ndarray:
    # 0=free, 1=top between 40-60, 2=60-80, 3=80-100, 4>=100
    palette = np.array(
        [
            [248, 248, 248, 255],
            [77, 175, 74, 255],
            [255, 217, 47, 255],
            [255, 127, 0, 255],
            [228, 26, 28, 255],
        ],
        dtype=np.uint8,
    )
    rgba = palette[height_idx]
    return rgba


def _write_png(path: Path, rgba: np.ndarray) -> None:
    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Pillow is required to save height composite PNG") from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgba, mode="RGBA").save(str(path))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a color-coded composite obstacle-height raster from multi-altitude occupancy layers.")
    parser.add_argument(
        "--manifest",
        default="planning_foundation/data/manifests/city_environ_layers.json",
        help="input manifest path",
    )
    parser.add_argument(
        "--altitudes",
        nargs="*",
        type=float,
        default=[40.0, 60.0, 80.0, 100.0],
        help="ordered slice altitudes",
    )
    parser.add_argument(
        "--output-png",
        default="planning_foundation/data/derived/city_environ_height_composite.png",
        help="output composite raster png",
    )
    parser.add_argument(
        "--output-meta",
        default="planning_foundation/data/derived/city_environ_height_composite.meta.json",
        help="output composite meta json",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    manifest_path = (ROOT / args.manifest).resolve()
    manifest = _load_json(manifest_path)
    altitudes = [float(value) for value in args.altitudes]
    selected_layers = _select_layers(manifest, altitudes)

    grids: List[Dict[str, Any]] = []
    for layer in selected_layers:
        npz_path = (ROOT / str(layer["artifact_paths"]["npz"])).resolve()
        grids.append(_load_grid(npz_path))

    height, width = _validate_common_geometry(grids)
    height_idx = _compose_height_index(altitudes, grids)
    rgba = _rgba_from_height_index(height_idx)

    out_png = (ROOT / args.output_png).resolve()
    out_meta = (ROOT / args.output_meta).resolve()
    _write_png(out_png, rgba)

    first = grids[0]
    occupied_ratio = float(np.mean((height_idx > 0).astype(np.float32)))
    meta = {
        "schema_name": "height_obstacle_composite",
        "schema_version": "1.0.0",
        "map_id": str(manifest["map_id"]),
        "source_manifest": _to_repo_rel(manifest_path),
        "source_layers": [str(layer["layer_id"]) for layer in selected_layers],
        "altitudes_m": altitudes,
        "grid_shape": {
            "height": height,
            "width": width,
        },
        "origin_x": float(first["origin_x"]),
        "origin_y": float(first["origin_y"]),
        "resolution_m": float(first["resolution"]),
        "bounds_world_xy_m": manifest["bounds_world_xy_m"],
        "occupied_ratio": occupied_ratio,
        "class_legend": [
            {"class_index": 0, "label": "free", "color_rgba": [248, 248, 248, 255]},
            {"class_index": 1, "label": "top_40_to_60m", "color_rgba": [77, 175, 74, 255]},
            {"class_index": 2, "label": "top_60_to_80m", "color_rgba": [255, 217, 47, 255]},
            {"class_index": 3, "label": "top_80_to_100m", "color_rgba": [255, 127, 0, 255]},
            {"class_index": 4, "label": "top_ge_100m", "color_rgba": [228, 26, 28, 255]},
        ],
        "output_png": _to_repo_rel(out_png),
    }
    out_meta.parent.mkdir(parents=True, exist_ok=True)
    out_meta.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[height_composite] png={out_png}")
    print(f"[height_composite] meta={out_meta}")
    print(f"[height_composite] occupied_ratio={occupied_ratio:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
