"""Cooperative OS lock shared by the executor and supported legacy entry points (3.8+)."""
from pathlib import Path
import os


class ControlBusy(RuntimeError):
    pass


class ControlLock:
    def __init__(self, path, unresolved_marker=None, allow_unresolved=False, additional_unresolved_markers=()):
        self.path = Path(path)
        self.file = None
        self.unresolved_marker=Path(unresolved_marker) if unresolved_marker else None
        self.allow_unresolved=allow_unresolved
        self.additional_unresolved_markers=tuple(Path(p) for p in additional_unresolved_markers)

    def acquire(self):
        if self.file is not None:
            return self
        self.path.parent.mkdir(parents=True, exist_ok=True)
        file = self.path.open('a+b')
        if file.tell() == 0:
            file.write(b'\0')
            file.flush()
        file.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            file.close()
            raise ControlBusy('AirSim 控制入口已被其他执行进程占用；未发送控制命令。') from None
        self.file = file
        markers=self.additional_unresolved_markers+((self.unresolved_marker,) if self.unresolved_marker else ())
        if any(p.exists() for p in markers) and not self.allow_unresolved:
            self.close()
            raise ControlBusy('存在尚未核对结束的研究控制记录；请通过执行器核对实际状态，不能直接启动旧飞行。')
        return self

    def close(self):
        if self.file is not None:
            self.file.close()  # OS releases ownership on close or process death.
            self.file = None

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *args):
        self.close()


def workspace_lock(workspace, allow_unresolved=False):
    folder=Path(workspace)/'research/mainline_20261020'
    return ControlLock(folder/'control.lock',folder/'runtime_data/execution_unresolved.json',allow_unresolved,
        additional_unresolved_markers=(folder/'runtime_data/camera_unresolved.json',folder/'runtime_data/collision_probe_unresolved.json',folder/'runtime_data/vertical_trial_unresolved.json',folder/'runtime_data/motion_capture_unresolved.json',folder/'runtime_data/observation_task_dispatch_unresolved.json'))
