@echo off
title ZW Ship's Computer - installer
echo ZW Ship's Computer: this sets everything up inside this folder.
echo It downloads Python, the voice models and (unless you choose otherwise) the chat brain, about 10 GB with a GPU.
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install\install.ps1" %*
echo.
pause
