@echo off
setlocal
cd /d "%~dp0"
title Cartorio Gestao - Endereco seguro (HTTPS)
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
"%PS%" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar_https.ps1"
set "RC=%ERRORLEVEL%"
echo.
if not "%RC%"=="0" echo O endereco seguro nao foi instalado.
pause
exit /b %RC%
