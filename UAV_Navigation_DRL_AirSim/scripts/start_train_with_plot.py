import sys
import os
import argparse


def _ensure_qt_paths():
    """
    Ensure Qt platform plugin dependencies are discoverable on Windows.
    This avoids 'Could not load the Qt platform plugin "windows"' errors
    when launched outside an activated conda shell.
    """
    qt_root = os.path.join(sys.prefix, "Lib", "site-packages", "PyQt5", "Qt5")
    qt_bin = os.path.join(qt_root, "bin")
    qt_plugins = os.path.join(qt_root, "plugins")
    qt_platforms = os.path.join(qt_plugins, "platforms")
    conda_bin = os.path.join(sys.prefix, "Library", "bin")
    conda_usr_bin = os.path.join(sys.prefix, "Library", "usr", "bin")
    conda_mingw_bin = os.path.join(sys.prefix, "Library", "mingw-w64", "bin")

    # Tell Qt where to find its platform plugins.
    os.environ.setdefault("QT_QPA_PLATFORM", "windows")
    if os.path.isdir(qt_platforms):
        os.environ.setdefault("QT_QPA_PLATFORM_PLUGIN_PATH", qt_platforms)
    if os.path.isdir(qt_plugins):
        os.environ.setdefault("QT_PLUGIN_PATH", qt_plugins)

    # Add DLL search paths (Python 3.8+).
    dll_dirs = [qt_bin, conda_bin, conda_usr_bin, conda_mingw_bin]
    for path in dll_dirs:
        if path and os.path.isdir(path):
            try:
                os.add_dll_directory(path)
            except (AttributeError, OSError):
                # Fallback: prepend to PATH if add_dll_directory is unavailable.
                os.environ["PATH"] = path + os.pathsep + os.environ.get("PATH", "")

_ensure_qt_paths()

from PyQt5 import QtWidgets

# from evaluate_td3 import evaluate
from utils.thread_train import TrainingThread
# from utils.thread_train_fixedwing import TrainingThread
from utils.ui_train import TrainingUi
from configparser import ConfigParser


def get_parser():
    parser = argparse.ArgumentParser(
        description="Training navigation model using TD3")
    parser.add_argument(
        '-config',
        default='config_Maze_SimpleMultirotor_2D_tune_health',
        help='config basename in configs/ (with or without .ini) or a full ini path')
    parser.add_argument('-objective', default='train_with_plot', help='training objective')

    return parser


def resolve_config_path(config_arg: str) -> str:
    path = config_arg
    if path.endswith('.ini') and (path.startswith('configs\\') or path.startswith('configs/')):
        return path
    if path.endswith('.ini') and path.find('\\') >= 0:
        return path
    if path.endswith('.ini') and path.find('/') >= 0:
        return path
    if not path.endswith('.ini'):
        path = path + '.ini'
    if not (path.startswith('configs\\') or path.startswith('configs/')):
        path = 'configs/' + path
    return path


def main():
    args = get_parser().parse_args()
    config_file = resolve_config_path(args.config)

    # 1. Create the qt thread
    app = QtWidgets.QApplication(sys.argv)
    gui = TrainingUi(config_file)
    gui.show()

    # 2. Start training thread
    training_thread = TrainingThread(config_file)

    training_thread.env.action_signal.connect(gui.action_cb)
    training_thread.env.state_signal.connect(gui.state_cb)
    training_thread.env.attitude_signal.connect(gui.attitude_plot_cb)
    training_thread.env.reward_signal.connect(gui.reward_plot_cb)
    training_thread.env.pose_signal.connect(gui.traj_plot_cb)

    cfg = ConfigParser()
    cfg.read(config_file)

    training_thread.start()

    sys.exit(app.exec_())


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print('system exit')
