@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "WB_MODE="
if /i "%~1"=="doctor" set "WB_MODE=doctor"
if defined WORDBRICKS_PYTHON (
  "%WORDBRICKS_PYTHON%" launch.py %WB_MODE%
  if not errorlevel 1 exit /b 0
  goto failed
)
rem Search PATH only. Never launch the bare Microsoft Store redirector.
for /f "delims=" %%P in ('%SystemRoot%\System32\where.exe $PATH:py.exe 2^>nul') do (
  if /i not "%%P"=="%LOCALAPPDATA%\Microsoft\WindowsApps\py.exe" (
    "%%P" -3 launch.py %WB_MODE%
    if not errorlevel 1 exit /b 0
  )
)
for /f "delims=" %%P in ('%SystemRoot%\System32\where.exe $PATH:python.exe 2^>nul') do (
  if /i not "%%P"=="%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe" (
    "%%P" launch.py %WB_MODE%
    if not errorlevel 1 exit /b 0
  )
)
rem Look up actual packaged runtimes for this user, even if only the alias is on PATH.
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command ^
  "$packages = Get-AppxPackage -Name 'PythonSoftwareFoundation.Python.3*' -ErrorAction Silently | Sort-Object Version -Descending;" ^
  "foreach ($pkg in $packages) { if (!$pkg.InstallLocation) { continue }; $exe = Join-Path $pkg.InstallLocation 'python.exe';" ^
  "if (Test-Path -LiteralPath $exe -PathType Leaf) { $LASTEXITCODE = 1; if ($env:WB_MODE) { & $exe launch.py doctor } else { & $exe launch.py }; if ($? -and $LASTEXITCODE -eq 0) { exit 0 } } }; exit 1"
if not errorlevel 1 exit /b 0
:failed
echo No usable desktop Python found. Install Python 3.10+ with Tcl/Tk from python.org
echo or set WORDBRICKS_PYTHON to the full path of an installed python.exe.
echo With Python but without Tk, run the offline build command from README.md.
if not defined WB_MODE pause
exit /b 1
