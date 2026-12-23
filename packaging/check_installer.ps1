# Installs a built Setup as a player would, checks what it leaves on the PC, and removes it again.
#   packaging\check_installer.ps1 -Setup FILE
# Only for a PC without poe-coach, such as GitHub's runner: it stops when there is one.
param([Parameter(Mandatory)][string]$Setup)
$ErrorActionPreference = 'Stop'
$app = "$env:LOCALAPPDATA\Programs\poe-coach"
$data = "$env:LOCALAPPDATA\poe-coach"
$menu = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\poe-coach.lnk"
$desktop = Join-Path ([Environment]::GetFolderPath('Desktop')) 'poe-coach.lnk'
$run = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$listed = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{2456F8E0-5B07-4A4E-97DF-9AE8436540F4}_is1'

function Assert([bool]$Ok, [string]$What) {
    Write-Host "$(if ($Ok) { 'ok  ' } else { 'FAIL' }) $What"
    if (-not $Ok) { throw $What }
}
function Wait-Until([scriptblock]$Condition, [int]$Seconds = 60) {
    $end = (Get-Date).AddSeconds($Seconds)
    while (-not (& $Condition)) {
        if ((Get-Date) -gt $end) { return $false }
        Start-Sleep -Milliseconds 500
    }
    $true
}
function Install([string[]]$More = @()) {
    $all = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART') + $More
    (Start-Process $Setup $all -Wait -PassThru).ExitCode
}
function Get-Startup { (Get-ItemProperty $run -ErrorAction SilentlyContinue).'poe-coach' }
function Get-Running { @(Get-Process poe-coach, poecoach -ErrorAction SilentlyContinue).Count }

foreach ($path in $app, $data, $listed) {
    if (Test-Path -LiteralPath $path) { throw "poe-coach is on this PC already: $path" }
}
$Setup = (Resolve-Path -LiteralPath $Setup).Path

Assert ((Install) -eq 0) 'Setup ends without an error'
Assert (Test-Path "$app\poe-coach.exe") 'the app is in the player''s own Programs folder'
Assert (Test-Path $menu) 'it is in the Start menu'
Assert (-not (Test-Path $desktop)) 'no desktop icon unless ticked'
Assert ($null -eq (Get-Startup)) 'it doesn''t start with Windows unless ticked'
Assert ((Get-ItemProperty $listed).DisplayName -eq 'poe-coach') 'Windows lists it under installed apps'
Assert (-not (Test-Path $data)) 'Setup makes no player data'

uv run --locked python "$PSScriptRoot\smoke.py" $app
if ($LASTEXITCODE) { throw 'The installed app failed its checks.' }

Start-Process "$app\poe-coach.exe"
Assert (Wait-Until { Test-Path "$data\coach.db" }) 'the first start makes the player''s data'
Start-Sleep 5
Set-Content "$app\_internal\old-library.txt" 'from the old version'
Assert ((Install '/TASKS=autostart') -eq 0) 'an update goes over the running app'
Assert (Wait-Until { (Get-Running) -eq 0 } 10) 'the old copy was closed'
Assert (-not (Test-Path "$app\_internal\old-library.txt")) 'nothing of the old version stays'
Assert (Test-Path "$data\coach.db") 'the player''s data stays'
Assert ((Get-Startup) -eq "`"$app\poe-coach.exe`" --tray") 'ticked, it starts with Windows in the tray'

Start-Process "$app\poe-coach.exe" '--tray'
Assert (Wait-Until { (Get-Running) -gt 0 }) 'it starts again after the update'
Start-Sleep 5
Start-Process "$app\unins000.exe" '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait
Assert (Wait-Until { -not (Test-Path "$app\poe-coach.exe") -and -not (Test-Path $listed) }) 'uninstalled while running'
Assert (Wait-Until { -not (Test-Path $app) } 20) 'the program folder is gone'
Assert ((Get-Running) -eq 0) 'nothing of it runs'
Assert (-not (Test-Path $menu) -and $null -eq (Get-Startup)) 'no shortcut and no startup entry is left'
Assert (Test-Path "$data\coach.db") 'the player''s data is kept'
Write-Host 'All installer checks passed.'
