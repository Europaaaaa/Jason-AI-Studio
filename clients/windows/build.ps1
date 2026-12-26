$ErrorActionPreference='Stop'
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& $csc /nologo /target:winexe /r:System.Windows.Forms.dll /r:System.Drawing.dll /out:"$PSScriptRoot\Jason AI Studio.exe" "$PSScriptRoot\Launcher.cs"
if($LASTEXITCODE -ne 0){throw 'Compilation failed'}
