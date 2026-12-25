@echo off
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
set "PY=%LocalAppData%\Programs\Python\Python314\python.exe"
if not exist "%PY%" set "PY=python"
pushd "%~dp0"
"%PY%" -m unittest discover -v
set "result=%errorlevel%"
popd
if not "%result%"=="0" echo Processing failed. See the report above.
pause
exit /b %result%
