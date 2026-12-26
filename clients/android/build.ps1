param([Parameter(Mandatory=$true)][string]$Jdk,[Parameter(Mandatory=$true)][string]$Tools,[Parameter(Mandatory=$true)][string]$AndroidJar)
$ErrorActionPreference='Stop';Set-Location $PSScriptRoot
function Run([string]$tool,[string[]]$argsList){& $tool @argsList;if($LASTEXITCODE -ne 0){throw "Tool failed: $tool ($LASTEXITCODE)"}}
$o=Join-Path $PWD ("out\"+[DateTime]::UtcNow.ToString("yyyyMMdd-HHmmss-fff"))
foreach($x in @('class','dex','release')){[void][IO.Directory]::CreateDirectory((Join-Path $o $x))}
$classes=Join-Path $o 'class';$dex=Join-Path $o 'dex';$out=Join-Path $o 'release'
$dep=Join-Path $PWD deps;$core=Join-Path $dep 'core-alt.gz';$aar=Join-Path $dep 'webkit.aar';if ((Get-FileHash $core).Hash -ne '940699606B2E00110DB6190615CAC44201B7BC58AD3DAC9BF5E0466A112782E2') {throw 'Unverified official core'}
if ((Get-FileHash $aar -Algorithm SHA1).Hash -ne '952EA5C16AB05A40F3B95C68E38C56CDC1EF2E97'){throw 'Unverified AndroidX AAR'}
$jar=Join-Path $Jdk 'bin\jar.exe';$java=Join-Path $Jdk 'bin\java.exe';$aapt=Join-Path $Tools 'aapt2.exe'
Push-Location $dep;try{Run $jar @('xf',$aar,'classes.jar')}finally{Pop-Location};$wc=Join-Path $dep 'classes.jar'
$javaFiles=@(Get-ChildItem src -Filter '*.java' -Recurse|%{$_.FullName})
Run "$Jdk\bin\javac.exe" (@('-source','8','-target','8','-Xlint:-options','-encoding','UTF-8','-classpath',"$AndroidJar;$wc",'-d',$classes)+$javaFiles)
Run $jar @('cf',"$o\app.jar",'-C',$classes,'.')
Run $java @('-cp',"$Tools\lib\d8.jar",'com.android.tools.r8.D8','--release','--min-api','28','--lib',$AndroidJar,'--output',$dex,"$o\app.jar",$wc)
Run $aapt @('compile','--dir','res','-o',"$o\res.zip")
Run $aapt @('link','--manifest','AndroidManifest.xml','-I',$AndroidJar,'-o',"$o\unsigned.apk","$o\res.zip")
Run 'python' @('pack.py',"$o\unsigned.apk","$dex\classes.dex",$dep)
Run "$Tools\zipalign.exe" @('-p','4',"$o\unsigned.apk","$o\aligned.apk")
$local=Join-Path $env:LOCALAPPDATA 'JasonStudioSigning';[void][IO.Directory]::CreateDirectory($local)
$key=Join-Path $local 'studio-release.p12';$wrap=Join-Path $local 'password.dpapi'
if(!(Test-Path $key)){if(Test-Path $wrap){throw 'Existing signing password has no matching key'}
$bytes=New-Object byte[] 32;$rng=[Security.Cryptography.RandomNumberGenerator]::Create();$rng.GetBytes($bytes);$rng.Dispose()
$env:JASON_SIGN=[Convert]::ToBase64String($bytes);(ConvertTo-SecureString -String $env:JASON_SIGN -AsPlainText -Force|ConvertFrom-SecureString)|Set-Content $wrap
Run "$Jdk\bin\keytool.exe" @('-genkeypair','-keystore',$key,'-storetype','PKCS12','-storepass:env','JASON_SIGN','-keypass:env','JASON_SIGN','-alias','studio','-keyalg','RSA','-keysize','3072','-validity','7300','-dname','CN=Jason Studio Private Build')
}else{$secure=Get-Content $wrap|ConvertTo-SecureString;$env:JASON_SIGN=[Net.NetworkCredential]::new('',$secure).Password}
$apk=Join-Path $out 'Jason-Studio-Android-arm64.apk';try{Run $java @('-jar',"$Tools\lib\apksigner.jar",'sign','--ks',$key,'--ks-pass','env:JASON_SIGN','--ks-key-alias','studio','--v4-signing-enabled','false','--out',$apk,"$o\aligned.apk")}finally{Remove-Item Env:\JASON_SIGN}
Run $java @('-jar',"$Tools\lib\apksigner.jar",'verify','--verbose','--print-certs',$apk)
Run "$Tools\zipalign.exe" @('-c','4',$apk)
Get-FileHash $apk;Write-Output "OUTPUT=$apk"
