@echo off
chcp 65001 >nul
title AUTMS Demo Launcher
"E:\anaconda\envs\airsim_drl\python.exe" "%~dp0scripts\demo_launcher.py" %*
echo.
pause
