# Bus face on Windows — start after logon and keep it alive

The HTTP face is a long-lived process. On this laptop it is started by two
Scheduled Tasks rather than by hand, so a reboot or a crash does not leave
Muse talking to a dead port.

| file | role |
|---|---|
| `run_bus.ps1` | loads `.env.bus`, probes 8788 with a socket connect, starts `bin/bus_http.py --port 8788` hidden. Idempotent: exits without spawning when the port already answers. |
| `install-bus-tasks.ps1` | registers both tasks. Run once, from an elevated shell is not required. |

Two tasks, deliberately:

- **HermesBusFace** — at logon. Starts the face.
- **HermesBusFaceWatchdog** — every 5 minutes. Same script; if the face died, it comes back within five minutes.

## What this does not do

It does not touch Tailscale. Publishing is `tailscale serve`, run once and left
alone: `https://<host>:8443/` -> `http://127.0.0.1:8788`. Port 443 on the same
host belongs to the Hermes dashboard; never repoint it at the bus.

## Verify

```
curl -s http://127.0.0.1:8788/health          # {"ok": true, ...}
Get-ScheduledTaskInfo -TaskName HermesBusFace # LastTaskResult 0
```

`state/bus-launcher.log` records every start attempt: env load, port probe,
spawned pid, or the reason it stood down.
