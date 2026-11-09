from .custom_policy_sb3 import CNN_FC, CNN_GAP, CNN_GAP_BN, No_CNN, CNN_MobileNet, CNN_GAP_new
import datetime
import gym
import gym_env
import numpy as np
from stable_baselines3 import TD3, PPO, SAC
from stable_baselines3.common.callbacks import CallbackList, CheckpointCallback
from stable_baselines3.common.noise import NormalActionNoise
from wandb.integration.sb3 import WandbCallback
import wandb
from PyQt5 import QtCore
import argparse
import ast
from configparser import ConfigParser
import torch as th
import os
import sys
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.append(os.path.dirname(CURRENT_DIR))


def get_parser():
    parser = argparse.ArgumentParser(
        description="Training thread without plot")
    parser.add_argument(
        '-c',
        '--config',
        help='config file name in configs folder, such as config_default',
        default='config_Trees_SimpleMultirotor_2D')
    parser.add_argument('-n',
                        '--note',
                        help='training objective',
                        default='depth_upper_split_5')

    return parser


class TrainingThread(QtCore.QThread):
    """
    QT thread for policy training
    """

    def __init__(self, config):
        super(TrainingThread, self).__init__()
        print("init training thread")

        # config
        self.cfg = ConfigParser()
        self.cfg.read(config)

        env_name = self.cfg.get('options', 'env_name')
        self.project_name = env_name

        # make gym environment
        self.env = gym.make('airsim-env-v0')
        self.env.set_config(self.cfg)

        wandb_name = self.cfg.get(
            'options', 'policy_name') + '-' + self.cfg.get('options', 'algo')
        if self.cfg.get('options', 'dynamic_name') == 'SimpleFixedwing':
            if self.cfg.get('options', 'perception') == "lgmd":
                wandb_name += '-LGMD'
            else:
                wandb_name += '-depth'
            if self.cfg.getfloat('fixedwing', 'pitch_flap_hz') != 0:
                wandb_name += '-Flapping'

        # wandb
        if self.cfg.getboolean('options', 'use_wandb'):
            wandb.init(
                project=self.project_name,
                notes=self.cfg.get('wandb', 'notes'),
                name=self.cfg.get('wandb', 'name'),
                sync_tensorboard=True,  # auto-upload sb3's tensorboard metrics
                save_code=True,  # optional
            )

    def terminate(self):
        print('TrainingThread terminated')

    def _is_cuda_related_error(self, error):
        msg = str(error).lower()
        keywords = [
            'sm_',
            'not compatible with the current pytorch installation',
            'no kernel image is available',
            'cuda error',
            'cuda driver',
        ]
        return any(k in msg for k in keywords)

    def _is_cuda_arch_supported(self):
        """
        Check whether current GPU arch (e.g. sm_120) is included in this
        PyTorch build arch list (e.g. sm_37..sm_86).
        """
        major, minor = th.cuda.get_device_capability()
        current_sm = int(f"{major}{minor}")
        arch_list = th.cuda.get_arch_list()
        supported_sms = set()
        for arch in arch_list:
            if arch.startswith('sm_'):
                sm = arch.split('_', 1)[1]
                if sm.isdigit():
                    supported_sms.add(int(sm))
        if not supported_sms:
            return True, current_sm, []
        return current_sm in supported_sms, current_sm, sorted(supported_sms)

    def _select_device(self):
        """
        Device policy:
        - default cpu
        - use cuda only when user requests and it is truly supported
        - fallback to cpu on arch mismatch/runtime probe failure
        """
        requested = self.cfg.get('options', 'device', fallback='cpu').strip().lower()
        allow_unsupported_arch = self.cfg.getboolean(
            'options', 'allow_unsupported_cuda_arch', fallback=False
        )

        # env var override for quick CLI force-cpu
        visible = os.environ.get('CUDA_VISIBLE_DEVICES')
        if visible is not None and visible.strip() in ('', '-1'):
            print('CUDA_VISIBLE_DEVICES disables GPU, using cpu')
            return 'cpu'

        if requested not in ('cpu', 'cuda', 'auto'):
            print(f"Unknown device '{requested}', fallback to cpu")
            print('fallback to cpu')
            return 'cpu'

        if requested == 'cpu':
            return 'cpu'

        if not th.cuda.is_available():
            print('CUDA not available, fallback to cpu')
            print('fallback to cpu')
            return 'cpu'

        try:
            supported, current_sm, supported_sms = self._is_cuda_arch_supported()
            if not supported:
                if allow_unsupported_arch:
                    print(
                        f"CUDA arch sm_{current_sm} is not in torch build arch list "
                        f"(supported: {supported_sms}), continue because "
                        "allow_unsupported_cuda_arch=True"
                    )
                else:
                    print(
                        f"CUDA arch sm_{current_sm} is not supported by current torch build "
                        f"(supported: {supported_sms})"
                    )
                    print('fallback to cpu')
                    return 'cpu'

            # Probe a tiny CUDA op to catch runtime issues early.
            x = th.randn((8, 8), device='cuda')
            _ = (x @ x).sum().item()
            return 'cuda'
        except Exception as err:
            print(f'CUDA probe failed: {err}')
            print('fallback to cpu')
            return 'cpu'

    def _resolve_path(self, path_value):
        if os.path.isabs(path_value):
            return path_value
        return os.path.abspath(path_value)

    def _set_optimizer_lr(self, optimizer, learning_rate):
        if optimizer is None:
            return
        for param_group in optimizer.param_groups:
            param_group['lr'] = learning_rate

    def _override_pretrained_learning_rate(self, model):
        """
        Optional: override loaded model learning rate with current config.
        This is useful for staged finetuning where checkpoint lr is too high.
        """
        if not self.cfg.getboolean(
                'options', 'override_pretrained_learning_rate', fallback=False):
            return

        learning_rate = self.cfg.getfloat('DRL', 'learning_rate')
        model.learning_rate = learning_rate
        try:
            from stable_baselines3.common.utils import get_schedule_fn
            model.lr_schedule = get_schedule_fn(learning_rate)
        except Exception:
            model.lr_schedule = lambda _: learning_rate

        optimizers = []
        for attr_name in ('policy', 'actor', 'critic'):
            module = getattr(model, attr_name, None)
            optimizer = getattr(module, 'optimizer', None)
            if optimizer is not None:
                optimizers.append(optimizer)

        ent_coef_optimizer = getattr(model, 'ent_coef_optimizer', None)
        if ent_coef_optimizer is not None:
            optimizers.append(ent_coef_optimizer)

        for optimizer in optimizers:
            self._set_optimizer_lr(optimizer, learning_rate)

        print(f'override pretrained learning rate: {learning_rate}')

    def _load_pretrained_model(self, algo, pretrained_path, device, log_path):
        loader_map = {'PPO': PPO, 'SAC': SAC, 'TD3': TD3}
        loader = loader_map[algo]
        try:
            model = loader.load(pretrained_path, env=self.env, device=device)
            model.tensorboard_log = log_path
            self._override_pretrained_learning_rate(model)
            print(f'pretrained model loaded: {pretrained_path}')
            return model, device
        except Exception as err:
            if device != 'cpu' and self._is_cuda_related_error(err):
                print(f'pretrained load failed on {device}: {err}')
                print('fallback to cpu')
                model = loader.load(pretrained_path, env=self.env, device='cpu')
                model.tensorboard_log = log_path
                self._override_pretrained_learning_rate(model)
                return model, 'cpu'
            raise

    def _build_callbacks(self, model_path):
        callbacks = []

        checkpoint_freq = self.cfg.getint(
            'DRL', 'checkpoint_freq_steps', fallback=0)
        if checkpoint_freq > 0:
            try:
                checkpoint_cb = CheckpointCallback(
                    save_freq=checkpoint_freq,
                    save_path=model_path,
                    name_prefix='model_ckpt',
                    save_replay_buffer=True,
                    save_vecnormalize=False)
            except TypeError:
                # Backward compatible for older SB3 versions.
                checkpoint_cb = CheckpointCallback(
                    save_freq=checkpoint_freq,
                    save_path=model_path,
                    name_prefix='model_ckpt')
            callbacks.append(checkpoint_cb)
            print(f'checkpoint enabled: every {checkpoint_freq} steps')

        if self.cfg.getboolean('options', 'use_wandb'):
            callbacks.append(
                WandbCallback(
                    model_save_freq=10000,
                    gradient_save_freq=5000,
                    model_save_path=model_path,
                    verbose=2,
                )
            )

        if not callbacks:
            return None
        if len(callbacks) == 1:
            return callbacks[0]
        return CallbackList(callbacks)

    def run(self):
        print("run training thread")

        # ! -----------------------------------init folders-----------------------------------------
        now = datetime.datetime.now()
        now_string = now.strftime('%Y_%m_%d_%H_%M')
        file_path = 'logs/' + self.project_name + '/' + now_string + '_' + self.cfg.get(
            'options', 'dynamic_name') + '_' + self.cfg.get(
                'options', 'policy_name') + '_' + self.cfg.get(
                    'options', 'algo')
        log_path = file_path + '/tb_logs'
        model_path = file_path + '/models'
        config_path = file_path + '/config'
        data_path = file_path + '/data'
        os.makedirs(log_path, exist_ok=True)
        os.makedirs(model_path, exist_ok=True)
        os.makedirs(config_path, exist_ok=True)
        os.makedirs(data_path, exist_ok=True)  # create data path to save q_map

        # save config file
        with open(config_path + '\config.ini', 'w') as configfile:
            self.cfg.write(configfile)

        #! -----------------------------------policy selection-------------------------------------
        feature_num_state = self.env.dynamic_model.state_feature_length
        feature_num_cnn = self.cfg.getint('options', 'cnn_feature_num')
        policy_name = self.cfg.get('options', 'policy_name')

        # feature extraction network
        if self.cfg.get('options', 'activation_function') == 'tanh':
            activation_function = th.nn.Tanh
        else:
            activation_function = th.nn.ReLU
        
        if policy_name == 'mlp':
            policy_base = 'MlpPolicy'
            policy_kwargs = dict(activation_fn=activation_function)
        else:
            policy_base = 'CnnPolicy'
            if policy_name == 'CNN_FC':
                policy_used = CNN_FC
            elif policy_name == 'CNN_GAP':
                policy_used = CNN_GAP_new
            elif policy_name == 'CNN_GAP_BN':
                policy_used = CNN_GAP_BN
            elif policy_name == 'CNN_MobileNet':
                policy_used = CNN_MobileNet
            elif policy_name == 'No_CNN':
                policy_used = No_CNN
            else:
                raise Exception('policy select error: ', policy_name)

            policy_kwargs = dict(
                features_extractor_class=policy_used,
                features_extractor_kwargs=dict(
                    features_dim=feature_num_state + feature_num_cnn,
                    state_feature_dim=feature_num_state),
                activation_fn=activation_function)

        # fully-connected work after feature extraction
        net_arch_list = ast.literal_eval(self.cfg.get("options", "net_arch"))
        policy_kwargs['net_arch'] = net_arch_list

        #! ---------------------------------algorithm selection-------------------------------------
        algo = self.cfg.get('options', 'algo')
        print('algo: ', algo)
        device = self._select_device()
        print('training device:', device)
        model = None
        pretrained_model_path = self.cfg.get(
            'options', 'pretrained_model_path', fallback='').strip()
        if pretrained_model_path:
            pretrained_model_path = self._resolve_path(pretrained_model_path)
            if os.path.isfile(pretrained_model_path):
                print(f'try loading pretrained model: {pretrained_model_path}')
                model, device = self._load_pretrained_model(
                    algo, pretrained_model_path, device, log_path)
                print('training device:', device)
            else:
                print(
                    f"pretrained model file not found: {pretrained_model_path}, "
                    "train from scratch")

        if model is None and algo == 'PPO':
            try:
                model = PPO(
                    policy_base,
                    self.env,
                    # n_steps = 200,
                    learning_rate=self.cfg.getfloat('DRL', 'learning_rate'),
                    policy_kwargs=policy_kwargs,
                    tensorboard_log=log_path,
                    seed=0,
                    verbose=2,
                    device=device)
            except Exception as err:
                if device != 'cpu' and self._is_cuda_related_error(err):
                    print(f'PPO init failed on {device}: {err}')
                    print('fallback to cpu')
                    device = 'cpu'
                    model = PPO(
                        policy_base,
                        self.env,
                        learning_rate=self.cfg.getfloat('DRL', 'learning_rate'),
                        policy_kwargs=policy_kwargs,
                        tensorboard_log=log_path,
                        seed=0,
                        verbose=2,
                        device=device)
                else:
                    raise
        elif model is None and algo == 'SAC':
            n_actions = self.env.action_space.shape[-1]
            noise_sigma = self.cfg.getfloat(
                'DRL', 'action_noise_sigma') * np.ones(n_actions)
            action_noise = NormalActionNoise(mean=np.zeros(n_actions),
                                             sigma=noise_sigma)
            try:
                model = SAC(
                    policy_base,
                    self.env,
                    action_noise=action_noise,
                    policy_kwargs=policy_kwargs,
                    buffer_size=self.cfg.getint('DRL', 'buffer_size'),
                    gamma=self.cfg.getfloat('DRL', 'gamma'),
                    learning_starts=self.cfg.getint('DRL', 'learning_starts'),
                    learning_rate=self.cfg.getfloat('DRL', 'learning_rate'),
                    batch_size=self.cfg.getint('DRL', 'batch_size'),
                    train_freq=(self.cfg.getint('DRL', 'train_freq'), 'step'),
                    gradient_steps=self.cfg.getint('DRL', 'gradient_steps'),
                    tensorboard_log=log_path,
                    seed=0,
                    verbose=2,
                    device=device)
            except Exception as err:
                if device != 'cpu' and self._is_cuda_related_error(err):
                    print(f'SAC init failed on {device}: {err}')
                    print('fallback to cpu')
                    device = 'cpu'
                    model = SAC(
                        policy_base,
                        self.env,
                        action_noise=action_noise,
                        policy_kwargs=policy_kwargs,
                        buffer_size=self.cfg.getint('DRL', 'buffer_size'),
                        gamma=self.cfg.getfloat('DRL', 'gamma'),
                        learning_starts=self.cfg.getint('DRL', 'learning_starts'),
                        learning_rate=self.cfg.getfloat('DRL', 'learning_rate'),
                        batch_size=self.cfg.getint('DRL', 'batch_size'),
                        train_freq=(self.cfg.getint('DRL', 'train_freq'), 'step'),
                        gradient_steps=self.cfg.getint('DRL', 'gradient_steps'),
                        tensorboard_log=log_path,
                        seed=0,
                        verbose=2,
                        device=device)
                else:
                    raise
        elif model is None and algo == 'TD3':
            # The noise objects for TD3
            n_actions = self.env.action_space.shape[-1]
            noise_sigma = self.cfg.getfloat(
                'DRL', 'action_noise_sigma') * np.ones(n_actions)
            action_noise = NormalActionNoise(mean=np.zeros(n_actions),
                                             sigma=noise_sigma)
            try:
                model = TD3(
                    policy_base,
                    self.env,
                    action_noise=action_noise,
                    learning_rate=self.cfg.getfloat('DRL', 'learning_rate'),
                    gamma=self.cfg.getfloat('DRL', 'gamma'),
                    policy_kwargs=policy_kwargs,
                    learning_starts=self.cfg.getint('DRL', 'learning_starts'),
                    batch_size=self.cfg.getint('DRL', 'batch_size'),
                    train_freq=(self.cfg.getint('DRL', 'train_freq'), 'step'),
                    gradient_steps=self.cfg.getint('DRL', 'gradient_steps'),
                    buffer_size=self.cfg.getint('DRL', 'buffer_size'),
                    tensorboard_log=log_path,
                    seed=0,
                    verbose=2,
                    device=device)
            except Exception as err:
                if device != 'cpu' and self._is_cuda_related_error(err):
                    print(f'TD3 init failed on {device}: {err}')
                    print('fallback to cpu')
                    device = 'cpu'
                    model = TD3(
                        policy_base,
                        self.env,
                        action_noise=action_noise,
                        learning_rate=self.cfg.getfloat('DRL', 'learning_rate'),
                        gamma=self.cfg.getfloat('DRL', 'gamma'),
                        policy_kwargs=policy_kwargs,
                        learning_starts=self.cfg.getint('DRL', 'learning_starts'),
                        batch_size=self.cfg.getint('DRL', 'batch_size'),
                        train_freq=(self.cfg.getint('DRL', 'train_freq'), 'step'),
                        gradient_steps=self.cfg.getint('DRL', 'gradient_steps'),
                        buffer_size=self.cfg.getint('DRL', 'buffer_size'),
                        tensorboard_log=log_path,
                        seed=0,
                        verbose=2,
                        device=device)
                else:
                    raise
        elif model is None:
            raise Exception('Invalid algo name : ', algo)

        # TODO create eval_callback
        # eval_freq = self.cfg.getint('TD3', 'eval_freq')
        # n_eval_episodes = self.cfg.getint('TD3', 'n_eval_episodes')
        # eval_callback = EvalCallback(self.env, best_model_save_path= file_path + '/eval',
        #                      log_path= file_path + '/eval', eval_freq=eval_freq, n_eval_episodes=n_eval_episodes,
        #                      deterministic=True, render=False)

        #! -------------------------------------train-----------------------------------------
        print('start training model')
        total_timesteps = self.cfg.getint('options', 'total_timesteps')
        reset_num_timesteps = self.cfg.getboolean(
            'options', 'reset_num_timesteps', fallback=True)
        self.env.model = model
        self.env.data_path = data_path
        callbacks = self._build_callbacks(model_path)

        if self.cfg.getboolean('options', 'use_wandb'):
            # if algo == 'TD3' or algo == 'SAC':
            #     wandb.watch(model.actor, log_freq=100, log="all")  # log gradients
            # elif algo == 'PPO':
            #     wandb.watch(model.policy, log_freq=100, log="all")
            model.learn(
                total_timesteps,
                log_interval=1,
                callback=callbacks,
                reset_num_timesteps=reset_num_timesteps
            )
        else:
            model.learn(
                total_timesteps,
                callback=callbacks,
                reset_num_timesteps=reset_num_timesteps
            )

        #! ---------------------------model save----------------------------------------------------
        model_name = 'model_sb3'
        model.save(model_path + '/' + model_name)

        print('training finished')
        print('model saved to: {}'.format(model_path))


def main():
    parser = get_parser()
    args = parser.parse_args()

    config_file = 'configs/' + args.config + '.ini'

    print(config_file)

    training_thread = TrainingThread(config_file)
    training_thread.run()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print('system exit')
