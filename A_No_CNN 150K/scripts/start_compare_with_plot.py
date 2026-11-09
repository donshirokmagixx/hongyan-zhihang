import argparse
import sys
from configparser import ConfigParser
from pathlib import Path

from PyQt5 import QtCore, QtWidgets

from utils.thread_evaluation import EvaluateThread
from utils.ui_train import TrainingUi


def _resolve_config(eval_path: Path) -> Path:
    config_path = (eval_path / "config" / "config.ini").resolve()
    if not config_path.exists():
        raise FileNotFoundError(f"config file not found: {config_path}")
    return config_path


def _resolve_model(eval_path: Path, model_file: str) -> Path:
    path = Path(model_file).resolve() if model_file else (eval_path / "models" / "model_sb3.zip").resolve()
    if not path.exists():
        raise FileNotFoundError(f"model file not found: {path}")
    return path


class CompareController(QtCore.QObject):
    def __init__(self, gui, jobs, eval_episodes: int, auto_exit: bool, parent=None):
        super().__init__(parent)
        self.gui = gui
        self.jobs = jobs
        self.eval_episodes = eval_episodes
        self.auto_exit = auto_exit
        self.current_index = 0
        self.current_thread = None

    def start(self):
        self._start_next()

    def _start_next(self):
        if self.current_index >= len(self.jobs):
            print("all compare jobs finished")
            if self.auto_exit:
                QtWidgets.QApplication.instance().quit()
            return

        job = self.jobs[self.current_index]
        print(
            f"start job {self.current_index + 1}/{len(self.jobs)}: "
            f"name={job['name']} model={job['model_file']}"
        )

        thread = EvaluateThread(
            job["eval_path"],
            job["config_file"],
            job["model_file"],
            self.eval_episodes,
        )
        thread.env.action_signal.connect(self.gui.action_cb)
        thread.env.state_signal.connect(self.gui.state_cb)
        thread.env.attitude_signal.connect(self.gui.attitude_plot_cb)
        thread.env.reward_signal.connect(self.gui.reward_plot_cb)
        thread.env.pose_signal.connect(self.gui.traj_plot_cb)

        cfg = ConfigParser()
        cfg.read(job["config_file"])
        if cfg.has_option("options", "perception") and cfg.get("options", "perception") == "lgmd":
            thread.env.lgmd_signal.connect(self.gui.lgmd_plot_cb)

        thread.finished.connect(self._on_job_finished)
        self.current_thread = thread
        thread.start()

    def _on_job_finished(self):
        job = self.jobs[self.current_index]
        print(f"finished job {self.current_index + 1}/{len(self.jobs)}: name={job['name']}")
        self.current_index += 1
        # Give UI a short breath between two jobs.
        QtCore.QTimer.singleShot(300, self._start_next)


def get_parser():
    parser = argparse.ArgumentParser(description="Run stage3/stage4 comparison with one persistent dashboard.")
    parser.add_argument("--eval-episodes", type=int, default=5, help="Episodes for each model.")
    parser.add_argument(
        "--stage3-eval-path",
        default="logs/SimpleAvoid/2026_03_04_19_08_Multirotor_No_CNN_SAC",
        help="Run dir for stage-3 model.",
    )
    parser.add_argument(
        "--stage3-model-file",
        default="logs/SimpleAvoid/2026_03_04_19_08_Multirotor_No_CNN_SAC/models/model_checkpoint_260000_steps.zip",
        help="Model path for stage-3.",
    )
    parser.add_argument(
        "--stage4-eval-path",
        default="logs/SimpleAvoid/2026_03_05_18_24_Multirotor_No_CNN_SAC",
        help="Run dir for stage-4 model.",
    )
    parser.add_argument(
        "--stage4-model-file",
        default="logs/SimpleAvoid/2026_03_05_18_24_Multirotor_No_CNN_SAC/models/model_checkpoint_380000_steps.zip",
        help="Model path for stage-4.",
    )
    parser.add_argument(
        "--auto-exit",
        action="store_true",
        help="Quit app after both jobs finish.",
    )
    return parser


def main():
    args = get_parser().parse_args()

    stage3_eval_path = Path(args.stage3_eval_path).resolve()
    stage4_eval_path = Path(args.stage4_eval_path).resolve()
    stage3_cfg = _resolve_config(stage3_eval_path)
    stage4_cfg = _resolve_config(stage4_eval_path)
    stage3_model = _resolve_model(stage3_eval_path, args.stage3_model_file)
    stage4_model = _resolve_model(stage4_eval_path, args.stage4_model_file)

    app = QtWidgets.QApplication(sys.argv)
    gui = TrainingUi(config=str(stage3_cfg))
    gui.show()

    jobs = [
        {
            "name": "Stage3",
            "eval_path": str(stage3_eval_path),
            "config_file": str(stage3_cfg),
            "model_file": str(stage3_model),
        },
        {
            "name": "Stage4",
            "eval_path": str(stage4_eval_path),
            "config_file": str(stage4_cfg),
            "model_file": str(stage4_model),
        },
    ]

    controller = CompareController(gui, jobs, eval_episodes=args.eval_episodes, auto_exit=args.auto_exit)
    controller.start()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
