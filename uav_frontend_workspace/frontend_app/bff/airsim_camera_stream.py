import argparse
import base64
import contextlib
import io
import json
import sys
import time


def emit(payload):
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True, write_through=True)
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(line_buffering=True, write_through=True)

    parser = argparse.ArgumentParser()
    parser.add_argument("--strategy", default="astar")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--vehicle-name", default="")
    parser.add_argument("--interval", type=float, default=0.45)
    parser.add_argument(
        "--camera",
        action="append",
        dest="cameras",
        default=[],
    )
    args = parser.parse_args()

    try:
        import airsim
    except Exception:
        emit(
            {
                "strategy": args.strategy,
                "state": "error",
                "cameraId": "front_center",
                "mimeType": "image/png",
                "imageBase64": None,
                "width": None,
                "height": None,
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "note": "实时相机环境暂不可用，当前仅保留任务主舞台展示。",
            }
        )
        return 1

    candidate_cameras = args.cameras or ["0", "front_center", "front"]
    last_wait_emit = 0.0

    while True:
        try:
            client = airsim.MultirotorClient(ip=args.host)
            with contextlib.redirect_stdout(io.StringIO()):
                client.confirmConnection()
            break
        except Exception:
            now = time.time()
            if now - last_wait_emit > 2.5:
                emit(
                    {
                        "strategy": args.strategy,
                        "state": "waiting",
                        "cameraId": candidate_cameras[0],
                        "mimeType": "image/png",
                        "imageBase64": None,
                        "width": None,
                        "height": None,
                        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "note": "正在等待 AirSim 场景画面接入。",
                    }
                )
                last_wait_emit = now
            time.sleep(max(args.interval, 0.8))

    while True:
        try:
            frame_sent = False
            for camera_name in candidate_cameras:
                response = client.simGetImages(
                    [
                        airsim.ImageRequest(
                            camera_name,
                            airsim.ImageType.Scene,
                            False,
                            True,
                        )
                    ],
                    vehicle_name=args.vehicle_name,
                )[0]

                image_bytes = bytes(response.image_data_uint8 or b"")
                if not image_bytes:
                    continue

                emit(
                    {
                        "strategy": args.strategy,
                        "state": "live",
                        "cameraId": camera_name,
                        "mimeType": "image/png",
                        "imageBase64": base64.b64encode(image_bytes).decode("ascii"),
                        "width": getattr(response, "width", None),
                        "height": getattr(response, "height", None),
                        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "note": "实时视角已同步，可用于任务讲解与执行观察。",
                    }
                )
                frame_sent = True
                break

            if not frame_sent:
                now = time.time()
                if now - last_wait_emit > 2.5:
                    emit(
                        {
                            "strategy": args.strategy,
                            "state": "waiting",
                            "cameraId": candidate_cameras[0],
                            "mimeType": "image/png",
                            "imageBase64": None,
                            "width": None,
                            "height": None,
                            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            "note": "AirSim 当前未返回有效画面，系统会继续等待。",
                        }
                    )
                    last_wait_emit = now
        except Exception:
            now = time.time()
            if now - last_wait_emit > 2.5:
                emit(
                    {
                        "strategy": args.strategy,
                        "state": "waiting",
                        "cameraId": candidate_cameras[0],
                        "mimeType": "image/png",
                        "imageBase64": None,
                        "width": None,
                        "height": None,
                        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "note": "实时相机暂时中断，系统正在重新等待视角接入。",
                    }
                )
                last_wait_emit = now
        time.sleep(max(args.interval, 0.25))


if __name__ == "__main__":
    raise SystemExit(main())
