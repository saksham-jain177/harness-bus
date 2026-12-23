# Registers the two Scheduled Tasks that keep the bus face alive.
# Run once:  powershell -NoProfile -ExecutionPolicy Bypass -File ops\install-bus-tasks.ps1
#
# Parameters (all optional; defaults are generic and per-user):
#   -TaskName              logon task (default HarnessBusFace)
#   -WatchdogTaskName      watchdog task (default <TaskName>Watchdog)
#   -Port                  loopback port for the face (default 8788)
#   -Python                interpreter for run_bus.ps1 (default: resolved by run_bus.ps1)
#   -EnvFile               env file for run_bus.ps1 (default <repo>/.env.bus)
#   -WatchIntervalMinutes  watchdog interval (default 5)
param(
    [string]$TaskName = "HarnessBusFace",
    [string]$WatchdogTaskName = "",
    [int]$Port = 8788,
    [string]$Python = "",
    [string]$EnvFile = "",
    [int]$WatchIntervalMinutes = 5
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$script = Join-Path $root "ops\run_bus.ps1"
if (-not (Test-Path $script)) { throw "run_bus.ps1 not found at $script" }
if (-not $WatchdogTaskName) { $WatchdogTaskName = "${TaskName}Watchdog" }

$arg = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`" -Port $Port"
if ($Python) { $arg += " -Python `"$Python`"" }
if ($EnvFile) { $arg += " -EnvFile `"$EnvFile`"" }
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arg
$user = "$env:USERDOMAIN\$env:USERNAME"

$atLogon = New-ScheduledTaskTrigger -AtLogOn -User $user
$logonSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $atLogon `
    -Settings $logonSettings -Description "Starts the harness-bus HTTP face on 127.0.0.1:$Port after logon. Never touches Tailscale." -Force | Out-Null

$every = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes $WatchIntervalMinutes) -RepetitionDuration ([TimeSpan]::MaxValue)
$watchSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes $WatchIntervalMinutes) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $WatchdogTaskName -Action $action -Trigger $every `
    -Settings $watchSettings -Description "Every $WatchIntervalMinutes minutes: if nothing listens on 127.0.0.1:$Port, start the bus face. Idempotent. Never touches Tailscale." -Force | Out-Null

Get-ScheduledTask -TaskName $TaskName, $WatchdogTaskName |
    Select-Object TaskName, State | Format-Table -AutoSize
