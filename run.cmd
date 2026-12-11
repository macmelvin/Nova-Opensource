@echo off
rem Start NOVA on Windows. Not yet tested on a real Windows computer.
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 -X utf8 -m nova.start
) else (
  python -X utf8 -m nova.start
)
if errorlevel 1 pause
