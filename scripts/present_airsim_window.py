"""Inspect the packaged AirSim window; --focus only changes window presentation.

No AirSim client, simulator RPC, camera control, keyboard input or process start
is used. Window ownership is checked against the current native RPC listener's
process generation before and after any optional focus attempt.
"""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sys
import time

WORKSPACE=Path(__file__).resolve().parents[1]
if str(WORKSPACE) not in sys.path:sys.path.insert(0,str(WORKSPACE))

from autms_runtime.port_identity import listener_pid
from autms_runtime.process_identity import ProcessHandle


class Rect(ctypes.Structure):
    _fields_=[(key,wintypes.LONG) for key in ('left','top','right','bottom')]


class WindowPlacement(ctypes.Structure):
    _fields_=[('length',wintypes.UINT),('flags',wintypes.UINT),('showCmd',wintypes.UINT),
        ('ptMinPosition',wintypes.POINT),('ptMaxPosition',wintypes.POINT),('rcNormalPosition',Rect)]


def _rect(value):
    return dict(left=value.left,top=value.top,right=value.right,bottom=value.bottom,
        width=value.right-value.left,height=value.bottom-value.top)


def inspect_window(workspace,focus=False):
    if os.name!='nt':raise ValueError('AirSim window inspection requires Windows')
    if type(focus) is not bool:raise ValueError('Focus must be an explicit boolean')
    workspace=Path(workspace).resolve()
    expected=(workspace/'A_No_CNN 150K/CityEnviron/WindowsNoEditor/CityEnviron/Binaries/Win64/CityEnviron.exe').resolve()
    api=ctypes.WinDLL('user32',use_last_error=True)
    callback_type=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    api.EnumWindows.argtypes=[callback_type,wintypes.LPARAM];api.EnumWindows.restype=wintypes.BOOL
    api.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
    api.GetWindowThreadProcessId.restype=wintypes.DWORD
    for name in ('IsWindowVisible','IsIconic','IsWindow'):
        method=getattr(api,name);method.argtypes=[wintypes.HWND];method.restype=wintypes.BOOL
    api.GetWindow.argtypes=[wintypes.HWND,wintypes.UINT];api.GetWindow.restype=wintypes.HWND
    for name in ('GetWindowTextW','GetClassNameW'):
        method=getattr(api,name);method.argtypes=[wintypes.HWND,wintypes.LPWSTR,ctypes.c_int];method.restype=ctypes.c_int
    for name in ('GetWindowRect','GetClientRect'):
        method=getattr(api,name);method.argtypes=[wintypes.HWND,ctypes.POINTER(Rect)];method.restype=wintypes.BOOL
    api.GetWindowPlacement.argtypes=[wintypes.HWND,ctypes.POINTER(WindowPlacement)];api.GetWindowPlacement.restype=wintypes.BOOL
    api.GetForegroundWindow.argtypes=[];api.GetForegroundWindow.restype=wintypes.HWND
    api.ShowWindow.argtypes=[wintypes.HWND,ctypes.c_int];api.ShowWindow.restype=wintypes.BOOL
    for name in ('BringWindowToTop','SetForegroundWindow'):
        method=getattr(api,name);method.argtypes=[wintypes.HWND];method.restype=wintypes.BOOL
    dwm=ctypes.WinDLL('dwmapi',use_last_error=True)
    dwm.DwmGetWindowAttribute.argtypes=[wintypes.HWND,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD]
    dwm.DwmGetWindowAttribute.restype=wintypes.LONG

    def window_pid(handle):
        result=wintypes.DWORD()
        if handle:api.GetWindowThreadProcessId(handle,ctypes.byref(result))
        return int(result.value)

    def text(handle,name):
        buffer=ctypes.create_unicode_buffer(2048)
        getattr(api,name)(handle,buffer,len(buffer))
        return buffer.value

    def details(handle):
        bounds,client=Rect(),Rect()
        if not api.GetWindowRect(handle,ctypes.byref(bounds)) or not api.GetClientRect(handle,ctypes.byref(client)):
            raise ctypes.WinError(ctypes.get_last_error())
        placement=WindowPlacement();placement.length=ctypes.sizeof(placement)
        if not api.GetWindowPlacement(handle,ctypes.byref(placement)):
            raise ctypes.WinError(ctypes.get_last_error())
        cloaked=wintypes.DWORD()
        if dwm.DwmGetWindowAttribute(handle,14,ctypes.byref(cloaked),ctypes.sizeof(cloaked))!=0:
            raise ValueError('Window desktop visibility could not be verified')
        return dict(windowHandle=int(handle),windowTitle=text(handle,'GetWindowTextW'),
            windowClass=text(handle,'GetClassNameW'),windowRect=_rect(bounds),clientRect=_rect(client),
            normalRect=_rect(placement.rcNormalPosition),windowVisible=bool(api.IsWindowVisible(handle)),
            minimized=bool(api.IsIconic(handle)),cloaked=bool(cloaked.value),ownerWindowHandle=int(api.GetWindow(handle,4) or 0))

    pid=listener_pid(41451)
    with ProcessHandle(pid) as process:
        scene=process.identity()
        if process.exited() or Path(scene['executable']).resolve()!=expected:
            raise ValueError('RPC listener is not the live packaged scene')
        matches=[];errors=[]
        @callback_type
        def visit(handle,_):
            if window_pid(handle)==pid and api.IsWindowVisible(handle):
                try:matches.append(details(handle))
                except Exception as error:errors.append(type(error).__name__+': '+str(error))
            return True
        if not api.EnumWindows(visit,0):raise ctypes.WinError(ctypes.get_last_error())
        candidates=[]
        for value in matches:
            size=value['normalRect'] if value['minimized'] else value['clientRect']
            if (value['windowClass']=='UnrealWindow' and value['windowTitle'] and not value['cloaked'] and
                not value['ownerWindowHandle'] and size['width']>=320 and size['height']>=240):
                candidates.append(value)
        if len(candidates)!=1:
            raise ValueError('Expected one visible Unreal main window; found %s; inspected=%s; errors=%s'
                %(len(candidates),json.dumps(matches,ensure_ascii=False),errors))
        selected=candidates[0];handle=selected['windowHandle']

        def same_owner():
            return (not process.exited() and process.identity()==scene and listener_pid(41451)==pid and
                bool(api.IsWindow(handle)) and window_pid(handle)==pid)

        if not same_owner():raise ValueError('Scene or window ownership changed during inspection')
        focus_returned=None
        if focus:
            api.ShowWindow(handle,9 if selected['minimized'] else 5)
            api.BringWindowToTop(handle)
            focus_returned=bool(api.SetForegroundWindow(handle))
            # A bounded wait observes the result; no synthesized input is sent.
            deadline=time.monotonic()+.5
            while time.monotonic()<deadline and api.GetForegroundWindow()!=handle:time.sleep(.02)
        if not same_owner():raise ValueError('Scene or window ownership changed after presentation')
        selected=details(handle)
        front=api.GetForegroundWindow();foreground_pid=window_pid(front)
        return dict(sceneProcessIdentity=scene,**selected,foregroundWindowHandle=int(front or 0),
            foregroundPid=foreground_pid,foregroundIsScene=foreground_pid==pid,
            focusRequested=focus,focusApiReturned=focus_returned,
            focusConfirmed=bool(focus and front==handle and selected['windowVisible'] and not selected['minimized'] and not selected['cloaked']),
            windowPresentationAttempted=focus,flightControlApplied=False,simulatorRpcApplied=False,
            scope='window_presentation_only')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',default=str(WORKSPACE))
    parser.add_argument('--focus',action='store_true',help='Restore and attempt foreground focus, then verify the result')
    args=parser.parse_args()
    print(json.dumps(inspect_window(args.workspace,args.focus),ensure_ascii=False),flush=True)


if __name__=='__main__':main()
