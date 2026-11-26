@echo off
if not exist "%~dp0runtime\venv\Scripts\pythonw.exe" (
  echo Not installed yet: run INSTALL.bat first.
  pause
  exit /b 1
)
start "" "%~dp0runtime\venv\Scripts\pythonw.exe" "%~dp0app\start.py"
echo The ship's computer is starting (about a minute the first time).
echo Its page: http://127.0.0.1:8765/
timeout /t 4 >nul
