@echo off
setlocal
set PYTHONUTF8=1
python "%~dp0src\studio_agent.py" %*
exit /b %ERRORLEVEL%
