@echo off
"%~dp0runtime\venv\Scripts\python.exe" "%~dp0app\setbrain.py" local
echo The chat brain is the local one again. Restart the ship's computer (STOP.bat, then START.bat).
echo If the local brain was never installed, run INSTALL.bat again.
pause
