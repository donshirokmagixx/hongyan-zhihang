import argparse
import sys
from configparser import ConfigParser
from pathlib import Path

from PyQt5 import QtWidgets

from utils.thread_evaluation import EvaluateThread
from utils.ui_train import TrainingUi


def get_parser():
    parser = argparse.ArgumentParser(description="Run model evaluation with PyQt dashboard.")
    parser.add_argument("--eval-path", default=None, help="Run directory containing config/ and models/.")
    parser.add_argument("--config-file", default=None, help="Explicit config.ini path.")
    parser.add_argument("--model-file", default=None, help="Explicit model .zip path.")
    parser.add_argument("--eval-episodes", type=int, default=20, help="Number of evaluation episodes.")
    parser.add_argument("--eval-env", default=None, help="Optional override env_name.")
    parser.add_argument("--eval-dynamics", default=None, help="Optional override dynamic_name.")
    parser.add_argument(
        "--auto-exit",
        action="store_true",
        help="Exit application automatically when evaluation thread finishes.",
    )
    return parser


def _resolve_paths(args):
    eval_path = Path(args.eval_path).resolve() if args.eval_path else None
    config_file = Path(args.config_file).resolve() if args.config_file else None
    model_file = Path(args.model_file).resolve() if args.model_file else None

    if eval_path is None:
        if model_file is not None and model_file.parent.name == "models":
            eval_path = model_file.parent.parent.resolve()
        elif config_file is not None and config_file.parent.name == "config":
            eval_path = config_file.parent.parent.resolve()

    if eval_path is None:
        raise ValueError("Missing eval path. Use --eval-path or provide --config-file/--model-file.")

    if config_file is None:
        config_file = (eval_path / "config" / "config.ini").resolve()
    if model_file is None:
        model_file = (eval_path / "models" / "model_sb3.zip").resolve()

    if not config_file.exists():
        raise FileNotFoundError(f"config file not found: {config_file}")
    if not model_file.exists():
        raise FileNotFoundError(f"model file not found: {model_file}")

    return str(eval_path), str(config_file), str(model_file)


def main():
    args = get_parser().parse_args()
    eval_path, config_file, model_file = _resolve_paths(args)

    app = QtWidgets.QApplication(sys.argv)
    gui = TrainingUi(config=config_file)
    gui.show()

    evaluate_thread = EvaluateThread(
        eval_path,
        config_file,
        model_file,
        args.eval_episodes,
        eval_env=args.eval_env,
        eval_dynamics=args.eval_dynamics,
    )
    evaluate_thread.env.action_signal.connect(gui.action_cb)
    evaluate_thread.env.state_signal.connect(gui.state_cb)
    evaluate_thread.env.attitude_signal.connect(gui.attitude_plot_cb)
    evaluate_thread.env.reward_signal.connect(gui.reward_plot_cb)
    evaluate_thread.env.pose_signal.connect(gui.traj_plot_cb)

    cfg = ConfigParser()
    cfg.read(config_file)
    if cfg.has_option("options", "perception") and cfg.get("options", "perception") == "lgmd":
        evaluate_thread.env.lgmd_signal.connect(gui.lgmd_plot_cb)

    if args.auto_exit:
        evaluate_thread.finished.connect(app.quit)

    evaluate_thread.start()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
