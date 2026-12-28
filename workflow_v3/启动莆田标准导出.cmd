@echo off
setlocal
pushd "%~dp0"
python -X utf8 workflow.py %*
set "CODE=%ERRORLEVEL%"
popd
pause
exit /b %CODE%
