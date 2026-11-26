@echo off
curl.exe -s -X POST -H "Content-Type: application/json" -d "{}" http://127.0.0.1:8765/quit >nul 2>&1
timeout /t 2 >nul
if exist "%~dp0runtime\brain.pid" (
  set /p BRAINPID=<"%~dp0runtime\brain.pid"
  call taskkill /pid %%BRAINPID%% /f >nul 2>&1
  del "%~dp0runtime\brain.pid" >nul 2>&1
)
echo The ship's computer is stopped.
timeout /t 3 >nul
