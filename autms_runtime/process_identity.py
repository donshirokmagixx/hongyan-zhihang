"""Windows process identity and termination using the same generation-bound handle."""
import os
from pathlib import Path


class ProcessHandle:
    def __init__(self,pid,terminate=False):
        if os.name!='nt' or type(pid) is not int or pid<=0:
            raise ValueError('A Windows process ID is required')
        import ctypes
        from ctypes import wintypes
        self.ctypes,self.wintypes = ctypes,wintypes
        api = self.api = ctypes.WinDLL('kernel32',use_last_error=True)
        api.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
        api.OpenProcess.restype=wintypes.HANDLE
        api.CloseHandle.argtypes=[wintypes.HANDLE]
        api.GetProcessTimes.argtypes=[wintypes.HANDLE]+[ctypes.POINTER(wintypes.FILETIME)]*4
        api.GetProcessTimes.restype=wintypes.BOOL
        api.QueryFullProcessImageNameW.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD)]
        api.QueryFullProcessImageNameW.restype=wintypes.BOOL
        api.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD]
        api.WaitForSingleObject.restype=wintypes.DWORD
        api.TerminateProcess.argtypes=[wintypes.HANDLE,wintypes.UINT]
        api.TerminateProcess.restype=wintypes.BOOL
        self.handle = api.OpenProcess(0x1000|0x100000|(1 if terminate else 0),False,pid)
        if not self.handle:
            error=ctypes.get_last_error()
            if error==87:
                raise ProcessLookupError(pid)
            raise ctypes.WinError(error)
        self.pid=pid

    def identity(self):
        c,w=self.ctypes,self.wintypes
        creation,exit_time,kernel,user=(w.FILETIME() for _ in range(4))
        if not self.api.GetProcessTimes(self.handle,*[c.byref(x) for x in (creation,exit_time,kernel,user)]):
            raise c.WinError(c.get_last_error())
        size=w.DWORD(32768)
        path=c.create_unicode_buffer(size.value)
        if not self.api.QueryFullProcessImageNameW(self.handle,0,path,c.byref(size)):
            raise c.WinError(c.get_last_error())
        return dict(pid=self.pid,creationTicks=str((creation.dwHighDateTime<<32)|creation.dwLowDateTime),
                    executable=str(Path(path.value).resolve()))

    def exited(self):
        result=self.api.WaitForSingleObject(self.handle,0)
        if result==0xFFFFFFFF:
            raise self.ctypes.WinError(self.ctypes.get_last_error())
        return result==0

    def terminate(self,expected,timeout_ms=5000):
        if self.identity()!=expected:
            raise ValueError('Process identity changed; refusing termination')
        if not self.exited() and not self.api.TerminateProcess(self.handle,0):
            raise self.ctypes.WinError(self.ctypes.get_last_error())
        if self.api.WaitForSingleObject(self.handle,timeout_ms)!=0:
            raise TimeoutError('Process exit not confirmed')

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle=None

    def __enter__(self): return self
    def __exit__(self,*args): self.close()


def identity(pid):
    with ProcessHandle(pid) as process:
        return process.identity()


def generation_alive(expected):
    try:
        with ProcessHandle(expected['pid']) as process:
            if process.exited():
                return False
            return process.identity()==expected
    except ProcessLookupError:
        return False
