import argparse
import json
from pathlib import Path
from typing import Any, Dict, Iterable


ROOT = Path(__file__).resolve().parents[2]


def _load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _require_keys(doc: Dict[str, Any], keys: Iterable[str], context: str) -> None:
    for key in keys:
        if key not in doc:
            raise ValueError(f"{context}: missing key '{key}'")


def _validate_bounds(bounds: Dict[str, Any], context: str) -> None:
    _require_keys(bounds, ["x_min", "x_max", "y_min", "y_max"], context)
    if float(bounds["x_max"]) <= float(bounds["x_min"]):
        raise ValueError(f"{context}: invalid x bounds")
    if float(bounds["y_max"]) <= float(bounds["y_min"]):
        raise ValueError(f"{context}: invalid y bounds")


def _validate_xy_pair(values: Any, context: str) -> None:
    if not isinstance(values, list) or len(values) != 2:
        raise ValueError(f"{context}: expected [x, y]")
    float(values[0])
    float(values[1])


def validate_coordinate_contract(doc: Dict[str, Any]) -> None:
    _require_keys(doc, ["schema_name", "schema_version", "contract_id", "world_xy_frame", "altitude_frame", "grid_indexing"], "coordinate_contract")
    if doc["schema_name"] != "coordinate_contract":
        raise ValueError("coordinate_contract: wrong schema_name")


def validate_map_layer_manifest(doc: Dict[str, Any], check_files: bool) -> None:
    _require_keys(
        doc,
        [
            "schema_name",
            "schema_version",
            "map_id",
            "coordinate_contract_id",
            "coordinate_contract_path",
            "expected_altitudes_m",
            "available_altitudes_m",
            "missing_altitudes_m",
            "bounds_world_xy_m",
            "occupancy_layers",
            "site_annotation_paths"
        ],
        "map_layer_manifest",
    )
    if doc["schema_name"] != "map_layer_manifest":
        raise ValueError("map_layer_manifest: wrong schema_name")
    _validate_bounds(doc["bounds_world_xy_m"], "map_layer_manifest.bounds_world_xy_m")
    for index, layer in enumerate(doc["occupancy_layers"]):
        ctx = f"occupancy_layers[{index}]"
        _require_keys(
            layer,
            [
                "layer_id",
                "altitude_m",
                "method",
                "resolution_m",
                "inflate_m",
                "bounds_world_xy_m",
                "grid_size_cells",
                "occupied_ratio_final",
                "usable_for_planning",
                "recommended_for_altitude",
                "artifact_paths"
            ],
            ctx,
        )
        _validate_bounds(layer["bounds_world_xy_m"], f"{ctx}.bounds_world_xy_m")
        if check_files:
            if "source_meta_path" in layer:
                meta_path = ROOT / str(layer["source_meta_path"])
                if not meta_path.exists():
                    raise FileNotFoundError(f"{ctx}: missing file {meta_path}")
            for value in layer["artifact_paths"].values():
                if value is None:
                    continue
                path = ROOT / str(value)
                if not path.exists():
                    raise FileNotFoundError(f"{ctx}: missing artifact {path}")
    if check_files:
        contract_path = ROOT / str(doc["coordinate_contract_path"])
        if not contract_path.exists():
            raise FileNotFoundError(f"map_layer_manifest: missing contract {contract_path}")
        for item in doc["site_annotation_paths"]:
            path = ROOT / str(item)
            if not path.exists():
                raise FileNotFoundError(f"map_layer_manifest: missing site annotation file {path}")


def validate_site_annotations(doc: Dict[str, Any]) -> None:
    _require_keys(doc, ["schema_name", "schema_version", "map_id", "features"], "site_annotations")
    if doc["schema_name"] != "site_annotations":
        raise ValueError("site_annotations: wrong schema_name")
    for index, feature in enumerate(doc["features"]):
        ctx = f"features[{index}]"
        _require_keys(feature, ["feature_id", "feature_type", "geometry", "properties"], ctx)
        geom = feature["geometry"]
        _require_keys(geom, ["type"], f"{ctx}.geometry")
        gtype = geom["type"]
        if gtype == "Point":
            _require_keys(geom, ["coordinates_world_xy_m"], f"{ctx}.geometry")
            _validate_xy_pair(geom["coordinates_world_xy_m"], f"{ctx}.geometry.coordinates_world_xy_m")
        elif gtype == "Polygon":
            _require_keys(geom, ["ring_world_xy_m"], f"{ctx}.geometry")
            if not isinstance(geom["ring_world_xy_m"], list) or len(geom["ring_world_xy_m"]) < 3:
                raise ValueError(f"{ctx}.geometry.ring_world_xy_m: polygon needs at least 3 points")
            for point_index, point in enumerate(geom["ring_world_xy_m"]):
                _validate_xy_pair(point, f"{ctx}.geometry.ring_world_xy_m[{point_index}]")
        else:
            raise ValueError(f"{ctx}.geometry.type: unsupported type {gtype}")


def validate_mission_request(doc: Dict[str, Any]) -> None:
    _require_keys(
        doc,
        ["schema_name", "schema_version", "mission_id", "mission_type", "map_id", "planner_profile", "start", "goal", "constraints"],
        "mission_request",
    )
    if doc["schema_name"] != "mission_request":
        raise ValueError("mission_request: wrong schema_name")
    for key in ["start", "goal"]:
        ref = doc[key]
        if "site_id" not in ref and "fallback_world_xy_m" not in ref and "world_xy_m" not in ref:
            raise ValueError(f"mission_request.{key}: need site_id or world_xy_m")
        if "fallback_world_xy_m" in ref:
            _validate_xy_pair(ref["fallback_world_xy_m"], f"mission_request.{key}.fallback_world_xy_m")
        if "world_xy_m" in ref:
            _validate_xy_pair(ref["world_xy_m"], f"mission_request.{key}.world_xy_m")
    constraints = doc["constraints"]
    if "fixed_altitude_m" in constraints and float(constraints["fixed_altitude_m"]) <= 0:
        raise ValueError("mission_request.constraints.fixed_altitude_m must be positive")


def validate_planning_response(doc: Dict[str, Any]) -> None:
    _require_keys(
        doc,
        ["schema_name", "schema_version", "plan_id", "mission_id", "planner_id", "status", "selected_altitude_m", "route_world_xy_m", "validation"],
        "planning_response",
    )
    if doc["schema_name"] != "planning_response":
        raise ValueError("planning_response: wrong schema_name")
    if float(doc["selected_altitude_m"]) <= 0:
        raise ValueError("planning_response.selected_altitude_m must be positive")
    route = doc["route_world_xy_m"]
    if not isinstance(route, list) or len(route) < 2:
        raise ValueError("planning_response.route_world_xy_m must contain at least 2 points")
    for index, point in enumerate(route):
        _validate_xy_pair(point, f"planning_response.route_world_xy_m[{index}]")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Lightweight validator for planning foundation JSON payloads.")
    parser.add_argument("json_path", help="path to json file")
    parser.add_argument(
        "--kind",
        choices=[
            "coordinate_contract",
            "map_layer_manifest",
            "site_annotations",
            "mission_request",
            "planning_response",
        ],
        default=None,
        help="override schema kind",
    )
    parser.add_argument("--check-files", action="store_true", help="verify repo-relative files for manifests")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    input_path = Path(args.json_path)
    path = input_path if input_path.is_absolute() else (ROOT / input_path).resolve()
    doc = _load_json(path)
    kind = args.kind or str(doc.get("schema_name", ""))
    validators = {
        "coordinate_contract": lambda payload: validate_coordinate_contract(payload),
        "map_layer_manifest": lambda payload: validate_map_layer_manifest(payload, args.check_files),
        "site_annotations": lambda payload: validate_site_annotations(payload),
        "mission_request": lambda payload: validate_mission_request(payload),
        "planning_response": lambda payload: validate_planning_response(payload),
    }
    if kind not in validators:
        raise ValueError(f"unsupported schema kind: {kind}")
    validators[kind](doc)
    print(f"[validate] ok: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
