from .custom_policy_sb3 import CNN_FC, CNN_GAP, CNN_GAP_BN, No_CNN, CNN_MobileNet, CNN_GAP_new
import datetime
import gym
import gym_env
import numpy as np
from stable_baselines3 import TD3, PPO, SAC
from stable_baselines3.common.callbacks import CallbackList, CheckpointCallback
from stable_baselines3.common.noise import NormalActionNoise
try:
    import tensorboard  # noqa: F401
    TENSORBOARD_AVAILABLE = True
except ImportError:
    TENSORBOARD_AVAILABLE = False
try:
    from wandb.integration.sb3 import WandbCallback
    import wandb
    WANDB_AVAILABLE = True
except ImportError:
    WandbCallback = None
    wandb = None
    WANDB_AVAILABLE = False
from PyQt5 import QtCore
import argparse
import ast
from configparser import ConfigParser
import torch as th
import os
import re
import sys
from .runtime_overrides import apply_training_runtime_overrides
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
        self.use_wandb = self.cfg.getboolean('options', 'use_wandb')

        env_name = self.cfg.get('options', 'env_name')
        self.project_name = env_name

        # make gym environment
        self.env = gym.make('airsim-env-v0')
        self.env.set_config(self.cfg)
        apply_training_runtime_overrides(self.cfg, self.env)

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
        if self.use_wandb and not WANDB_AVAILABLE:
            raise ImportError("use_wandb=True but wandb is not installed in current environment.")

        if self.use_wandb:
            wandb.init(
                project=self.project_name,
                notes=self.cfg.get('wandb', 'notes'),
                name=self.cfg.get('wandb', 'name'),
                sync_tensorboard=True,  # auto-upload sb3's tensorboard metrics
                save_code=True,  # optional
            )

    def terminate(self):
        print('TrainingThread terminated')

    def _resolve_resume_checkpoint(self):
        if not self.cfg.has_section('resume'):
            return False, None, 0

        enable_resume = self.cfg.getboolean('resume', 'enable_resume', fallback=False)
        if not enable_resume:
            return False, None, 0

        checkpoint_path_cfg = self.cfg.get('resume', 'checkpoint_path', fallback='').strip()
        if checkpoint_path_cfg == '':
            raise ValueError("resume.enable_resume=True but resume.checkpoint_path is empty.")

        checkpoint_path = checkpoint_path_cfg
        if not os.path.isabs(checkpoint_path):
            checkpoint_path = os.path.abspath(checkpoint_path)
        if not os.path.exists(checkpoint_path):
            raise FileNotFoundError(f"resume checkpoint not found: {checkpoint_path}")

        completed_timesteps = self.cfg.getint('resume', 'completed_timesteps', fallback=-1)
        if completed_timesteps < 0:
            m = re.search(r'_(\d+)_steps\.zip$', os.path.basename(checkpoint_path))
            if m:
                completed_timesteps = int(m.group(1))
            else:
                completed_timesteps = 0

        return True, checkpoint_path, completed_timesteps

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
        with open(os.path.join(config_path, 'config.ini'), 'w') as configfile:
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
        tensorboard_log_path = log_path if TENSORBOARD_AVAILABLE else None
        if not TENSORBOARD_AVAILABLE:
            print('tensorboard not installed, tensorboard logging disabled.')
        resume_enabled, resume_checkpoint_path, resume_completed_steps = self._resolve_resume_checkpoint()
        if resume_enabled:
            print(
                f"resume enabled: checkpoint={resume_checkpoint_path}, "
                f"completed_timesteps={resume_completed_steps}"
            )

        if resume_enabled:
            if algo == 'PPO':
                model = PPO.load(resume_checkpoint_path, env=self.env, device='auto')
            elif algo == 'SAC':
                model = SAC.load(resume_checkpoint_path, env=self.env, device='auto')
            elif algo == 'TD3':
                model = TD3.load(resume_checkpoint_path, env=self.env, device='auto')
            else:
                raise Exception('Invalid algo name : ', algo)
            model.tensorboard_log = tensorboard_log_path
        else:
            if algo == 'PPO':
                model = PPO(
                    policy_base,
                    self.env,
                    # n_steps = 200,
                    learning_rate=self.cfg.getfloat('DRL', 'learning_rate'),
                    policy_kwargs=policy_kwargs,
                    tensorboard_log=tensorboard_log_path,
                    seed=0,
                    verbose=2)
            elif algo == 'SAC':
                n_actions = self.env.action_space.shape[-1]
                noise_sigma = self.cfg.getfloat(
                    'DRL', 'action_noise_sigma') * np.ones(n_actions)
                action_noise = NormalActionNoise(mean=np.zeros(n_actions),
                                                 sigma=noise_sigma)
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
                    tensorboard_log=tensorboard_log_path,
                    seed=0,
                    verbose=2)
            elif algo == 'TD3':
                # The noise objects for TD3
                n_actions = self.env.action_space.shape[-1]
                noise_sigma = self.cfg.getfloat(
                    'DRL', 'action_noise_sigma') * np.ones(n_actions)
                action_noise = NormalActionNoise(mean=np.zeros(n_actions),
                                                 sigma=noise_sigma)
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
                    tensorboard_log=tensorboard_log_path,
                    seed=0,
                    verbose=2)
            else:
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
        remaining_timesteps = total_timesteps
        if resume_enabled:
            remaining_timesteps = max(0, total_timesteps - resume_completed_steps)
            print(
                f"resume plan: target_total={total_timesteps}, "
                f"already_done={resume_completed_steps}, remaining={remaining_timesteps}"
            )
        checkpoint_freq_steps = max(
            1, self.cfg.getint('DRL', 'checkpoint_freq_steps', fallback=10000)
        )
        self.env.model = model
        self.env.data_path = data_path
        checkpoint_callback = CheckpointCallback(
            save_freq=checkpoint_freq_steps,
            save_path=model_path,
            name_prefix='model_checkpoint',
        )
        print(
            f'checkpoint enabled: every {checkpoint_freq_steps} steps, '
            f'path={model_path}'
        )

        if self.use_wandb:
            # if algo == 'TD3' or algo == 'SAC':
            #     wandb.watch(model.actor, log_freq=100, log="all")  # log gradients
            # elif algo == 'PPO':
            #     wandb.watch(model.policy, log_freq=100, log="all")
            callbacks = CallbackList([
                checkpoint_callback,
                WandbCallback(
                    model_save_freq=0,
                    gradient_save_freq=5000,
                    model_save_path=model_path,
                    verbose=2,
                )
            ])
            model.learn(
                remaining_timesteps,
                log_interval=1,
                callback=callbacks,
                reset_num_timesteps=not resume_enabled
            )
        else:
            model.learn(
                remaining_timesteps,
                callback=checkpoint_callback,
                reset_num_timesteps=not resume_enabled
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
