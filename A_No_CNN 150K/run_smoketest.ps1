param(
    [string]$ModelFile = "artifacts/models/stage4_380k.zip"
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$envExe = Join-Path $projectRoot "CityEnviron\WindowsNoEditor\CityEnviron.exe"

if (-not (Get-Process -Name CityEnviron -ErrorAction SilentlyContinue)) {
    if (-not (Test-Path $envExe)) {
        throw "CityEnviron executable not found: $envExe"
    }
    Start-Process -FilePath $envExe -ArgumentList "-windowed -ResX=960 -ResY=540 -WinX=40 -WinY=40" | Out-Null
    Start-Sleep -Seconds 20
}

$env:PYTHONPATH = Join-Path $projectRoot "scripts"
$env:KMP_DUPLICATE_LIB_OK = "TRUE"

$code = @'
import gym, gym_env
import os
from configparser import ConfigParser
from stable_baselines3 import SAC
from utils.runtime_overrides import apply_training_runtime_overrides

cfg = ConfigParser()
cfg.read("train_config.ini")

env = gym.make("airsim-env-v0")
env.set_config(cfg)
apply_training_runtime_overrides(cfg, env)
model = SAC.load(os.environ["SMOKETEST_MODEL_FILE"], env=env, device="cpu")

obs = env.reset()
for _ in range(200):
    action, _ = model.predict(obs, deterministic=True)
    obs, reward, done, info = env.step(action)
    if done:
        obs = env.reset()

print("smoketest_done")
'@

$tmp = Join-Path $projectRoot ".smoketest_tmp.py"
Set-Content -Path $tmp -Value $code -Encoding UTF8
try {
    $env:SMOKETEST_MODEL_FILE = (Resolve-Path $ModelFile).Path
    conda run -n airsim_project python $tmp
}
finally {
    Remove-Item Env:SMOKETEST_MODEL_FILE -ErrorAction SilentlyContinue
    if (Test-Path $tmp) {
        Remove-Item $tmp -Force
    }
}
