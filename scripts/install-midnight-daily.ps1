# Explicit user-session installation. Never run this from a build or test.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$CacheDirectory,
    [ValidateRange(1,3)][int]$Workers = 3
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\pythonw.exe'
$taskName = 'TradeForge Midnight Research'
$cache = [IO.Path]::GetFullPath($CacheDirectory).TrimEnd('\')
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Missing project Python environment' }
if ($cache.Contains('"') -or $cache.Length -lt 4) { throw 'Use a dedicated cache folder' }
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) { throw 'Task already exists' }
$arguments = '-m scripts.midnight_daily --capture --workers {0} --cache-dir "{1}"' -f $Workers, $cache
$action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $root
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$start = [DateTime]::UtcNow.Date.AddMinutes(5).ToLocalTime()
while ($start -le (Get-Date)) { $start = $start.AddHours(1) }
$hourly = New-ScheduledTaskTrigger -Once -At $start -RepetitionInterval (New-TimeSpan -Hours 1)
$logon = New-ScheduledTaskTrigger -AtLogOn -User $user
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger @($logon,$hourly) -Principal $principal -Settings $settings -Description 'Verified post-close tick capture, Midnight paper monitoring and research audit. No order placement.'
