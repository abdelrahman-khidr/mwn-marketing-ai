@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
if errorlevel 1 (
  echo.
  echo Installation did not complete. Review the message above and try again.
  pause
  exit /b 1
)
start "" wscript.exe "%~dp0MWN.vbs"
