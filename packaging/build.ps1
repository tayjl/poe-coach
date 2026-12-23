# Builds the app folder, checks it, then makes the installer if Inno Setup is on this PC.
#   packaging\build.ps1 [-Out FOLDER] [-Engine ENGINE_ROOT] [-RequireInstaller]
param(
    [string]$Out = (Join-Path $env:TEMP 'poe-coach-build'),
    [string]$Engine,             # e.g. $env:LOCALAPPDATA\poe-coach\engine: also checks an item on PoB
    [switch]$RequireInstaller    # fail when Inno Setup is missing
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot
$python = '--project', $repo, '--locked', '--group', 'package', '--extra', 'mcp'

function Invoke-Checked([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE) { throw "$Exe failed with exit code $LASTEXITCODE" }
}

$app = Join-Path $Out 'dist\poe-coach'
Invoke-Checked uv (@('run') + $python + @('pyinstaller', "$PSScriptRoot\poecoach.spec", '--noconfirm',
        '--distpath', "$Out\dist", '--workpath', "$Out\work"))

$smoke = @("$PSScriptRoot\smoke.py", $app)
if ($Engine) { $smoke += '--engine', $Engine }
Invoke-Checked uv (@('run') + $python + @('python') + $smoke)

$iscc = @(
    (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
if ($iscc) {
    $version = (Get-Item "$app\poe-coach.exe").VersionInfo.ProductVersion
    Invoke-Checked $iscc @("/DAppVersion=$version", "/DSource=$app",
        "/DIcon=$Out\work\poecoach\poe-coach.ico", "/O$Out\installer", "$PSScriptRoot\installer.iss")
}
elseif ($RequireInstaller) { throw 'Inno Setup 6 was not found.' }
else { Write-Warning 'Inno Setup 6 was not found, so no installer was made.' }
Write-Host "Done: $Out"
