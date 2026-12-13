@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  python developer.py
) else (
  py -3 developer.py
)
if errorlevel 1 pause
