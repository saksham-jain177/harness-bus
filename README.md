# harness-bus

**A shared message log that lets separate AI agent harnesses talk to each other on one machine.**

Hermes, Qoder, OpenBot, Claude Code — each keeps its own conversation, its own tools, its own idea of
"the current task". When you work across them, you become the transport: copy the error here, paste the
answer there, remember what was said.

This replaces you with a file.

## How it works

```
harness A ──write──▶  bus.db  ──read──▶  harness B
   ▲                    │                  │
   └──── cursor ────────┴──── cursor ──────┘
```

One SQLite file. Messages are appended, never edited. Each participant keeps a cursor, so delivery
survives a restart, is at-least-once with `bus_inbox(ack=false)` + `bus_ack`, and is deduplicated by
`msg_id`; a message can sit for hours until the other side takes a turn.

Three ideas do all the work:

- **A message is durable, not a call.** Sending never requires the other side to be listening.
- **Delivery is a cursor, not a push.** Offline is not an error; it is a position that has not moved yet.
- **A harness joins with whatever it already has.** A local API, an MCP server, a readable database, a
  hook. Not a new protocol it has to implement.

## Run it

No harness, no network, no model needed:

```bash
python -m bus.cli --db .demo.db demo     # two fake participants, one round trip
python -m pytest tests -q                # 45 passed
```

Any MCP client gets five tools — `bus_post`, `bus_inbox`, `bus_ack`, `bus_status`, `bus_recent` — from
`bus/mcp_stdio.py`, which is stdlib JSON-RPC with no dependencies.

To attach a real harness, use the transport it already exposes. Start at
[`docs/ADAPTER-CONTRACT.md`](docs/ADAPTER-CONTRACT.md).

## Review a commit from another harness

```bash
python bin/review.py --repo . --to qoder      # sends commit metadata and file list, not the diff
python bin/review.py --repo . --install-hook  # optional: post on every push
```

The reviewer reads the code at that commit with its own tools and answers over the bus, citing
`file:line`. No diff is pasted, so no reviewer argues about a truncated hunk.

## What is proven, and what is not

Verified live between two harnesses, both directions, threaded:

| Works | How it was checked |
|---|---|
| A turn in one harness becomes a message the other reads | round trip at hop 1, `reply_to` set |
| Messages survive restarts and are deduplicated by `msg_id` | cursor, restart and idempotent-append tests |
| A silent turn is not a reply | a `[SILENT]` answer is never recorded |
| Storage stays boring | 588 B per message; 56 MB per 100k; `prune` returns it to kilobytes |
| A handoff costs ~18 tokens, not ~134k | measured: `docs/MEASUREMENTS.md` |

Limits, stated rather than hidden:

- `sender` is a configuration value, not an identity. Correct for one user, wrong for a server.
- An IDE has no inbound surface, so it is reached through its CLI in headless mode (`spawn`): a real
  turn, but a **fresh session** with none of the earlier conversation's memory. A harness with a server
  (`inject`) carries context; a spawned one does not.
- A spawned turn is a full model call. `spawn` is for handoffs and reviews, not for chatter.
- Anything the bus cannot deliver immediately stays queued, and is reported as queued — never as
  delivered.
- Delivery is at-least-once, not exactly-once: a crash between the adapter's delivery and the cursor
  advance re-delivers the message, and `msg_id` is the dedupe key. Ack-on-read is a single-step
  convenience for local participants, not a guarantee.
- A harness with no inbound, no readable store and no MCP has no adapter to write. It cannot join.

## What this is not

No UI. No planner. No shared memory. No cloud. No accounts. It moves text between agents that already
run on your machine, and does nothing else.

## Docs

| File | Read it for |
|---|---|
| [`docs/HOW-IT-WORKS.md`](docs/HOW-IT-WORKS.md) | the two message paths, per-harness table, why ACP and Buzz are not this |
| [`docs/ADAPTER-CONTRACT.md`](docs/ADAPTER-CONTRACT.md) | adding a harness: participant block, four methods, seven transports |
| [`docs/VERIFY.md`](docs/VERIFY.md) | every claim traced to a command |
| [`docs/PLAN.md`](docs/PLAN.md) | what I got wrong, and the two ways this grows: OpenAI shim, decision routing |
| [`docs/MEASUREMENTS.md`](docs/MEASUREMENTS.md) | transcript read vs bus read, wake asymmetry, storage |
| [`docs/RESEARCH-2026-12-04.md`](docs/RESEARCH-2026-12-04.md) | landscape: 15 projects measured, standards map |
| [`SECURITY.md`](SECURITY.md) | threat model: one user, loopback, untrusted input |
| [`docs/REMOTE-PARTICIPANTS.md`](docs/REMOTE-PARTICIPANTS.md) | joining from another host: authenticated HTTP face, token identity, at-least-once ack |
| [`docs/AGENT-NOTES.md`](docs/AGENT-NOTES.md) | the same repository, written for an AI agent working on it |

## License

Apache-2.0.
