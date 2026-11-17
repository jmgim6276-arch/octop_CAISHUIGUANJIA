@echo off
call "%~dp0verify-company-model.cmd" --expiry-only
exit /b %ERRORLEVEL%
