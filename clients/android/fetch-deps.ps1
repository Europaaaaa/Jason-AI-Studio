$ErrorActionPreference='Stop';Set-Location $PSScriptRoot
$dep=Join-Path $PWD deps;[void][IO.Directory]::CreateDirectory($dep)
$urls=@{
'core-alt.gz'='https://github.com/MetaCubeX/mihomo/releases/download/v1.19.36/mihomo-android-arm64-v8-v1.19.36.gz';
'webkit.aar'='https://dl.google.com/dl/android/maven2/androidx/webkit/webkit/1.12.1/webkit-1.12.1.aar';
'MIHOMO-LICENSE'='https://raw.githubusercontent.com/MetaCubeX/mihomo/v1.19.36/LICENSE';
'mihomo-v1.19.36-source.zip'='https://codeload.github.com/MetaCubeX/mihomo/zip/refs/tags/v1.19.36'
}
foreach($n in $urls.Keys){if(!(Test-Path -LiteralPath "$dep\$n")){Invoke-WebRequest -Uri $urls[$n] -OutFile "$dep\$n"}}
if((Get-FileHash "$dep\core-alt.gz").Hash -ne '940699606B2E00110DB6190615CAC44201B7BC58AD3DAC9BF5E0466A112782E2'){throw 'Mihomo hash mismatch'}
if((Get-FileHash "$dep\webkit.aar").Hash -ne '18A0A51AD129E0C8563F031D46C8A7E61169F56AE84E562A0D75686941262111'){throw 'AndroidX hash mismatch'}
Write-Output 'Pinned dependencies ready.'
