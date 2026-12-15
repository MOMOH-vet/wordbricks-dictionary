@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
call Windows.cmd --contribute-only
