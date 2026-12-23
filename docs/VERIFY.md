# Verification log

Every claim in the README traces to a command here. Run on this machine, 2026-12-06.

## Bus core

```
$ python -m pytest tests -q
............                                                             [100%]
12 passed in 1.50s
```

Covers: idempotent append · unknown-sender refusal · recipient-scoped inbox · cursor advance ·
offline message delivered once and not redelivered on a second pass · three-strike dead-letter ·
reply recording at hop+1 · hop cap stopping a loop · broadcast fan-out · TTL expiry · recent scoped
per participant · OpenBot event-log mapping · Hermes HTTP adapter reply capture.

```
$ python -m bus.cli --db .demo.db demo
{"pass1":{"sent":1,...},"qoder_received":["give me the failing test name"],
 "hermes_received":["test_token_refresh"],"ledger":{"messages":2,"pending":0,"delivered":2}}

$ python -m bus.cli --db .demo.db recent
    1   hermes -> qoder    hop=0 give me the failing test name
    2    qoder -> hermes   hop=1 test_token_refresh
```

## Bus MCP face

```
tools: ['bus_post', 'bus_inbox', 'bus_status', 'bus_recent']

bus_post {"ok": true, "seq": 3, "msg_id": "4cf24a5de79141af92c236f2849ae71d", "duplicate": false}
bus_recent {"messages": [{"sender": "qoder", "recipient": "hermes", "body": "qoder: found the failing test…"}]}
```

Registered as a second Qoder connector: `mcpServers.bus` in `~/.qoder/settings.json`
(`BUS_DB`, `BUS_PARTICIPANT=qoder`). The `hermes` connector is untouched.

## Live Hermes round trip

```
{"posted": 3, "msg_id": "aa916ac5e1e1425f8c4ef730d8c050af"}
{"health": {"ok": true, "transport": "api", "session": "20260822_021851_ca6ff8"}}
{"pump": {"sent": 1, "failed": 0, "dead": 0, "replies": 1}}
{"ledger": {"messages": 4, "pending": 2, "delivered": 2, "dead": 0, "participants": 3}}

    1  hermes -> qoder   hop=0 'summarise the failing test in one line'
    2  hermes -> qoder   hop=0 'ping from hermes: do the nudge test'
    3   qoder -> hermes  hop=0 'Reply with exactly the word PONG and nothing else.'
    4  hermes -> qoder   hop=1 'PONG'
```

That is a real turn on the Hermes gateway (:8377), not a stub.

## Hook behaviour

```
$ python bin/bus_inbox.py      # one message waiting
[harness-bus] 1 message(s) waiting from hermes. Call bus_inbox to read them.
{"bus": "pending", "count": 1, "acked": false}
exit=2

$ python bin/bus_inbox.py      # same message, still not acked
exit=2

$ # after the agent calls bus_inbox (acks)
$ python bin/bus_inbox.py
exit=0
```

Deliberate: the hook nudges and does **not** ack, so a harness that silently swallows hook stdout
cannot lose a message. `BUS_HOOK_ACK=1` switches to content + ack, for harnesses whose exit-2
injection is proven (Qoder CLI does; the IDE has not been shown to).

Configured in `~/.qoder/settings.json` under `hooks.Stop` and `hooks.SessionStart`, 5 s timeout.

## OpenBot

```
health: {"ok": true, "transport": "event-log", "events": 14873, "sequence": 86459}
polled: 3
  seq 86451 | d6eea3d8-… | agent-memory.agent-memory.created
send: openbot has no external command intake; read-only participant
```

## End-to-end live run

`python tests/e2e_live.py` — a real MCP stdio client (Qoder's actual protocol surface), a real
subprocess MCP server, the SQLite ledger, and a real model turn on the Hermes gateway:

```
PASS  MCP handshake  [harness-bus]
PASS  four bus tools advertised  [bus_post,bus_inbox,bus_status,bus_recent]
PASS  bus_post accepted  [{"ok": true, "seq": 1, ...}]
PASS  gateway reachable  [{"ok": true, "session": "20260822_021851_ca6ff8"}]
PASS  pump delivered 1 and captured 1 reply  [sent=1 replies=1]
PASS  reply is PONG at hop 1  [hermes->qoder hop=1 body='PONG']
PASS  inbox has 1 message
PASS  inbox carries PONG  [['PONG']]
PASS  second read is empty (acked once)
PASS  message survived the restart
PASS  post from registered sender accepted
PASS  dead letters stayed zero
all checks passed
```

## The real Qoder client connected

From `~/.qoder/logs/runs/.../qodercli.log`, after registering `mcpServers.bus`:

```
17:46:03 [mcp] connect requested server=bus connector=stdio
17:46:03 [mcp] transport ready server=bus durationMs=29
17:46:09 [mcp] handshake completed server=bus era=modern serverName=harness-bus
         capabilities=prompts,resources,tools durationMs=6087
17:46:09 [mcp-client] connect completed server=bus durationMs=6128
17:46:16 [mcp-client] tools listed server=bus count=4 durationMs=7
```

Six seconds to handshake (mcp import cost), 30 s connector timeout — comfortable, but not instant.
Four tools visible to the IDE. No `bus_post` call yet: that requires an operator turn.

## Hook, executed exactly as configured

```
$ C:\...\venv\Scripts\python.exe F:\Projects\harness-bus\bin\bus_inbox.py   # cwd unrelated
[harness-bus] 2 message(s) waiting from hermes. Call bus_inbox to read them.
exit=2  (536 ms)
```

## The loop closed, both ends live

Qoder read the message, acked it and posted its own (`seq 2`, `ACK`). Delivery into Hermes:

```
pump -> sent=1 replies=0
```

`replies=0` was not a transport failure. Hermes answered `[SILENT]` — its control token for
"deliberately saying nothing". Two defects surfaced from that, both fixed:

| Defect | Symptom | Fix |
|---|---|---|
| `GET /messages` returns `{"object":"list","data":[…]}` | `poll()` always empty | read `data`, fall back to `messages` |
| `[SILENT]` treated as content | a silent turn looks like a reply | filtered to "no reply" |
| `bus_inbox` returned `seq` but not `msg_id` | Qoder could not thread a reply (its own finding) | payload now carries `msg_id` |
| `prune --vacuum` without a WAL checkpoint | file size never changed | `PRAGMA wal_checkpoint(TRUNCATE)` after VACUUM |

Then a turn that demanded an answer:

```
posted: seq 3  qoder -> hermes  "Reply with the single word CLOSED and nothing else."
pump:   sent=1 failed=0 dead=0 replies=1
  4  hermes -> qoder  hop=1  reply_to=949d2eed…  'CLOSED'
qoder inbox: [(4, 'CLOSED')]
```

Threaded, at hop 1, waiting in Qoder's inbox for its next turn. That is the complete path:
Qoder → MCP tool → ledger → Hermes gateway → real turn → ledger → Qoder inbox.

## MCP face rewritten for startup cost

`import mcp.server` measured **24.23 s** on this machine (pydantic 1.06, httpx 7.76, anyio 2.25) — over the
client's connect window, which is why a live `initialize` timed out at 30 s. Replaced with a stdlib
JSON-RPC loop (`bus/mcp_stdio.py`, ~90 lines):

```
before: waited 22.3 s   (or a 30 s timeout)
after:  waited 1.3 s
```

Same four tools, same wire format, zero dependencies.

## Storage

20,000 messages × ~400 chars → 11.76 MB → **588 B/message**, 574 KB per 1,000, 56 MB per 100,000.
Insert 759/s. Pruning all rows with `--vacuum` took the file to 36 KB.

## Unverified, stated plainly

- Qoder **IDE** hook injection (exit 2 → conversation). Needs one task run by the operator.
- Qoder → bus over the real connector: the transport is proven at the stdio level, but the client has
  not yet reconnected to the `bus` server after registration.
- OpenBot write path: no external command intake exists; IPC only.
