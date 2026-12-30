@echo off
title Xeno360 install
if not exist "%~dp0installers\windows.ps1" (
  echo Unzip the whole Xeno360 folder first, then run this file from there.
  pause
  exit /b 1
)
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0installers\windows.ps1"
exit /b %errorlevel%
