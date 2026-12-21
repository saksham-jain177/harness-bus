# Registers the two Scheduled Tasks that keep the bus face alive.
# Run once:  powershell -NoProfile -ExecutionPolicy Bypass -File ops\install-bus-tasks.ps1
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$script = Join-Path $root "ops\run_bus.ps1"
if (-not (Test-Path $script)) { throw "run_bus.ps1 not found at $script" }

$arg = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arg
$user = "$env:USERDOMAIN\$env:USERNAME"

$atLogon = New-ScheduledTaskTrigger -AtLogOn -User $user
$logonSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName "HermesBusFace" -Action $action -Trigger $atLogon `
    -Settings $logonSettings -Description "Starts the harness-bus HTTP face on 127.0.0.1:8788 after logon. Never touches Tailscale." -Force | Out-Null

$every5 = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration ([TimeSpan]::MaxValue)
$watchSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "HermesBusFaceWatchdog" -Action $action -Trigger $every5 `
    -Settings $watchSettings -Description "Every 5 minutes: if nothing listens on 127.0.0.1:8788, start the bus face. Idempotent. Never touches Tailscale." -Force | Out-Null

Get-ScheduledTask -TaskName "HermesBusFace", "HermesBusFaceWatchdog" |
    Select-Object TaskName, State | Format-Table -AutoSize
