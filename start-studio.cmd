@echo off
setlocal
set PYTHONUTF8=1
echo Open http://127.0.0.1:18641/ in this Windows browser. Press Ctrl+C to stop.
python "%~dp0src\studio.py" serve --port 18641
exit /b %ERRORLEVEL%