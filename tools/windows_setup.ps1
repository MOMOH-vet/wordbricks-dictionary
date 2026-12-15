# Run from the project root on Windows. The input is the already published portable package.
param([Parameter(Mandatory)][ValidatePattern('^[A-Fa-f0-9]{64}$')][string]$Sha256)
$ErrorActionPreference = 'Stop'
$package = '.work\WordBricks-Windows-x64.zip'
$hash = (Get-FileHash $package -Algorithm SHA256).Hash
if ($hash -ne $Sha256) { throw 'Wrong package' }
Set-Content -Encoding ascii -Path .work\Desktop.sha256 -Value $hash
$png = [IO.File]::ReadAllBytes((Resolve-Path 'brand/icon.png').Path)
$header = [byte[]](0,0,1,0,1,0,128,128,0,0,1,0,32,0) + [BitConverter]::GetBytes([int]$png.Length) + [BitConverter]::GetBytes([int]22)
[IO.File]::WriteAllBytes((Join-Path $PWD '.work/app.ico'), $header + $png)
$compiler = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
& $compiler /nologo /target:winexe /platform:x64 /optimize+ /utf8output /codepage:65001 /win32icon:.work\app.ico `
    /r:System.IO.Compression.dll /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:Microsoft.CSharp.dll `
    "/resource:$package,Desktop.zip" /resource:.work\Desktop.sha256,Desktop.sha256 `
    /out:.work\WordBricks-Setup-x64.exe tools\WindowsSetup.cs
if ($LASTEXITCODE) { throw 'Windows setup build failed' }
Get-FileHash .work\WordBricks-Setup-x64.exe
