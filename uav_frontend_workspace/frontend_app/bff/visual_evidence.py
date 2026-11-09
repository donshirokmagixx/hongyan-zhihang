"""M1 read-only AirSim capture and uncalibrated ORB baseline. Never sends flight commands."""
import argparse
import hashlib
import json
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", value):
        raise ValueError("Invalid identifier")
    return value


def write_json(file, data):
    file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_record(root, observation_id):
    file = root / "observations" / identifier(observation_id) / "metadata.json"
    data = json.loads(file.read_text(encoding="utf-8"))
    image = file.parent / "image.png"
    if hashlib.sha256(image.read_bytes()).hexdigest() != data["sha256"]:
        raise ValueError("Image hash mismatch")
    return data, image


def features(image, roi=None):
    import cv2
    import numpy as np
    data = cv2.imdecode(np.frombuffer(Path(image).read_bytes(), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    if data is None:
        raise ValueError("Cannot decode image")
    if roi:
        x, y, w, h = roi
        data = data[y:y+h, x:x+w]
    if min(data.shape) < 32:
        raise ValueError("Image/ROI too small")
    keypoints, descriptors = cv2.ORB_create(nfeatures=800).detectAndCompute(data, None)
    quality = {"width": int(data.shape[1]), "height": int(data.shape[0]),
               "keypoints": len(keypoints), "laplacianVariance": float(cv2.Laplacian(data, cv2.CV_64F).var())}
    return keypoints, descriptors, quality


def compare_images(reference, query, roi=None):
    import cv2
    import numpy as np
    kr, dr, _ = features(reference, roi)
    kq, dq, quality = features(query)
    if dr is None or dq is None or len(dr) < 8 or len(dq) < 8:
        return {"inliers": 0, "goodMatches": 0, "inlierRatio": 0.0, "quality": quality}
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(dr, dq, k=2)
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < 0.75 * p[1].distance]
    count = 0
    if len(good) >= 4:
        a = np.float32([kr[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
        b = np.float32([kq[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
        _, mask = cv2.findHomography(a, b, cv2.RANSAC, 3.0)
        count = int(mask.sum()) if mask is not None else 0
    return {"inliers": count, "goodMatches": len(good), "inlierRatio": count / max(len(good), 1), "quality": quality}


def capture(root, poi_id, split, session_id, scene_version, mission_id, acquisition_run_id=""):
    import airsim
    catalog = json.loads((root / "index.json").read_text(encoding="utf-8"))
    if poi_id not in [p["poiId"] for p in catalog["pois"]]:
        raise ValueError("Unknown formal POI")
    for value in [session_id, scene_version]:
        identifier(value)
    if mission_id:
        identifier(mission_id)
    if acquisition_run_id:
        identifier(acquisition_run_id)
    client = airsim.MultirotorClient(ip="127.0.0.1", port=41451, timeout_value=4)
    if not client.ping():
        raise RuntimeError("AirSim RPC unavailable; start the known simulator separately")
    start = time.monotonic()
    frames = client.simGetImages([airsim.ImageRequest("0", airsim.ImageType.Scene, False, True)])
    if not frames or not frames[0].image_data_uint8:
        raise RuntimeError("No valid camera image")
    frame = frames[0]
    sensor_time = int(frame.time_stamp)
    if sensor_time <= 0:
        raise RuntimeError("Missing sensor timestamp")
    oid = "obs-" + uuid.uuid4().hex
    folder = root / "observations" / oid
    folder.mkdir(parents=True, exist_ok=False)
    image_bytes = bytes(frame.image_data_uint8)
    (folder / "image.png").write_bytes(image_bytes)
    _, _, quality = features(folder / "image.png")
    position = frame.camera_position
    orientation = frame.camera_orientation
    record = {
        "schemaVersion": "1.0", "observationId": oid, "candidatePoiId": poi_id,
        "missionId": mission_id, "split": split, "sessionId": session_id,
        "acquisitionRunId": acquisition_run_id or None,
        "sceneVersion": scene_version, "sourceMode": "airsim_live", "receivedAt": utc_now(),
        "sensorTimestampNs": str(sensor_time), "sensorClockDomain": "airsim_simulation",
        "requestDurationMs": round((time.monotonic() - start) * 1000, 2),
        "cameraId": "0", "poseFrame": "airsim_ned", "poseKind": "camera_pose_from_image_response",
        "cameraPosition": {"x": position.x_val, "y": position.y_val, "z": position.z_val},
        "cameraOrientation": {"w": orientation.w_val, "x": orientation.x_val, "y": orientation.y_val, "z": orientation.z_val},
        "sha256": hashlib.sha256(image_bytes).hexdigest(), "quality": quality,
        "review": {"state": "pending", "roi": None, "reviewer": None},
        "note": "Selected POI is only a label candidate; camera proximity is not identity evidence.",
    }
    write_json(folder / "metadata.json", record)
    return record


def review(root, observation_id, reviewer, roi, approve):
    record, image = load_record(root, observation_id)
    if record["split"] != "reference":
        raise ValueError("Only reference captures may be reviewed as reference images")
    if not reviewer.strip():
        raise ValueError("Named reviewer required")
    if approve:
        if not roi or len(roi) != 4 or any(not isinstance(v, int) for v in roi):
            raise ValueError("Explicit integer target ROI x,y,width,height required")
        x, y, w, h = roi
        q = record["quality"]
        if x < 0 or y < 0 or w < 32 or h < 32 or x+w > q["width"] or y+h > q["height"]:
            raise ValueError("Invalid target ROI")
        features(image, roi)
    previous = record["review"]
    record["review"] = {"state": "approved" if approve else "rejected", "roi": roi if approve else None,
                        "reviewer": reviewer, "reviewedAt": utc_now()}
    with (image.parent / "review_history.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"before": previous, "after": record["review"]}, ensure_ascii=False) + "\n")
    write_json(image.parent / "metadata.json", record)
    return record


def verify(root, observation_id, requested_poi):
    query, image = load_record(root, observation_id)
    if query["split"] != "query":
        raise ValueError("A reference cannot also be the query")
    rows, excluded = [], []
    for file in sorted((root / "observations").glob("*/metadata.json")):
        ref = json.loads(file.read_text(encoding="utf-8"))
        if ref["split"] != "reference" or ref["review"]["state"] != "approved":
            continue
        reason = None
        if ref["sceneVersion"] != query["sceneVersion"]:
            reason = "scene_version_mismatch"
        elif ref["sessionId"] == query["sessionId"]:
            reason = "same_capture_session"
        elif ref["sha256"] == query["sha256"]:
            reason = "duplicate_image"
        elif not ref.get("acquisitionRunId") or not query.get("acquisitionRunId"):
            reason = "missing_acquisition_run"
        elif ref["acquisitionRunId"] == query["acquisitionRunId"]:
            reason = "same_acquisition_run"
        if reason:
            excluded.append({"observationId": ref["observationId"], "reason": reason})
            continue
        ref, ref_image = load_record(root, ref["observationId"])
        score = compare_images(ref_image, image, ref["review"]["roi"])
        rows.append({"poiId": ref["candidatePoiId"], "referenceId": ref["observationId"], **score})
    rows.sort(key=lambda row: row["inliers"], reverse=True)
    # Collapse multiple references of one target before comparing target ambiguity.
    best = {}
    for row in rows:
        if row["poiId"] not in best:
            best[row["poiId"]] = row
    ranked = list(best.values())
    reasons = ["uncalibrated_local_feature_baseline", "no_live_completion_monitor"]
    if not ranked:
        reasons.append("no_eligible_reference")
    elif ranked[0]["inliers"] < 8:
        reasons.append("insufficient_geometric_support")
    elif len(ranked) > 1 and ranked[0]["inliers"] - ranked[1]["inliers"] < 4:
        reasons.append("ambiguous_candidates")
    if ranked and ranked[0]["poiId"] != requested_poi:
        reasons.append("requested_target_disagrees")
    result = {"schemaVersion": "1.0", "evidenceId": "evidence-" + uuid.uuid4().hex,
              "observationId": observation_id, "requestedPoiId": requested_poi,
              "missionId": query.get("missionId"), "createdAt": utc_now(),
              "state": "unknown", "verified": False, "sourceMode": "offline_replay",
              "backend": "orb_hamming_ransac_v1", "calibration": "not_calibrated",
              "reasonCodes": reasons, "candidates": ranked, "excluded": excluded,
              "note": "Scores are geometric support counts, not confidence probabilities. No flight action or mission completion is authorized."}
    folder = root / "evidence"
    folder.mkdir(exist_ok=True)
    write_json(folder / (result["evidenceId"] + ".json"), result)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["capture", "review", "verify"])
    parser.add_argument("--root", required=True)
    parser.add_argument("--poi", default="")
    parser.add_argument("--split", choices=["reference", "query"], default="reference")
    parser.add_argument("--session", default="")
    parser.add_argument("--scene-version", default="")
    parser.add_argument("--mission", default="")
    parser.add_argument("--acquisition-run", default="")
    parser.add_argument("--observation", default="")
    parser.add_argument("--reviewer", default="")
    parser.add_argument("--roi", nargs=4, type=int)
    parser.add_argument("--approve", action="store_true")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    if args.command == "capture":
        result = capture(root, args.poi, args.split, args.session, args.scene_version, args.mission, args.acquisition_run)
    elif args.command == "review":
        result = review(root, args.observation, args.reviewer, args.roi, args.approve)
    else:
        result = verify(root, args.observation, args.poi)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except Exception as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        sys.exit(1)
