@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup-dev.cmd first.
  exit /b 1
)
".venv\Scripts\python.exe" "scripts\windows\dev.py" %*
exit /b %ERRORLEVEL%
