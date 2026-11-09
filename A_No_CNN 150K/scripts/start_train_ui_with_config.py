import argparse
import os
import sys

from PyQt5 import QtWidgets

from utils.thread_train import TrainingThread
from utils.ui_train import TrainingUi


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Launch PyQt training UI with a config file.")
    parser.add_argument(
        "--config",
        default="train_config.ini",
        help="Path to ini config file (default: train_config.ini).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config_path = os.path.abspath(args.config)
    if not os.path.exists(config_path):
        raise FileNotFoundError(f"Config file not found: {config_path}")

    os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

    app = QtWidgets.QApplication(sys.argv)
    gui = TrainingUi(config_path)
    gui.show()

    training_thread = TrainingThread(config_path)
    training_thread.env.action_signal.connect(gui.action_cb)
    training_thread.env.state_signal.connect(gui.state_cb)
    training_thread.env.attitude_signal.connect(gui.attitude_plot_cb)
    training_thread.env.reward_signal.connect(gui.reward_plot_cb)
    training_thread.env.pose_signal.connect(gui.traj_plot_cb)

    # Exit UI when training thread ends.
    training_thread.finished.connect(app.quit)
    training_thread.start()

    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(main())
