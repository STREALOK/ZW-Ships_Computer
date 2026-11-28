@echo off
title ZW Ship's Computer - opt-ins
echo Her opt-ins: her voice-play library and the Seed Stash, each off unless you choose it.
echo Try her plain first, then add one at a time. Turning one off removes nothing.
echo.
"%~dp0runtime\venv\Scripts\python.exe" "%~dp0app\optin.py" %*
echo.
pause
