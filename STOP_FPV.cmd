@echo off
chcp 65001 >nul
title Stop FPV Lab
set PYTHONIOENCODING=utf-8
"%LOCALAPPDATA%\Programs\Python\Python311\python.exe" "%~dp0scripts\fpv_launcher.py" --stop
echo.
pause
