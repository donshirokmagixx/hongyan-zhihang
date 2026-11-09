$ErrorActionPreference = 'Stop'
$taskReport = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot 'review_summary.html')).Path
$taskBrowser = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
if (-not (Test-Path -LiteralPath $taskBrowser)) { throw 'Desktop Edge executable is unavailable.' }
$taskUri = ([Uri]$taskReport).AbsoluteUri
Start-Process -FilePath $taskBrowser -ArgumentList @('--new-window','--start-maximized',$taskUri)
if (-not ('AutmsReviewDesktopWindow' -as [type])) {
Add-Type @'
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class AutmsReviewDesktopWindow {
 public delegate bool Callback(IntPtr h, IntPtr p);
 [DllImport("user32.dll")] public static extern bool EnumWindows(Callback cb, IntPtr p);
 [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
 [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
 [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint p);
 [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int n);
 [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
 [DllImport("user32.dll")] public static extern bool IsZoomed(IntPtr h);
 [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out Rect r);
 [StructLayout(LayoutKind.Sequential)] public struct Rect { public int Left,Top,Right,Bottom; }
 public static IntPtr Find() {
  IntPtr result=IntPtr.Zero;
  EnumWindows((h,p)=>{
   var s=new StringBuilder(1024); GetWindowText(h,s,s.Capacity);
   if (IsWindowVisible(h) && s.ToString().Contains("AUTMS 首批审核结果")) { result=h; return false; }
   return true;
  },IntPtr.Zero); return result;
 }
}
'@
}
$taskWindow = [IntPtr]::Zero
for ($taskAttempt=0; $taskAttempt -lt 24; $taskAttempt++) {
    $taskWindow = [AutmsReviewDesktopWindow]::Find()
    if ($taskWindow -ne [IntPtr]::Zero) { break }
    Start-Sleep -Milliseconds 250
}
if ($taskWindow -eq [IntPtr]::Zero) { throw 'The report window could not be located; no unrelated window was changed.' }
[uint32]$taskOwnerPid = 0
[void][AutmsReviewDesktopWindow]::GetWindowThreadProcessId($taskWindow,[ref]$taskOwnerPid)
$taskOwner = Get-Process -Id $taskOwnerPid
if ($taskOwner.Path -ne $taskBrowser) { throw 'Report window process identity does not match Edge.' }
[void][AutmsReviewDesktopWindow]::ShowWindow($taskWindow,3)
$taskForegroundRequested = [AutmsReviewDesktopWindow]::SetForegroundWindow($taskWindow)
Start-Sleep -Milliseconds 250
$taskRect = [AutmsReviewDesktopWindow+Rect]::new()
[void][AutmsReviewDesktopWindow]::GetWindowRect($taskWindow,[ref]$taskRect)
$taskResult = [ordered]@{
    opened=$true; browser='ordinary Microsoft Edge desktop window'; report=$taskReport
    maximized=[AutmsReviewDesktopWindow]::IsZoomed($taskWindow)
    nativeWidth=$taskRect.Right-$taskRect.Left; nativeHeight=$taskRect.Bottom-$taskRect.Top
    foregroundRequested=$taskForegroundRequested; processId=$taskOwnerPid
    viewportEmulationUsed=$false
    previousAutomationBrowser='Resize request failed because that profile is owned by another instance; no shared browser was killed.'
}
$taskResult | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'desktop_window.json') -Encoding utf8
$taskResult | ConvertTo-Json -Compress
