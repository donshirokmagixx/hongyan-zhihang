import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Tuple


ROOT = Path(__file__).resolve().parents[2]


def _load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _parse_coords(flat_values: List[float]) -> List[Tuple[float, float]]:
    if len(flat_values) < 2 or len(flat_values) % 2 != 0:
        raise ValueError("coords must contain x y pairs")
    pairs: List[Tuple[float, float]] = []
    for index in range(0, len(flat_values), 2):
        pairs.append((float(flat_values[index]), float(flat_values[index + 1])))
    return pairs


def _parse_properties(items: List[str]) -> Dict[str, Any]:
    props: Dict[str, Any] = {}
    for item in items:
        if "=" not in item:
            raise ValueError(f"property must use key=value form: {item}")
        key, raw_value = item.split("=", 1)
        key = key.strip()
        raw_value = raw_value.strip()
        if not key:
            raise ValueError(f"property key is empty: {item}")
        try:
            props[key] = json.loads(raw_value)
        except json.JSONDecodeError:
            props[key] = raw_value
    return props


def _validate_points_within_bounds(points: List[Tuple[float, float]], manifest: Dict[str, Any]) -> None:
    bounds = manifest["bounds_world_xy_m"]
    x_min = float(bounds["x_min"])
    x_max = float(bounds["x_max"])
    y_min = float(bounds["y_min"])
    y_max = float(bounds["y_max"])
    for point in points:
        x, y = point
        if x < x_min or x > x_max or y < y_min or y > y_max:
            raise ValueError(f"point out of bounds: ({x}, {y}) not in [{x_min}, {x_max}] x [{y_min}, {y_max}]")


def _build_feature(args: argparse.Namespace) -> Dict[str, Any]:
    points = _parse_coords(args.coords)
    if args.geometry == "point" and len(points) != 1:
        raise ValueError("point geometry requires exactly one x y pair")
    if args.geometry == "polygon" and len(points) < 3:
        raise ValueError("polygon geometry requires at least three x y pairs")

    if args.geometry == "point":
        geometry = {
            "type": "Point",
            "coordinates_world_xy_m": [points[0][0], points[0][1]],
        }
    else:
        geometry = {
            "type": "Polygon",
            "ring_world_xy_m": [[x, y] for x, y in points],
        }

    feature: Dict[str, Any] = {
        "feature_id": args.feature_id,
        "feature_type": args.feature_type,
        "geometry": geometry,
        "labels": args.label or [],
        "properties": _parse_properties(args.property or []),
    }
    return feature


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Append or replace one semantic/site annotation feature.")
    parser.add_argument(
        "--annotation-file",
        default="planning_foundation/data/annotations/city_environ_semantics.seed.json",
        help="annotation json path",
    )
    parser.add_argument(
        "--manifest",
        default="planning_foundation/data/manifests/city_environ_layers.json",
        help="map manifest used for bounds validation",
    )
    parser.add_argument("--feature-id", required=True)
    parser.add_argument("--feature-type", required=True)
    parser.add_argument("--geometry", choices=["point", "polygon"], required=True)
    parser.add_argument("--coords", nargs="+", type=float, required=True, help="flat x y list")
    parser.add_argument("--label", action="append", default=[], help="repeatable labels")
    parser.add_argument("--property", action="append", default=[], help="repeatable key=value property")
    parser.add_argument("--replace", action="store_true", help="replace existing feature with same id")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    ann_path = (ROOT / args.annotation_file).resolve()
    manifest_path = (ROOT / args.manifest).resolve()

    if ann_path.exists():
        annotation_doc = _load_json(ann_path)
    else:
        annotation_doc = {
            "schema_name": "site_annotations",
            "schema_version": "1.0.0",
            "map_id": "city_environ",
            "features": [],
        }

    manifest = _load_json(manifest_path)
    feature = _build_feature(args)
    points = _parse_coords(args.coords)
    _validate_points_within_bounds(points, manifest)

    existing = annotation_doc.get("features", [])
    filtered = [item for item in existing if item.get("feature_id") != args.feature_id]
    if len(filtered) != len(existing) and not args.replace:
        raise ValueError(f"feature already exists: {args.feature_id}. Use --replace to overwrite.")
    filtered.append(feature)
    annotation_doc["features"] = filtered

    ann_path.parent.mkdir(parents=True, exist_ok=True)
    ann_path.write_text(json.dumps(annotation_doc, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[annotation] wrote {ann_path}")
    print(f"[annotation] feature_id={args.feature_id}")
    print(f"[annotation] feature_type={args.feature_type}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
