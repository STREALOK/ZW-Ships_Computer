@echo off
setlocal
rem Removes the ship's computer, asking about each part first. Your own things are kept unless you say otherwise.
rem To see what it would remove, with nothing removed: UNINSTALL.bat -DryRun
set "ZWKIT=%~dp0."
set "ZWSELF=%~f0"
set "ZWPS=%TEMP%\zw-ships-computer-uninstall.ps1"
copy /y "%~dp0install\uninstall.ps1" "%ZWPS%" >nul
if errorlevel 1 goto nocopy
powershell -NoProfile -ExecutionPolicy Bypass -File "%ZWPS%" -Kit "%ZWKIT%" %*
set "ZWRC=%ERRORLEVEL%"
del "%ZWPS%" >nul 2>&1
echo.
pause
if not "%ZWRC%"=="0" exit /b %ZWRC%
if exist "%ZWKIT%\app\ships_computer.py" exit /b 0
rem the program is gone: this file removes itself, and the folder too when nothing of yours is left in it
start "" /min cmd /d /c "cd /d "%%TEMP%%" & timeout /t 2 >nul & del /q "%%ZWSELF%%" & rd "%%ZWKIT%%" 2>nul"
exit /b 0
:nocopy
echo Could not start the uninstaller: install\uninstall.ps1 is missing here, or it could not be copied to Windows' temporary folder.
pause
exit /b 1
