@echo off
rem Automation-Flow Desk on Windows (macOS and Linux: ./automation-flow-desk). Everything else is in bootstrap.py.
where py >nul 2>nul
if %ERRORLEVEL%==0 (py -3 "%~dp0bootstrap.py" %*) else (python "%~dp0bootstrap.py" %*)
