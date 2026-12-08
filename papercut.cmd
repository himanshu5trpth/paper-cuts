@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
python "%SCRIPT_DIR%paper-cuts\scripts\papercut.py" %*
exit /b %ERRORLEVEL%
