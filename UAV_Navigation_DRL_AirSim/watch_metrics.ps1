$py = "E:\anaconda\envs\airsim_drl\python.exe"
$pycode = @'
import glob, os
from tensorboard.backend.event_processing.event_accumulator import EventAccumulator as E

root = r"E:\AUTMS\UAV_Navigation_DRL_AirSim\logs\SimpleAvoid"
runs = [d for d in glob.glob(root + r"\*") if os.path.isdir(d)]
if not runs:
    print("no runs")
    raise SystemExit(0)

run = max(runs, key=os.path.getmtime)
evs = glob.glob(run + r"\tb_logs\**\events.out.tfevents*", recursive=True)
if not evs:
    print("no event file yet for", os.path.basename(run))
    raise SystemExit(0)

ev = max(evs, key=os.path.getmtime)
ea = E(ev, size_guidance={"scalars": 0})
ea.Reload()

print("run", os.path.basename(run))
for t in ["rollout/success_rate", "rollout/crash_rate", "rollout/ep_rew_mean", "time/fps"]:
    if t in ea.Tags().get("scalars", []):
        v = ea.Scalars(t)[-1]
        print(t, "step=", int(v.step), "value=", float(v.value))
'@

while ($true) {
    Clear-Host
    & $py -c $pycode
    Start-Sleep -Seconds 30
}
