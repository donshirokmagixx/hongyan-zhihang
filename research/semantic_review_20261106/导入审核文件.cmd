@echo off
setlocal
if "%~1"=="" goto usage
"C:\Users\35128\AppData\Local\Programs\Python\Python311\python.exe" "%~dp0workspace.py" import --payload "%~1"
if errorlevel 1 goto failed
echo Review imported as a new offline version. Original data was not changed.
pause
exit /b 0
:usage
echo Drag the exported review JSON onto this file, or pass its quoted path.
pause
exit /b 1
:failed
echo Import failed. Keep the JSON and read the reason above. No flight was requested.
pause
exit /b 1
