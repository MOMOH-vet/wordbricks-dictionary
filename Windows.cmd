@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if defined WORDBRICKS_PYTHON (
  "%WORDBRICKS_PYTHON%" launch.py
  goto done
)
where py >nul 2>nul
if not errorlevel 1 (
  py -3 launch.py
  goto done
)
for /f "delims=" %%P in ('where python.exe 2^>nul ^| findstr /i /v "WindowsApps"') do (
  "%%P" launch.py
  goto done
)
echo Install Python 3.12 with Tcl/Tk and the launcher from python.org.
echo Or set WORDBRICKS_PYTHON to the full path of an installed python.exe.
pause
exit /b 1
:done
if errorlevel 1 (
  pause
  exit /b 1
)
exit /b 0
