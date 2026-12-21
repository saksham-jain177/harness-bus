# Bus HTTP face launcher — starts 127.0.0.1:8788 after logon (task HermesBusFace).
# Loads tokens from .env.bus (gitignored), refuses to start a second instance,
# never touches Tailscale: publishing is done by `tailscale serve`.
$ErrorActionPreference = "Continue"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$stateDir = Join-Path $root "state"
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null
$log = Join-Path $stateDir "bus-launcher.log"
function Note($m) { "{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $m | Add-Content -Path $log }
Note "launcher start (pid $PID)"

# One launcher at a time: the logon task and the watchdog can fire together.
$mutex = New-Object System.Threading.Mutex($false, "Local\HermesBusFaceLauncher")
$got = $false
try { $got = $mutex.WaitOne(0) } catch { $got = $false }
if (-not $got) { Note "another launcher holds the lock; nothing to do"; exit 0 }

try {
    $envFile = Join-Path $root ".env.bus"
    if (-not (Test-Path $envFile)) { Note "missing .env.bus"; exit 1 }
    foreach ($line in Get-Content $envFile) {
        if ($line -match "^\s*([A-Za-z0-9_]+)=(.*)$") {
            [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2].Trim("'", '"'), "Process")
        }
    }
    Note "env loaded"

    # Socket probe: TcpClient is instant, unlike Get-NetTCPConnection which can stall
    # in a non-interactive task context.
    $busy = $false
    try {
        $c = New-Object System.Net.Sockets.TcpClient
        $busy = $c.ConnectAsync("127.0.0.1", 8788).Wait(700)
        $c.Close()
    } catch { $busy = $false }
    if ($busy) { Note "port 8788 already listening; nothing to do"; exit 0 }
    Note "port free, spawning"

    $py = "C:\Users\Saksham\AppData\Local\Programs\Python\Python312\pythonw.exe"
    if (-not (Test-Path $py)) { Note "pythonw missing at $py"; exit 1 }
    try {
        $p = Start-Process -FilePath $py -ArgumentList "bin\bus_http.py", "--port", "8788" -WorkingDirectory $root -WindowStyle Hidden -PassThru
        Note ("spawned pid " + $p.Id)
    } catch {
        Note ("spawn failed: " + $_.Exception.Message)
        exit 1
    }
} finally {
    if ($got) { try { $mutex.ReleaseMutex() } catch {} }
    $mutex.Dispose()
}
