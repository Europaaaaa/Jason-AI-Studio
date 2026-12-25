@echo off
setlocal
set PYTHONUTF8=1
python "%~dp0src\studio.py" %*
exit /b %ERRORLEVEL%