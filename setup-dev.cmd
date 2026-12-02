@echo off
setlocal
cd /d "%~dp0"
call uv sync --frozen --inexact --extra company-skills --python 3.12.13 --python-preference only-managed
if errorlevel 1 exit /b %ERRORLEVEL%
".venv\Scripts\python.exe" "scripts\windows\bootstrap_company_node.py"
if errorlevel 1 exit /b %ERRORLEVEL%
pushd dashboard
call npm.cmd ci --no-audit --no-fund
set "SETUP_RESULT=%ERRORLEVEL%"
popd
if not "%SETUP_RESULT%"=="0" exit /b %SETUP_RESULT%
".venv\Scripts\python.exe" "scripts\windows\bootstrap_tools.py"
if errorlevel 1 exit /b %ERRORLEVEL%
git config core.longpaths true
git config core.autocrlf false
git config core.hooksPath scripts/windows/hooks
echo Development dependencies ready. Run dev.cmd start.
