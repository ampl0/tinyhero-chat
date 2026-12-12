@echo off
rem TinyHero - one-click start (Windows). Double-click this file.
cd /d %~dp0
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo TinyHero needs Python 3. Install it from https://www.python.org/downloads/
  echo^ (tick "Add python.exe to PATH" during install^), then double-click run.bat again.
  pause
  exit /b 1
)
%PY% server.py %*
pause
