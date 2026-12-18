@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "WB_MODE="
set "WB_HELP="
if /i "%~1"=="--contribute-only" set "WB_HELP=--contribute-only"
if /i "%~1"=="doctor" set "WB_MODE=doctor"
rem Only the packaged Windows archive enables the isolated runtime.
set "WB_PORTABLE=0"
if "%WB_PORTABLE%"=="1" (
  if not exist "runtime\python314._pth" goto incomplete
  if not exist "runtime\python.exe" goto incomplete
  set "TCL_LIBRARY="
  set "TK_LIBRARY="
  set "TCLLIBPATH="
  if not defined WB_MODE (
    if not exist "runtime\pythonw.exe" goto incomplete
    start "" "runtime\pythonw.exe" -B -X utf8 launch.py %WB_HELP%
    if errorlevel 1 goto incomplete
    exit /b 0
  )
  "runtime\python.exe" -B -X utf8 launch.py doctor
  if errorlevel 3 if not errorlevel 4 exit /b 3
  if not errorlevel 1 exit /b 0
  echo The bundled runtime could not start the desktop. Check the error above.
  goto stop
)
if defined WORDBRICKS_PYTHON (
  "%WORDBRICKS_PYTHON%" launch.py %WB_MODE% %WB_HELP%
  if errorlevel 3 if not errorlevel 4 exit /b 3
  if not errorlevel 1 exit /b 0
  goto failed
)
rem Search PATH only. Never launch the bare Microsoft Store redirector.
for /f "delims=" %%P in ('%SystemRoot%\System32\where.exe $PATH:py.exe 2^>nul') do (
  if /i not "%%P"=="%LOCALAPPDATA%\Microsoft\WindowsApps\py.exe" (
    "%%P" -3 launch.py %WB_MODE% %WB_HELP%
    if errorlevel 3 if not errorlevel 4 exit /b 3
    if not errorlevel 1 exit /b 0
  )
)
for /f "delims=" %%P in ('%SystemRoot%\System32\where.exe $PATH:python.exe 2^>nul') do (
  if /i not "%%P"=="%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe" (
    "%%P" launch.py %WB_MODE% %WB_HELP%
    if errorlevel 3 if not errorlevel 4 exit /b 3
    if not errorlevel 1 exit /b 0
  )
)
rem Look up actual packaged runtimes for this user, even if only the alias is on PATH.
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command ^
  "$packages = Get-AppxPackage -Name 'PythonSoftwareFoundation.Python.3*' -ErrorAction Silently | Sort-Object Version -Descending;" ^
  "foreach ($pkg in $packages) { if (!$pkg.InstallLocation) { continue }; $exe = Join-Path $pkg.InstallLocation 'python.exe';" ^
  "if (Test-Path -LiteralPath $exe -PathType Leaf) { $LASTEXITCODE = 1; if ($env:WB_MODE) { & $exe launch.py doctor } elseif ($env:WB_HELP) { & $exe launch.py --contribute-only } else { & $exe launch.py }; if ($LASTEXITCODE -eq 3) { exit 3 }; if ($LASTEXITCODE -eq 0) { exit 0 } } }; exit 1"
if errorlevel 3 if not errorlevel 4 exit /b 3
if not errorlevel 1 exit /b 0
goto failed
:incomplete
echo Incomplete Windows package. Verify the ZIP and extract it again into a new folder.
goto stop
:failed
echo No usable desktop Python found. Try the Windows-x64 ZIP from the official release
echo or set WORDBRICKS_PYTHON to the full path of an installed python.exe with Tk.
echo With Python but without Tk, run the offline build command from README.md.
:stop
if not defined WB_MODE pause
exit /b 1
