# How messages actually move

**Date:** 2026-12-06. Status: Hermes↔Qoder read+write verified; the queue is not built.

---

## 0. Three protocols, often confused

| Protocol | What it is | Who it is for | Used here? |
|---|---|---|---|
| **A2A** (Agent2Agent) | HTTP/JSON-RPC task protocol: Agent Cards, `contextId`, task lifecycle, push | agents that *can* be servers | **yes** — routing layer, Hermes is native |
| **MCP** (Model Context Protocol) | a client asks a server for tools, resources, prompts | any harness that is an MCP **client** | **yes** — Qoder, Claude Code, Codex all are |
| **ACP** (Agent Client Protocol, Zed) | JSON-RPC over stdio; a *host* spawns an agent CLI and drives it | editors / orchestrators driving a local agent process | **only if `qodercli` is installed** — it is not |
| **Buzz/Nostr** | signed events, kinds, relay, cursors | Buzz's own hosted product | **no** — but its event-log and hook ideas are borrowed |

**Buzz is not ACP.** Its agent talks to a relay over Nostr events and calls MCP tools at lifecycle points
(`_Stop`, `_PostCompact`). The transferable part is the *shape* — append-only log + monotonic cursor + hooks
with a hard timeout — not the protocol.

**ACP cannot reach the Qoder IDE.** ACP is a host→agent relationship: someone spawns the agent. The IDE is a
GUI app with no stdio surface, and nothing inside it acts as an ACP client. ACP is the right choice only for
`qodercli`, and only once it is installed.

---

## 1. The actual path, Qoder → Hermes

```
Qoder agent, inside its own turn
  └─ MCP tools/call  bus_post(room, text)
        │  stdio, same process tree
        ▼
     bus (SQLite, loopback)
        │  append → messages(seq, msg_id, room, sender, body, state=pending)
        │  router: one participant matches → deliver
        ▼
     Hermes injector  POST http://127.0.0.1:8377/api/sessions/{id}/chat
        │  {"message": ...}  → real Hermes turn, real tools, real memory
        ▼
     Hermes reply → delivery_id, message id
        │
        └─ bus marks delivered, appends the reply under the same room
```

Measured: MCP call 270 ms warm, injector turn seconds, bus write <10 ms.

## 2. Hermes → Qoder

```
Hermes turn  →  bus_post(room, text)  [or the API/MCP face]
     │
     ▼
bus: message queued for participant `qoder`, state=pending
     │
     ├─ if a Qoder task is open: hook (`Stop` / `SessionStart` / `UserPromptSubmit`)
     │     runs bus_inbox.py → prints pending → exit 2 → message surfaces in that task
     │
     └─ if Qoder is closed: message sits in the ledger until the next task starts.
           No process can wake an IDE session. This is the one hard limit.
```

That is the honest version of "async": **store-and-forward with delivery at the next turn boundary**, not push.

## 3. Any future harness

Same ledger, one adapter. The transport table decides the cost:

| Harness | Transport | Inbound mechanism | Write mechanism |
|---|---|---|---|
| Hermes | `a2a` + `api` | A2A server, or injector :8377 | A2A client / MCP |
| Qoder IDE | `mcp` + `hook` | hooks at boundaries; MCP inbox tool | MCP tool |
| Qoder CLI (when installed) | `acp` | native hooks (`asyncRewake`, exit 2) | ACP session or `-p` |
| Qoder **Bot** (cloud supervisor) | `delegate` | delegation onto this authorized device lands as a normal Qoder session, which already carries the `bus` connector | not via the bus — the bot delegates, the local session posts |
| Claude Code | `mcp` | hooks | MCP tool |
| Codex | `mcp` | hooks / app-server | MCP tool |
| OpenBot | `event-log` | none (read-only today) | unresolved — no external command intake found |
| DeepSeek Harness | `api` | local HTTP :59187 | same |

Adding a harness never touches the core: one participant block, plus an adapter only when its transport is new.

---

## 5. Qoder Bot (QBot) — cloud supervisor, not a bus peer

Announced 2026-12-03: a 24/7 cloud "AI team" — multiple bots, bot-to-bot handoff, delegation to an
authorized device, scheduled follow-ups, per-account memory. Enterprise accounts have it off by default;
there is a limited free trial.

Evidence from the installed build (0.6.2), not from the marketing page:

```
QBOT_API_BASE_PATH="/api/v1/qbot"
QBOT_VM_STREAM_DIAGNOSTIC_PATH=`${QBOT_API_BASE_PATH}/events/stream?view=app`
QBOT_VM_ITEMS_DIAGNOSTIC_PATH=`${QBOT_API_BASE_PATH}/vm/items`
get apiBasePath(){return this.config==="openapi"?$2:"/api/v1/bot"   // hosts: openapi.qoder.sh
qbotSend · qbotRead · qbot.watchUnread · qbot.watchConversation
```

Three consequences, in order of importance:

1. **A cloud bot cannot see a loopback ledger.** Registering it as a participant would be fiction. It is a
   supervisor, not a peer.
2. **Delegation is the hop that already works.** QBot hands a task to this authorized device; that task is an
   ordinary Qoder session, and ordinary Qoder sessions already carry the `bus` MCP connector. Cloud → local →
   bus → Hermes, with no new code in the bus.
3. **The REST surface exists but is credential-shaped.** `/api/v1/qbot` over SSE, reachable only with the
   signed-in account's token, enterprise-gated. Scripting it means holding that token — a decision about
   credentials, not about architecture. Not done without an explicit instruction.

Also worth using: Qoder's developer surface ships *"Package an MCP Server as a Plugin"* and a connector
spec. That is the sanctioned way to distribute this adapter — an installable plugin beats a hand-edited
`settings.json` entry, and it is the shape a public registry would take.

## 6. Storage and retention

One SQLite file, WAL, three tables. Real numbers from this machine: 588 bytes per message,
574 KB per 1,000, 56 MB per 100,000. Insert rate 759/s single-row.

`prune(days)` deletes delivered/dead rows past the window; pending is never touched — an undelivered
message is the one thing the ledger exists to protect. `--vacuum` reclaims pages and truncates the
WAL, which is required for the file to actually shrink.

Retention policy that fits one user: 30 days delivered, forever pending, no compaction schedule
until the file passes a few hundred MB.

## 7. Where the "bus" is not

- Not Telegram. Telegram is a notification target for the human (job finished, approval needed). It has no
  cursor, no ack, no replay, and retains your agent traffic in a third party.
- Not a chat UI. Each harness renders its own room; the ledger is the record.
- Not a planner. The bus routes; the agent you are talking to plans.
