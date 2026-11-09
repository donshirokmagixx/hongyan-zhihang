@echo off
chcp 65001 >nul
title AUTMS Research Launcher
"E:\anaconda\envs\airsim_drl\python.exe" "%~dp0scripts\demo_launcher.py" --research --research-rgbd %*
echo.
pause
