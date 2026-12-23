# Adapter contract — how a harness joins the bus

**Date:** 2026-12-06. Design only; nothing here is implemented.
**Claim it must support:** adding a harness is config + one adapter module, never a new pairwise integration.

---

## 0. Single-user scope (the actual target)

One human, one machine, loopback only. That deletes most of an interoperability framework:

**Kept from Buzz — three ideas, nothing else:**
1. Append-only log + monotonic cursor → dedupe and replay for free (`seen(seq)`).
2. Hook sovereignty caps → 2.5 s timeout, 3 rejections per prompt, advisory only. A hook must never hang an agent.
3. `unknown ≠ offline` → never route on a fabricated healthy read.

**Dropped, because N=1:** per-agent keypairs and signed envelopes, persona/identity resolution, presence
federation, relay, Postgres authority, quotas, APNs, replay-burn tables, multi-tenant conformance, NIP
adapters, admin surfaces. Local trust is one shared token on a loopback bind.

**Consequences, stated so they are not surprises:**
- `from` is a configured participant id, not a cryptographic identity. Anyone who can write the config can
  impersonate a participant. Acceptable on one machine; keys come back the day a second person or host joins.
- One room by default. Multiple rooms are a config list, not a feature.
- No UI, no planner, no shared memory (unchanged).

**v0 size target:** ~350 lines of Python plus one adapter file per new transport. Schema is three tables:
`messages(seq, msg_id, room, sender, author, ts, reply_to, body, state)`,
`participants(id, transport, wake, config_json)`, `cursors(participant_id, seq)`.

---

## 1. The only thing the core knows

The core knows **participants** and **messages**. It never learns a vendor name, a model, or a CLI flag.

```toml
# harness-bus.toml
[room]
id = "hermes-qoder"
ledger = "F:/Projects/harness-bus/rooms/hermes-qoder.jsonl"
hop_cap = 6            # max agent turns per conversation before the bus stops routing
ttl_hours = 72         # undelivered messages expire to dead-letter

[[participant]]
id = "hermes"
transport = "a2a"                  # or: mcp, acp, hook, api, file
endpoint = "http://127.0.0.1:9900"
token_env = "A2A_PEER_TOKEN"
wake = "inject"                    # can be woken cold
author = "hermes"

[[participant]]
id = "qoder"
transport = "mcp"
endpoint = "stdio"                 # stdio MCP server, spawned by the client
session_key = "agent:main:local:dm:local-…"
wake = "boundary"                  # only at task start/stop
author = "qoder"

[[participant]]
id = "openbot"
transport = "file"
endpoint = "%APPDATA%/OpenBot/openbot.db"   # expand from env; never a literal home path
wake = "poll"
poll_ms = 2000
author = "openbot"
```

Adding a harness = adding one `[[participant]]` block and, if no adapter exists for its transport, one module implementing the four methods below.

---

## 2. Adapter interface (four methods, nothing else)

```python
class Adapter(Protocol):
    id: str
    wake: Literal["inject", "boundary", "poll"]   # capability declaration, not a promise

    def send(self, msg: Envelope) -> Receipt: ...        # deliver into the harness
    def poll(self, since_cursor: int) -> list[Envelope]  # what the harness said since cursor
    def health(self) -> Health: ...                      # reachable, authed, session present
    def describe(self) -> ParticipantCard: ...           # name, transport, capabilities, wake mode
```

`Envelope` is fixed and carries `msg_id`, `room_id`, `from`, `to`, `author`, `ts`, `reply_to`, `parts`, `hop`.

Anything a harness-specific adapter needs beyond this lives inside the adapter and never leaks into the core.

---

## 3. Transport families, not vendors

| Transport | Adapter covers | Adding a new harness costs |
|---|---|---|
| `a2a` | anything serving an Agent Card (Hermes, hybro agents, future) | config only |
| `mcp` | any MCP client harness (Qoder IDE, Claude Code, Codex, Cursor) | config only |
| `acp` | any ACP agent on this machine (Qoder CLI, Gemini CLI, 25+ acpx profiles) | config only |
| `api` | harness with an HTTP control plane (Hermes :8377, DSH :59187) | config only |
| `hook` | harness whose only inbound is lifecycle hooks (Qoder IDE wake) | one 30-line hook script |
| `file` | harness with a readable store but no interface (OpenBot) | one ~80-line poller |
| `event-log` | harness with an append-only event table + monotonic sequence (OpenBot: `orchestration_events`, 14.8k rows, `sequence`, `orchestration_command_receipts`) | one ~40-line cursor adapter — `poll(since_cursor)` maps directly |

**Hook guardrails, borrowed from Buzz's `MCP_DRIVEN_HOOKS`:** hooks are advisory, not authoritative.
Per-hook timeout **≤2.5 s**, treated as "no objection" on expiry (kill the hook only after two
consecutive timeouts); rejection budget **3 per prompt** before the bus stops delivering. A buggy hook
must never be able to trap an agent.

**Presence semantics, also borrowed:** `unknown ≠ offline`. A failed or disconnected read is `unknown`,
never a fabricated empty snapshot — otherwise the bus routes to a peer it merely cannot see.

Seven families. A harness that fits none of them (no inbound, no readable state, no MCP) cannot join — that is the honest boundary.

---

## 4. Worked example: Hermes × Qoder × OpenBot

Hermes and Qoder already run on the `a2a` + `mcp` rows. Adding OpenBot:

1. One `[[participant]]` block (above).
2. `adapters/file_openbot.py` — read `openbot.db` messages table with a cursor, map its message id to `msg_id`, write new envelopes back into its assistant-input row. ~80 lines, no core change.
3. Restart. The room now has three participants, `hermes × qoder` and `hermes × openbot` and `qoder × openbot` all route through the same ledger.

No new pairwise code paths exist at any point. That is the whole test of the design: **the number of integrations grows as N + transports, not N × (N−1).**

---

## 5. Delivery, honestly

`wake` declares what the harness can do, and the bus degrades explicitly rather than pretending:

| wake | Meaning | Latency | Route policy |
|---|---|---|---|
| `inject` | bus can start a turn cold | seconds | route immediately |
| `boundary` | delivered at the harness's next task start/stop | minutes–hours | queue; deliver on hook poll; expire by TTL |
| `poll` | adapter reads the store on a timer | ≤ poll_ms | route immediately |

A message to a `boundary` participant is **queued, never dropped**, and the sender sees `state: pending` until a receipt arrives. That is what makes it async rather than lossy.

---

## 6. What deliberately does not exist

- **No bus UI.** The room is rendered by the harnesses themselves: a Hermes Bot Chat, a Qoder conversation, an OpenBot thread. Building a seventh chat window duplicates what the participants already do and adds nothing to the contract.
- **No planner.** The bus routes messages; it does not decide who should work. Planning belongs to whichever agent the user is talking to.
- **No shared memory.** Participants keep their own context. The ledger holds messages, not model state; continuity is a digest on handoff, never a merged context.
- **No per-vendor core branches.** If adding a harness requires touching `core/`, the transport split is wrong and should be fixed there, not special-cased.

---

## 7. Acceptance test for "appendable"

The claim is only true if this can be demonstrated inside one hour:

1. Add a third participant by config alone (Hermes or Claude Code — both `mcp`/`a2a`).
2. Send a message from Qoder; confirm it reaches both Hermes and the new participant under one `room_id`.
3. Kill one participant mid-conversation; confirm messages queue, then arrive on restart once
   (at-least-once, deduped by `msg_id`).
4. Diff the core: zero lines changed.
