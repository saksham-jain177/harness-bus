# Bus face on Windows — start after logon and keep it alive

The HTTP face is a long-lived process. These two PowerShell scripts register it
as Scheduled Tasks so a reboot or a crash does not leave remote participants
talking to a dead port.

| file | role |
|---|---|
| `run_bus.ps1` | loads the env file, probes the port with a socket connect, starts `bin/bus_http.py --port <Port>` hidden. Idempotent: exits without spawning when the port already answers. |
| `install-bus-tasks.ps1` | registers both tasks. Run once — elevation is not required. |

Defaults are generic: port `8788`, env file `<repo>/.env.bus`, tasks
**HarnessBusFace** (at logon) and **HarnessBusFaceWatchdog** (every 5 minutes,
same script; if the face died it comes back within the interval). Everything is
a parameter:

```
powershell -NoProfile -ExecutionPolicy Bypass -File ops\install-bus-tasks.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File ops\install-bus-tasks.ps1 -TaskName MyBusFace -Port 9000 -Python "C:\Tools\Python312\pythonw.exe" -WatchIntervalMinutes 10
```

The installer passes `-Port`, `-Python` and `-EnvFile` through to `run_bus.ps1`,
so the scheduled task needs no environment of its own.

## Interpreter and env resolution in `run_bus.ps1`

1. `-Python` / `$env:BUS_PYTHON`
2. `<repo>\.venv\Scripts\pythonw.exe` (or `python.exe`)
3. `pythonw`, then `python` on PATH
4. `pyw -3`, then `py -3` (Windows Python launcher)

The env file (`-EnvFile`, default `<repo>\.env.bus`) is `KEY=VALUE` per line and
is loaded into the child's process environment — for example `BUS_TOKENS_JSON`.
It is gitignored and must never be committed.

## What this does not do

It does not touch Tailscale. Publishing is `tailscale serve`, run once and left
alone: on an explicit HTTPS port, e.g.

```
tailscale serve --bg --https=8443 http://127.0.0.1:8788
```

so `https://<host>:8443/` proxies to `http://127.0.0.1:8788`. Always name the
HTTPS port: a bare port target publishes on 443, which on the original host
belongs to the Hermes dashboard — never repoint it at the bus.

## Naming

Earlier revisions registered the tasks as `HermesBusFace` /
`HermesBusFaceWatchdog`. Those tasks call the same `run_bus.ps1` and keep
working unchanged. To move to the generic names, unregister the old pair and
run the installer; to keep the old names, pass `-TaskName HermesBusFace
-WatchdogTaskName HermesBusFaceWatchdog`.

## Verify

```
curl -s http://127.0.0.1:8788/health          # {"ok": true, ...}
Get-ScheduledTaskInfo -TaskName HarnessBusFace # LastTaskResult 0
```

`state/bus-launcher.log` records every start attempt: env load, port probe,
spawned pid and interpreter, or the reason it stood down.
