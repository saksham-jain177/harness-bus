# harness-bus

A local interoperability bus for AI agent harnesses. One harness today, more by config tomorrow.

**Status (2026-12-06): working end to end on one machine, with one caveat stated.**

| Milestone | State |
|---|---|
| Ledger, cursors, router, adapters | ✅ 15 tests pass; demo runs with no harness installed |
| MCP face — `bus_post`/`bus_inbox`/`bus_status`/`bus_recent` | ✅ stdlib JSON-RPC, handshake 1.3 s, live in Qoder (reconnect 719 ms) |
| Qoder → bus → Hermes turn | ✅ seq 3 → `CLOSED` at hop 1; seq 6 `ROGER` → answer at hop 1 |
| Hermes → bus → Qoder inbox | ✅ seq 4/5/7 read by the real client |
| Threading | ✅ `reply_to` honoured both ways; `msg_id` in the inbox payload |
| Qoder hook (`Stop`, `SessionStart`) | ✅ configured, nudges without acking; **IDE stdout injection not independently confirmed** |
| OpenBot participant | ✅ read adapter over `orchestration_events` (14,873 events); write refused — no command intake exists |
| Silent turns | ✅ `[SILENT]` is never recorded as a message |

## What is running

- **`bin/hermes_mcp_serve.py`** — launches Hermes' `mcp-serve` bridge in 7–9 s (the CLI path takes 35 s and
  misses a 30 s connect timeout). Exposes 10 tools: `conversations_list`, `conversation_get`, `messages_read`,
  `attachments_fetch`, `events_poll`, `events_wait`, `messages_send`, `channels_list`,
  `permissions_list_open`, `permissions_respond`.
- **Registered with Qoder** at `~/.qoder/settings.json` → `mcpServers.hermes`. Backup of the original alongside.
- **Hermes API server** on loopback `:8377` — the injector that writes a turn into a session.

## MCP face

`bus/mcp_stdio.py` speaks MCP over stdio in ~90 lines of stdlib JSON-RPC — no SDK. Deliberate: importing
`mcp.server` costs **22–24 s** on this machine (pydantic 1 s, httpx 7.8 s, anyio 2.3 s), which blew the
client's connect timeout. The hand-rolled server handshakes in **1.3 s** and has no dependencies at all.

Register it in any MCP client:

```json
{"mcpServers": {"bus": {
  "command": "<python>",
  "args": ["F:/Projects/harness-bus/bin/bus_mcp.py"],
  "env": {"BUS_DB": "F:/Projects/harness-bus/bus.db", "BUS_PARTICIPANT": "qoder"}
}}}
```

## Docs

| File | Contents |
|---|---|
| `docs/RESEARCH-2026-12-04.md` | Landscape: 15 projects measured, standards map, initial recommendation |
| `docs/VALIDATION-2026-12-04.md` | Second pass: what was wrong in pass 1, Qoder runtime topology, Hermes A2A source reading |
| `docs/ADAPTER-CONTRACT.md` | The appendable design: participant blocks, 4-method adapter, 7 transports, single-user scope |
| `docs/HOW-IT-WORKS.md` | The real message flow, and why ACP / Buzz / Telegram are not it |

## Run it

No harness, no network, no model required — the demo uses in-memory adapters:

```bash
python -m bus.cli --db .demo.db demo
python -m bus.cli --db .demo.db status
python -m bus.cli --db .demo.db recent
```

```
 1   hermes -> qoder    hop=0 give me the failing test name
 2    qoder -> hermes   hop=1 test_token_refresh
```

Tests:

```bash
python -m pytest tests -q      # 10 passed
```

What the suite proves, in order: idempotent append, unknown-sender refusal, recipient-scoped
inbox ordering, cursor advance on delivery, offline message delivered exactly once, three-strike
dead-lettering, reply recording with hop+1, hop cap stopping a ping-pong loop, broadcast fan-out,
and TTL expiry.

## Storage

Measured, not estimated: 20,000 messages of ~400 characters → **11.76 MB**, i.e. **588 bytes per
message**, 574 KB per 1,000, **56 MB per 100,000**. Insert rate 759/s single-row on WAL.

Growth is linear and boring, which is the point: a year of heavy use is a few hundred MB, and
`prune` is the answer when it isn't.

```bash
python -m bus.cli --db bus.db prune --days 30 --vacuum
python -m bus.cli --db bus.db status
```

Prune deletes **delivered and dead** messages older than N days and never touches pending ones.
`--vacuum` reclaims the pages *and* runs a WAL checkpoint — without the checkpoint the file keeps its
old size until the last connection closes, which makes a successful prune look like a no-op.
Removing all 20,000 rows took the file from 11.76 MB to 36 KB.

## Principles

1. **Transport families, not vendor pairs.** N harnesses cost N configs, not N×N integrations.
2. **No UI, no planner, no shared memory.** Each harness renders its own room; the ledger is the record.
3. **Advisory hooks with hard caps.** 2.5 s timeout, 3 rejections per prompt — borrowed from Buzz; a hook must
   never hang an agent.
4. **Explicit degradation.** `wake: inject | boundary | poll`. A boundary participant queues until its next
   turn; the bus never pretends that is instant.
5. **Honest boundaries.** A harness with no inbound, no readable store and no MCP cannot join.

## Configuring the Hermes adapter

```bash
export HERMES_API_URL=http://127.0.0.1:8377
export HERMES_API_KEY=...            # the gateway's bearer token
export HERMES_SESSION=<session id>   # a session titled "Bot Chat" is a good target
export HERMES_ENV=...                # optional; where live_hermes.py finds the key
```

`bin/hermes_mcp_serve.py` takes `HERMES_HOME`, `HERMES_ROOT` and `HERMES_MCP_PLUGIN`; nothing is
hardcoded to one machine.

## Review handoff

Ask another harness to review a commit the way a hosted reviewer would, without pasting a diff:

```bash
python bin/review.py --repo . --to qoder --room review
# seq 13  msg_id 081fe4ad…  -> qoder  room review
```

The message carries the commit metadata, diffstat, numstat and the changed file list — not the patch.
The reviewer reads the code at that SHA with its own tools, then answers over the bus with `reply_to`
set to the request's `msg_id`, citing `file:line` and grading each finding. The body tells it to say
"clean" rather than invent findings.

`python bin/review.py --repo . --install-hook` writes a `.git/hooks/pre-push` that posts a request for
`HEAD` on every push. It refuses to overwrite a hook it did not write.

## License and security

Apache-2.0. [`SECURITY.md`](SECURITY.md) states the threat model in one page: single user, loopback,
`sender` is a claim and not an identity, and everything the bus delivers is untrusted input to the
model that reads it.
