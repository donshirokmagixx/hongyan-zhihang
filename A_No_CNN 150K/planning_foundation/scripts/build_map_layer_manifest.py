import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional


ROOT = Path(__file__).resolve().parents[2]


def _load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _to_repo_rel(path_str: str) -> str:
    path = Path(path_str)
    if not path.is_absolute():
        path = (ROOT / path).resolve()
    try:
        return path.relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def _load_profile(path: Path) -> Dict[str, Any]:
    profile = _load_json(path)
    required = [
        "profile_id",
        "map_id",
        "coordinate_contract_id",
        "coordinate_contract_path",
        "expected_altitudes_m",
        "bounds_world_xy_m",
    ]
    for key in required:
        if key not in profile:
            raise ValueError(f"missing key in profile: {key}")
    return profile


def _derived_height_composite_entry(manifest_map_id: str) -> Optional[Dict[str, Any]]:
    png_path = (ROOT / "planning_foundation" / "data" / "derived" / "city_environ_height_composite.png").resolve()
    meta_path = (ROOT / "planning_foundation" / "data" / "derived" / "city_environ_height_composite.meta.json").resolve()
    if not png_path.exists() or not meta_path.exists():
        return None
    meta = _load_json(meta_path)
    if str(meta.get("map_id", "")) != str(manifest_map_id):
        return None
    return {
        "layer_id": "city_environ_height_composite",
        "kind": "height_obstacle_composite",
        "altitude_m": None,
        "altitudes_m": meta.get("altitudes_m", []),
        "bounds_world_xy_m": meta.get("bounds_world_xy_m", {}),
        "path": _to_repo_rel(png_path),
        "meta_path": _to_repo_rel(meta_path),
        "debug_path": None,
    }


def _score_layer(meta: Dict[str, Any]) -> float:
    width = float(meta.get("grid_width", 0))
    height = float(meta.get("grid_height", 0))
    occ = float(meta.get("occupied_ratio_final", 0.0))
    return width * height + occ


def _layer_record(meta_path: Path, meta: Dict[str, Any], recommended: bool) -> Dict[str, Any]:
    bounds = {
        "x_min": float(meta["x_min"]),
        "x_max": float(meta["x_max"]),
        "y_min": float(meta["y_min"]),
        "y_max": float(meta["y_max"]),
    }
    output_npz = _to_repo_rel(str(meta.get("output_npz", meta_path.with_suffix(".npz"))))
    output_png = _to_repo_rel(str(meta.get("output_png", meta_path.with_suffix(".png"))))
    output_debug_png: Optional[str] = None
    if "output_debug_png" in meta:
        output_debug_png = _to_repo_rel(str(meta["output_debug_png"]))

    return {
        "layer_id": meta_path.stem.replace(".meta", ""),
        "source_meta_path": _to_repo_rel(str(meta_path)),
        "altitude_m": float(meta["z_m"]),
        "method": str(meta.get("method", "unknown")),
        "resolution_m": float(meta["resolution_m"]),
        "inflate_m": float(meta.get("inflate_m", 0.0)),
        "bounds_world_xy_m": bounds,
        "grid_size_cells": {
            "width": int(meta["grid_width"]),
            "height": int(meta["grid_height"]),
        },
        "occupied_ratio_final": float(meta.get("occupied_ratio_final", 0.0)),
        "occupied_ratio_raw": float(meta.get("occupied_ratio_raw", 0.0)),
        "unknown_ratio_raw": float(meta.get("unknown_ratio_raw", 0.0)),
        "usable_for_planning": float(meta.get("occupied_ratio_final", 0.0)) > 1e-6,
        "recommended_for_altitude": bool(recommended),
        "artifact_paths": {
            "npz": output_npz,
            "png": output_png,
            "debug_png": output_debug_png,
        },
    }


def build_manifest(profile: Dict[str, Any], meta_paths: List[Path]) -> Dict[str, Any]:
    expected_altitudes = [float(v) for v in profile["expected_altitudes_m"]]

    def _is_expected_altitude(value: float) -> bool:
        for target in expected_altitudes:
            if abs(float(value) - float(target)) <= 1e-6:
                return True
        return False

    metas: List[Dict[str, Any]] = []
    for path in meta_paths:
        meta = _load_json(path)
        if "z_m" not in meta or "resolution_m" not in meta:
            continue
        if str(meta.get("method", "")) != "depth_scan_slice":
            continue
        if not _is_expected_altitude(float(meta["z_m"])):
            continue
        metas.append({"path": path, "meta": meta})

    best_by_altitude: Dict[float, Path] = {}
    for entry in metas:
        altitude = float(entry["meta"]["z_m"])
        current_best = best_by_altitude.get(altitude)
        if current_best is None:
            best_by_altitude[altitude] = entry["path"]
            continue
        old_meta = next(item["meta"] for item in metas if item["path"] == current_best)
        if _score_layer(entry["meta"]) > _score_layer(old_meta):
            best_by_altitude[altitude] = entry["path"]

    occupancy_layers: List[Dict[str, Any]] = []
    for entry in sorted(metas, key=lambda item: (float(item["meta"]["z_m"]), item["path"].name)):
        altitude = float(entry["meta"]["z_m"])
        usable = float(entry["meta"].get("occupied_ratio_final", 0.0)) > 1e-6
        occupancy_layers.append(
            _layer_record(
                meta_path=entry["path"],
                meta=entry["meta"],
                recommended=usable and best_by_altitude.get(altitude) == entry["path"],
            )
        )

    available_altitudes = sorted({float(layer["altitude_m"]) for layer in occupancy_layers if layer["usable_for_planning"]})
    missing_altitudes = [alt for alt in expected_altitudes if alt not in available_altitudes]
    raster_layers: List[Dict[str, Any]] = []
    for layer in occupancy_layers:
        raster_layers.append(
            {
                "layer_id": f"{layer['layer_id']}_preview",
                "source_layer_id": layer["layer_id"],
                "kind": "occupancy_preview_binary",
                "altitude_m": layer["altitude_m"],
                "bounds_world_xy_m": layer["bounds_world_xy_m"],
                "path": layer["artifact_paths"]["png"],
                "debug_path": layer["artifact_paths"]["debug_png"],
            }
        )
    composite_entry = _derived_height_composite_entry(str(profile["map_id"]))
    if composite_entry is not None:
        raster_layers.append(composite_entry)

    return {
        "schema_name": "map_layer_manifest",
        "schema_version": "1.0.0",
        "map_id": str(profile["map_id"]),
        "profile_id": str(profile["profile_id"]),
        "coordinate_contract_id": str(profile["coordinate_contract_id"]),
        "coordinate_contract_path": _to_repo_rel(str(profile["coordinate_contract_path"])),
        "expected_altitudes_m": expected_altitudes,
        "available_altitudes_m": available_altitudes,
        "missing_altitudes_m": missing_altitudes,
        "bounds_world_xy_m": profile["bounds_world_xy_m"],
        "occupancy_layers": occupancy_layers,
        "raster_layers": raster_layers,
        "semantic_layers": [
            {
                "layer_id": "city_environ_semantics_seed",
                "path": "planning_foundation/data/annotations/city_environ_semantics.seed.json",
                "schema_name": "site_annotations",
                "status": "seed",
            }
        ],
        "site_annotation_paths": [
            "planning_foundation/data/annotations/city_environ_sites.seed.json",
            "planning_foundation/data/annotations/city_environ_semantics.seed.json"
        ],
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a shared map layer manifest from generated meta files.")
    parser.add_argument(
        "--profile",
        default="planning_foundation/profiles/city_environ_scan_profile.json",
        help="scan profile json",
    )
    parser.add_argument(
        "--meta-glob",
        default="astar_stack/maps/generated/*.meta.json",
        help="glob for layer meta json files",
    )
    parser.add_argument(
        "--output",
        default="planning_foundation/data/manifests/city_environ_layers.json",
        help="manifest output path",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    profile_path = (ROOT / args.profile).resolve()
    profile = _load_profile(profile_path)
    meta_paths = sorted(ROOT.glob(args.meta_glob))
    if not meta_paths:
        raise FileNotFoundError(f"no meta files found by glob: {args.meta_glob}")

    manifest = build_manifest(profile, meta_paths)
    out_path = (ROOT / args.output).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[manifest] wrote {out_path}")
    print(f"[manifest] available_altitudes={manifest['available_altitudes_m']}")
    print(f"[manifest] missing_altitudes={manifest['missing_altitudes_m']}")
    print(f"[manifest] occupancy_layers={len(manifest['occupancy_layers'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
