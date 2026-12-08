@echo off
setlocal
pnputil /add-driver "%~dp0zero-kvm-rndis.inf" /install
exit /b %errorlevel%
