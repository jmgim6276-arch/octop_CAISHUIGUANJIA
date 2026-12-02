@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PROBE_PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PROBE_PYTHON%" set "PROBE_PYTHON=%~dp0..\octop-dev\.venv\Scripts\python.exe"
if not exist "%PROBE_PYTHON%" (
  echo Please prepare the development Python environment first.
  pause
  exit /b 2
)
"%PROBE_PYTHON%" "scripts\windows\verify_company_model_delivery.py" %*
set "PROBE_EXIT=%ERRORLEVEL%"
pause
exit /b %PROBE_EXIT%
