"""Data ownership locks, independent of the flight-control lock. Python 3.8+."""
from pathlib import Path
import os


class DataBusy(RuntimeError):
    pass


class DataLock:
    def __init__(self,path):
        self.path = Path(path)
        self.file = None

    def acquire(self):
        if self.file is not None:
            return self
        self.path.parent.mkdir(parents=True,exist_ok=True)
        stream = self.path.open('a+b')
        if stream.tell()==0:
            stream.write(b'\0')
            stream.flush()
        stream.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            stream.close()
            raise DataBusy('Data directory or capture worker is still owned: '+str(self.path)) from None
        self.file = stream
        return self

    def close(self):
        if self.file is not None:
            self.file.close()
            self.file = None

    def __enter__(self):
        return self.acquire()

    def __exit__(self,*args):
        self.close()


def lock_available(path):
    try:
        with DataLock(path):
            return True
    except DataBusy:
        return False
