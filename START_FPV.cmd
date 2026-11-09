@echo off
chcp 65001 >nul
title FPV Lab
set PYTHONIOENCODING=utf-8
"%LOCALAPPDATA%\Programs\Python\Python311\python.exe" "%~dp0scripts\fpv_launcher.py" %*
echo.
pause
