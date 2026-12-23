# Bus HTTP face launcher — starts 127.0.0.1:<Port> after logon.
# Loads tokens from the env file (default <repo>/.env.bus, gitignored), refuses
# to start a second instance, never touches Tailscale: publishing is done by
# `tailscale serve`.
#
# Parameters (all optional):
#   -Port     loopback port for the face (default 8788)
#   -Python   python/pythonw executable; default $env:BUS_PYTHON, else the repo
#             .venv, else pythonw/python on PATH, else the py launcher
#   -EnvFile  KEY=VALUE env file to load; default <repo>/.env.bus
param(
    [int]$Port = 8788,
    [string]$Python = $env:BUS_PYTHON,
    [string]$EnvFile = ""
)
$ErrorActionPreference = "Continue"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if (-not $EnvFile) { $EnvFile = Join-Path $root ".env.bus" }
$stateDir = Join-Path $root "state"
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null
$log = Join-Path $stateDir "bus-launcher.log"
function Note($m) { "{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $m | Add-Content -Path $log }
Note "launcher start (pid $PID, port $Port)"

# Resolve an interpreter without hardcoding a user's install path.
function Resolve-Python([string]$explicit, [string]$repoRoot) {
    if ($explicit) {
        $cmd = Get-Command $explicit -ErrorAction SilentlyContinue
        if ($cmd) { return @{ Exe = $cmd.Source; Prefix = @() } }
        if (Test-Path $explicit) { return @{ Exe = $explicit; Prefix = @() } }
        return $null
    }
    foreach ($rel in "Scripts\pythonw.exe", "Scripts\python.exe") {
        $p = Join-Path $repoRoot ".venv\$rel"
        if (Test-Path $p) { return @{ Exe = $p; Prefix = @() } }
    }
    foreach ($name in "pythonw", "python") {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd) { return @{ Exe = $cmd.Source; Prefix = @() } }
    }
    foreach ($name in "pyw", "py") {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd) { return @{ Exe = $cmd.Source; Prefix = @("-3") } }
    }
    return $null
}

# One launcher at a time: the logon task and the watchdog can fire together.
$mutex = New-Object System.Threading.Mutex($false, "Local\HarnessBusFaceLauncher")
$got = $false
try { $got = $mutex.WaitOne(0) } catch { $got = $false }
if (-not $got) { Note "another launcher holds the lock; nothing to do"; exit 0 }

try {
    if (-not (Test-Path $EnvFile)) { Note "missing env file $EnvFile"; exit 1 }
    foreach ($line in Get-Content $EnvFile) {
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
        $busy = $c.ConnectAsync("127.0.0.1", $Port).Wait(700)
        $c.Close()
    } catch { $busy = $false }
    if ($busy) { Note "port $Port already listening; nothing to do"; exit 0 }
    Note "port free, spawning"

    $py = Resolve-Python -explicit $Python -repoRoot $root
    if (-not $py) {
        Note "no python interpreter found; pass -Python or set BUS_PYTHON"
        exit 1
    }
    $argList = @($py.Prefix) + @("bin\bus_http.py", "--port", "$Port")
    try {
        $p = Start-Process -FilePath $py.Exe -ArgumentList $argList -WorkingDirectory $root -WindowStyle Hidden -PassThru
        Note ("spawned pid " + $p.Id + " via " + $py.Exe)
    } catch {
        Note ("spawn failed: " + $_.Exception.Message)
        exit 1
    }
} finally {
    if ($got) { try { $mutex.ReleaseMutex() } catch {} }
    $mutex.Dispose()
}
