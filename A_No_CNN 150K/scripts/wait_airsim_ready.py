import argparse
import time

import airsim


def main() -> int:
    parser = argparse.ArgumentParser(description="Wait until AirSim RPC is ready.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=41451)
    parser.add_argument("--timeout-sec", type=float, default=90.0)
    parser.add_argument("--interval-sec", type=float, default=1.0)
    args = parser.parse_args()

    deadline = time.time() + max(1.0, args.timeout_sec)
    last_error = None

    while time.time() < deadline:
        try:
            client = airsim.MultirotorClient(ip=args.host, port=args.port, timeout_value=2)
            if client.ping():
                print("AirSim RPC is ready.")
                return 0
        except Exception as exc:  # noqa: BLE001
            last_error = exc
        time.sleep(max(0.1, args.interval_sec))

    if last_error is None:
        print("AirSim RPC wait timed out.")
    else:
        print(f"AirSim RPC wait timed out. last_error={last_error}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
