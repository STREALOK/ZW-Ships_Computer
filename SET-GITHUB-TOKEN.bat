@echo off
title ZW Ship's Computer - GitHub brain
echo The chat brain can run on GitHub Models instead of this PC: free, with daily limits, and filtered by GitHub.
echo Make a fine-grained personal access token on github.com (Settings, Developer settings) with the
echo "Models: read" permission, then paste it here. It is stored for your Windows user only (Windows DPAPI).
echo.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t = Read-Host 'GitHub token' -AsSecureString; $d = Join-Path $env:LOCALAPPDATA 'ZW-ShipsComputer'; New-Item -ItemType Directory -Force $d | Out-Null; ConvertFrom-SecureString $t | Set-Content -Encoding Ascii (Join-Path $d 'github-token.dpapi'); 'saved'"
"%~dp0runtime\venv\Scripts\python.exe" "%~dp0app\setbrain.py" github
echo Restart the ship's computer (STOP.bat, then START.bat). USE-LOCAL-BRAIN.bat switches back.
pause
