# Notes for an AI agent working on this repo

Humans want `README.md`. This file is the machine-facing view: commands, invariants, layout.

## What this is

An append-only SQLite message log plus per-participant cursors, so two agent harnesses on one machine
can hand work to each other without a human copying text between windows. No server, no network, no
model in the delivery path.

## Commands

```bash
python -m pytest tests -q                 # 45 tests, hermetic, no network
python -m bus.cli --db .demo.db demo      # two in-memory participants, one round trip
python -m bus.cli --db .demo.db status    # counts + participants
python -m bus.cli --db .demo.db recent --limit 5
python -m bus.cli --db bus.db prune --days 30 --vacuum
python bin/review.py --repo . --to <participant>
```

`python -m bus.cli` and `bin/*.py` must run with no third-party packages installed. A change that needs
a dependency does not belong in the core.

## Invariants — do not break these

1. `msg_id` is the idempotency key. Appending the same envelope twice is a no-op that returns
   `duplicate: true`; never "fix" that by always inserting.
2. Delivery advances a cursor. A message survives restarts and is not lost while nobody is listening.
   The contract is at-least-once: a crash between delivery and the cursor advance re-delivers, and
   `msg_id` is the dedupe key the receiving harness must honour. `bus_inbox` acks on read by default;
   `bus_inbox(ack=false)` + `bus_ack` is the explicit at-least-once path.
3. Rows are not deleted on failure. Three failed attempts move a message to `dead`; `prune` removes only
   delivered or dead rows older than the cutoff, never pending ones.
4. `hop` increments on every reply, and a cap stops ping-pong loops.
5. A `[SILENT]` answer is not a reply. Both the adapter and the router refuse to record it.
6. The ledger is the source of truth. Adapters are replaceable and hold no state of their own.

## Layout

```
bus/store.py        ledger, cursors, retry/dead-letter, prune   <- the deterministic core
bus/router.py       pump: take pending, hand to an adapter, record the reply
bus/models.py       Envelope + Receipt dataclasses
bus/tools.py        the five MCP tools
bus/mcp_stdio.py    stdlib JSON-RPC MCP server (no SDK: importing it costs ~24 s)
bus/http_face.py    authenticated HTTP/MCP face for remote participants (loopback bind)
bus/adapters/       one module per harness; each declares wake mode and capabilities
bin/                entry points: MCP launcher, pump, review handoff, live Hermes run
tests/              hermetic; a real HTTP stub and a real sqlite fixture, no live harness
```

## Adding a harness

Follow `docs/ADAPTER-CONTRACT.md`. An adapter implements `send`, `poll`, `health`, `describe` and
declares `wake: inject | boundary | poll`. If the harness has no inbound, no readable store and no MCP,
return an undelivered receipt and say so. Never fake delivery.

## Style

Short functions, stdlib first, no cleverness in the delivery path, and tests that assert the failure mode
(duplicate, unknown sender, offline, dead letter) rather than only the happy path. Every claim in the
README maps to a command in `docs/VERIFY.md`.
