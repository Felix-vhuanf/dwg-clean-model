@echo off
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
set "PY=%LocalAppData%\Programs\Python\Python314\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0run.py" --check %*
if errorlevel 1 echo Processing failed. See the report above.
pause
