import sys
import os
import argparse


def _ensure_qt_paths():
    """
    Ensure Qt platform plugin dependencies are discoverable on Windows.
    """
    qt_root = os.path.join(sys.prefix, "Lib", "site-packages", "PyQt5", "Qt5")
    qt_bin = os.path.join(qt_root, "bin")
    qt_plugins = os.path.join(qt_root, "plugins")
    qt_platforms = os.path.join(qt_plugins, "platforms")
    conda_bin = os.path.join(sys.prefix, "Library", "bin")
    conda_usr_bin = os.path.join(sys.prefix, "Library", "usr", "bin")
    conda_mingw_bin = os.path.join(sys.prefix, "Library", "mingw-w64", "bin")

    os.environ.setdefault("QT_QPA_PLATFORM", "windows")
    if os.path.isdir(qt_platforms):
        os.environ.setdefault("QT_QPA_PLATFORM_PLUGIN_PATH", qt_platforms)
    if os.path.isdir(qt_plugins):
        os.environ.setdefault("QT_PLUGIN_PATH", qt_plugins)

    for path in (qt_bin, conda_bin, conda_usr_bin, conda_mingw_bin):
        if path and os.path.isdir(path):
            try:
                os.add_dll_directory(path)
            except (AttributeError, OSError):
                os.environ["PATH"] = path + os.pathsep + os.environ.get("PATH", "")
_ensure_qt_paths()

from PyQt5 import QtWidgets

from utils.thread_evaluation import EvaluateThread
from utils.ui_train import TrainingUi
from configparser import ConfigParser


def get_parser():
    parser = argparse.ArgumentParser(
        description="trained model evaluation with plot")
    parser.add_argument('-model_path', required=True, help='model path to be evaluated, \
                                            just copy the relative path of the log')
    parser.add_argument('-eval_eps', required=True, type=int,
                        help='evaluation episode number')

    return parser


def main():
    args = get_parser().parse_args()

    # set evaluation model path
    eval_path = args.model_path

    # select config file and model name
    config_file = eval_path + '/config/config.ini'
    # config_file = r"D:\OneDrive - mail.nwpu.edu.cn\Github\PhD-thesis-plot\CH3\3_1_simple_training_and_anaylysis\3_1_4_training_analysis_multi\data\2022_08_30_10_43_SimpleMultirotor_No_CNN_SAC\config\config.ini"
    if not os.path.isfile(config_file):
        raise FileNotFoundError('config.ini not found: ' + config_file)

    # Select model file
    model_file = eval_path + '/models/model_sb3.zip'
    if not os.path.isfile(model_file):
        # fallback to latest checkpoint
        models_dir = os.path.join(eval_path, 'models')
        if os.path.isdir(models_dir):
            ckpts = [f for f in os.listdir(models_dir) if f.startswith('model_ckpt_') and f.endswith('.zip')]
            if ckpts:
                ckpts.sort()
                model_file = os.path.join(models_dir, ckpts[-1])
            else:
                raise FileNotFoundError('No model_sb3.zip or model_ckpt_*.zip found in ' + models_dir)
        else:
            raise FileNotFoundError('models directory not found: ' + models_dir)
    # config_file = r"C:\Users\helei\Documents\GitHub\UAV_Navigation_DRL_AirSim\configs\config_new.ini"
    # model_file = eval_path + '/models/model_200000.zip'
    total_eval_episodes = args.eval_eps

    print('eval_path:', eval_path)
    print('config_file:', config_file)
    print('model_file:', model_file)
    print('eval_eps:', total_eval_episodes)

    # 1. Create the qt thread (is MainThread in fact)
    app = QtWidgets.QApplication(sys.argv)
    gui = TrainingUi(config=config_file)
    gui.show()

    # 2. Start training thread
    evaluate_thread = EvaluateThread(
        eval_path, config_file, model_file, total_eval_episodes)
    evaluate_thread.env.action_signal.connect(gui.action_cb)
    evaluate_thread.env.state_signal.connect(gui.state_cb)
    evaluate_thread.env.attitude_signal.connect(gui.attitude_plot_cb)
    evaluate_thread.env.reward_signal.connect(gui.reward_plot_cb)
    evaluate_thread.env.pose_signal.connect(gui.traj_plot_cb)

    cfg = ConfigParser()
    cfg.read(config_file)
    if cfg.has_option('options', 'perception'):
        if cfg.get('options', 'perception') == 'lgmd':
            evaluate_thread.env.lgmd_signal.connect(gui.lgmd_plot_cb)

    evaluate_thread.start()

    # program will not terminate until you closed the GUI
    sys.exit(app.exec_())
    print('Exiting program')


if __name__ == "__main__":
    main()
