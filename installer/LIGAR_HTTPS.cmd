@echo off
setlocal
cd /d "%~dp0"
title Cartorio Gestao - Liberar a porta do HTTPS
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
"%PS%" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0liberar_https.ps1" %*
set "RC=%ERRORLEVEL%"
echo.
pause
exit /b %RC%
