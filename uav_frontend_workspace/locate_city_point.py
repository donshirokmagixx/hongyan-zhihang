import argparse
import json
import math
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import airsim


WORKSPACE_ROOT = Path(__file__).resolve().parent
DEFAULT_ANNOTATION_FILES = [
    WORKSPACE_ROOT / "city_environ_poi_candidates.json",
    Path(r"E:\AUTMS\A_No_CNN 150K\planning_foundation\data\annotations\city_environ_sites.seed.json"),
    Path(r"E:\AUTMS\A_No_CNN 150K\planning_foundation\data\annotations\city_environ_semantics.seed.json"),
]


def load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def iter_features(paths: Iterable[Path]) -> Iterable[Tuple[Path, Dict[str, Any]]]:
    for path in paths:
        if not path.exists():
            continue
        data = load_json(path)
        for feature in data.get("features", []):
            yield path, feature


def get_feature_xy(feature: Dict[str, Any]) -> Tuple[float, float]:
    geom = feature.get("geometry", {})
    if geom.get("type") != "Point":
        raise ValueError(f"feature {feature.get('feature_id')} is not a Point")
    coords = geom.get("coordinates_world_xy_m", [])
    if len(coords) != 2:
        raise ValueError(f"feature {feature.get('feature_id')} has invalid coordinates")
    return float(coords[0]), float(coords[1])


def resolve_feature_target(
    feature: Dict[str, Any],
    source_path: Optional[Path],
    altitude_override: Optional[float],
) -> Tuple[float, float, float, Optional[str], Optional[str], str]:
    x, y = get_feature_xy(feature)
    props = feature.get("properties", {})
    altitude = float(altitude_override) if altitude_override is not None else float(props.get("preferred_altitude_m", 80.0))
    feature_id = str(feature.get("feature_id", ""))
    return x, y, altitude, str(source_path) if source_path else None, str(feature.get("feature_type", "poi")), feature_id


def find_feature(paths: Iterable[Path], feature_id: str) -> Tuple[Path, Dict[str, Any]]:
    for path, feature in iter_features(paths):
        if str(feature.get("feature_id")) == feature_id:
            return path, feature
    raise KeyError(f"feature_id not found: {feature_id}")


def list_features(paths: Iterable[Path]) -> None:
    rows: List[str] = []
    for path, feature in iter_features(paths):
        try:
            x, y = get_feature_xy(feature)
        except ValueError:
            continue
        props = feature.get("properties", {})
        altitude = props.get("preferred_altitude_m", "-")
        rows.append(
            f"{feature.get('feature_id'):<28}  "
            f"type={feature.get('feature_type', '-'):<18}  "
            f"x={x:>7.1f} y={y:>7.1f}  "
            f"alt={altitude:<6}  "
            f"file={path.name}"
        )
    if not rows:
        print("No point features found.")
        return
    print("\n".join(rows))


def planning_to_airsim_z(altitude_m: float) -> float:
    return -abs(float(altitude_m))


def pose_to_tuple(client: airsim.MultirotorClient) -> Tuple[float, float, float]:
    pose = client.simGetVehiclePose()
    return (
        float(pose.position.x_val),
        float(pose.position.y_val),
        float(pose.position.z_val),
    )


def resolve_target(args: argparse.Namespace, annotation_files: List[Path]) -> Tuple[float, float, float, Optional[str], Optional[str], Optional[str]]:
    if args.feature_id:
        source_path, feature = find_feature(annotation_files, args.feature_id)
        return resolve_feature_target(feature, source_path, args.altitude)

    if args.x is None or args.y is None:
        raise ValueError("provide either --feature-id or both --x and --y")

    altitude = float(args.altitude) if args.altitude is not None else 80.0
    return float(args.x), float(args.y), altitude, None, None, None


def ensure_ready(client: airsim.MultirotorClient) -> None:
    client.confirmConnection()
    client.enableApiControl(True)
    client.armDisarm(True)


def reset_and_reacquire(client: airsim.MultirotorClient) -> None:
    client.reset()
    time.sleep(1.0)
    client.confirmConnection()
    client.enableApiControl(True)
    client.armDisarm(True)


def maybe_takeoff(client: airsim.MultirotorClient) -> None:
    x, y, z = pose_to_tuple(client)
    if z > -1.0:
        client.takeoffAsync().join()


def fly_to_target(client: airsim.MultirotorClient, x: float, y: float, z: float, speed: float) -> None:
    maybe_takeoff(client)
    client.moveToPositionAsync(x, y, z, speed).join()
    client.hoverAsync().join()


def teleport_to_target(
    client: airsim.MultirotorClient,
    x: float,
    y: float,
    z: float,
    yaw_deg: Optional[float],
    ignore_collision: bool = True,
) -> None:
    pose = client.simGetVehiclePose()
    orientation = pose.orientation
    if yaw_deg is not None:
        orientation = airsim.to_quaternion(0.0, 0.0, math.radians(float(yaw_deg)))
    new_pose = airsim.Pose(airsim.Vector3r(x, y, z), orientation)
    client.simSetVehiclePose(new_pose, ignore_collision)
    time.sleep(0.5)
    try:
        client.hoverAsync().join()
    except Exception:
        pass


def roof_snap_to_target(
    client: airsim.MultirotorClient,
    x: float,
    y: float,
    target_altitude: float,
    yaw_deg: Optional[float],
    descent_speed: float = 1.5,
    step_m: float = 2.0,
    top_altitude_m: float = 140.0,
    min_altitude_m: float = 3.0,
    clearance_m: float = 1.5,
) -> None:
    """
    Put the drone above the XY target, then descend vertically until it hits a
    roof/ground surface. After first contact or blocked descent, move slightly
    upward so the user can inspect the surface from just above it.
    """
    reset_and_reacquire(client)

    start_altitude = max(float(top_altitude_m), float(target_altitude) + 30.0)
    start_z = planning_to_airsim_z(start_altitude)
    teleport_to_target(client, x, y, start_z, yaw_deg, ignore_collision=True)

    contact_pose: Optional[Tuple[float, float, float]] = None
    previous_pose = pose_to_tuple(client)

    probe_altitude = start_altitude - step_m
    while probe_altitude >= min_altitude_m:
        probe_z = planning_to_airsim_z(probe_altitude)
        client.moveToPositionAsync(x, y, probe_z, descent_speed).join()
        time.sleep(0.15)

        current_pose = pose_to_tuple(client)
        collision = client.simGetCollisionInfo()

        blocked = abs(current_pose[2] - probe_z) > 1.5
        if collision.has_collided or blocked:
            contact_pose = current_pose
            break

        previous_pose = current_pose
        probe_altitude -= step_m

    if contact_pose is None:
        contact_pose = previous_pose

    observation_z = contact_pose[2] - abs(clearance_m)
    client.moveToPositionAsync(x, y, observation_z, 1.0).join()
    client.hoverAsync().join()


def print_target_summary(
    x: float,
    y: float,
    altitude: float,
    source_path: Optional[str],
    feature_type: Optional[str],
    feature_id: Optional[str],
) -> None:
    airsim_z = planning_to_airsim_z(altitude)
    print("Resolved target:")
    if feature_id:
        print(f"  feature_id : {feature_id}")
    if source_path:
        print(f"  source     : {source_path}")
    if feature_type:
        print(f"  type       : {feature_type}")
    print(f"  planning   : x={x:.2f}, y={y:.2f}, altitude={altitude:.2f}m")
    print(f"  airsim xyz : ({x:.2f}, {y:.2f}, {airsim_z:.2f})")


def move_client_to_target(
    client: airsim.MultirotorClient,
    x: float,
    y: float,
    altitude: float,
    mode: str,
    speed: float,
    yaw: Optional[float],
) -> None:
    airsim_z = planning_to_airsim_z(altitude)
    if mode == "fly":
        fly_to_target(client, x, y, airsim_z, speed)
    elif mode == "roof":
        roof_snap_to_target(client, x, y, altitude, yaw)
    else:
        # Teleport after collisions can be ignored by physics/controller state
        # unless we reset and reacquire API control first.
        reset_and_reacquire(client)
        teleport_to_target(client, x, y, airsim_z, yaw)


def get_latest_candidate_feature(annotation_file: Path) -> Optional[Dict[str, Any]]:
    if not annotation_file.exists():
        return None
    data = load_json(annotation_file)
    features = data.get("features", [])
    if not features:
        return None
    for feature in reversed(features):
        if feature.get("geometry", {}).get("type") == "Point":
            return feature
    return None


def feature_signature(feature: Dict[str, Any], altitude_override: Optional[float]) -> Tuple[str, float, float, float]:
    x, y = get_feature_xy(feature)
    props = feature.get("properties", {})
    altitude = float(altitude_override) if altitude_override is not None else float(props.get("preferred_altitude_m", 80.0))
    return (
        str(feature.get("feature_id", "")),
        round(float(x), 6),
        round(float(y), 6),
        round(float(altitude), 6),
    )


def watch_candidates(
    annotation_file: Path,
    client: airsim.MultirotorClient,
    altitude_override: Optional[float],
    mode: str,
    speed: float,
    yaw: Optional[float],
    poll_seconds: float,
) -> None:
    print(f"Watching candidate file: {annotation_file}")
    print("Save a new point in the 2D annotation UI, and the drone will move to the latest saved point.")
    last_mtime: Optional[float] = None
    last_signature: Optional[Tuple[str, float, float, float]] = None

    if annotation_file.exists():
        try:
            data = load_json(annotation_file)
            point_features = [f for f in data.get("features", []) if f.get("geometry", {}).get("type") == "Point"]
            if point_features:
                last_signature = feature_signature(point_features[-1], altitude_override)
            last_mtime = annotation_file.stat().st_mtime
        except Exception:
            pass

    while True:
        try:
            if not annotation_file.exists():
                time.sleep(poll_seconds)
                continue

            current_mtime = annotation_file.stat().st_mtime
            if last_mtime is not None and current_mtime == last_mtime:
                time.sleep(poll_seconds)
                continue

            data = load_json(annotation_file)
            features = [f for f in data.get("features", []) if f.get("geometry", {}).get("type") == "Point"]
            if features:
                latest = features[-1]
                current_signature = feature_signature(latest, altitude_override)
            else:
                current_signature = None

            if features and current_signature != last_signature:
                x, y, altitude, source_path, feature_type, feature_id = resolve_feature_target(latest, annotation_file, altitude_override)
                print("\nDetected new candidate point.")
                print_target_summary(x, y, altitude, source_path, feature_type, feature_id)
                move_client_to_target(client, x, y, altitude, mode, speed, yaw)
                final_x, final_y, final_z = pose_to_tuple(client)
                print("Final vehicle pose:")
                print(f"  x={final_x:.2f}, y={final_y:.2f}, z={final_z:.2f}")
                print("Inspect the 3D scene, then go back to the 2D tool and save the next point.\n")
                last_signature = current_signature
            last_mtime = current_mtime
            time.sleep(poll_seconds)
        except KeyboardInterrupt:
            print("\nStopped watching candidate file.")
            return
        except Exception as exc:
            print(f"[WARN] watcher error: {exc}")
            time.sleep(poll_seconds)


def main() -> None:
    parser = argparse.ArgumentParser(description="Locate a CityEnviron point in 3D by flying or teleporting the drone.")
    parser.add_argument("--feature-id", help="feature_id from annotation JSON")
    parser.add_argument("--x", type=float, help="world x in planning coordinates")
    parser.add_argument("--y", type=float, help="world y in planning coordinates")
    parser.add_argument("--altitude", type=float, default=None, help="planning altitude in meters (positive up)")
    parser.add_argument("--speed", type=float, default=6.0, help="fly speed in m/s when mode=fly")
    parser.add_argument("--mode", choices=["fly", "teleport", "roof"], default="fly", help="how to move the drone")
    parser.add_argument("--yaw", type=float, default=None, help="optional yaw in degrees for teleport mode")
    parser.add_argument("--vehicle-name", default="", help="vehicle name if not default")
    parser.add_argument("--dry-run", action="store_true", help="print target without connecting to AirSim")
    parser.add_argument("--list", action="store_true", help="list all point features from annotation files and exit")
    parser.add_argument("--watch-candidates", action="store_true", help="watch the candidate annotation file and auto-locate each newly saved point")
    parser.add_argument("--poll-seconds", type=float, default=1.0, help="poll interval when --watch-candidates is used")
    parser.add_argument(
        "--annotation-file",
        action="append",
        default=[],
        help="extra annotation file to search; can be repeated",
    )
    args = parser.parse_args()

    annotation_files = [Path(p) for p in args.annotation_file] if args.annotation_file else []
    annotation_files = annotation_files + [p for p in DEFAULT_ANNOTATION_FILES if p not in annotation_files]

    if args.list:
        list_features(annotation_files)
        return

    if args.watch_candidates:
        candidate_file = WORKSPACE_ROOT / "city_environ_poi_candidates.json"
        if args.dry_run:
            print(f"Would watch: {candidate_file}")
            return
        client = airsim.MultirotorClient()
        ensure_ready(client)
        watch_candidates(candidate_file, client, args.altitude, args.mode, args.speed, args.yaw, args.poll_seconds)
        return

    x, y, altitude, source_path, feature_type, feature_id = resolve_target(args, annotation_files)
    print_target_summary(x, y, altitude, source_path, feature_type, feature_id or args.feature_id)

    if args.dry_run:
        return

    client = airsim.MultirotorClient()
    ensure_ready(client)
    move_client_to_target(client, x, y, altitude, args.mode, args.speed, args.yaw)

    final_x, final_y, final_z = pose_to_tuple(client)
    print("Final vehicle pose:")
    print(f"  x={final_x:.2f}, y={final_y:.2f}, z={final_z:.2f}")
    print("Now inspect the 3D scene around this location and decide whether the naming is reasonable.")


if __name__ == "__main__":
    main()
