# Where this goes

A plan, not a promise. Written 2026-12-07 after S called out four weak claims. Every factual sentence
here has a source at the bottom.

## 0. What I got wrong

| I said | Reality |
|---|---|
| "Buzz is hosted, so your data leaves the machine" | Buzz is open source (`block/buzz`, Apache-2.0, self-hostable). Its reference self-host stack is a Tailscale-only relay with Postgres, Redis and MinIO. S ran exactly that on a VPS for a team. The bus is smaller, not freer. |
| "Harnesses are silos; they can't see each other" | They can, and cheaply. Claude Code keeps JSONL transcripts in `~/.claude/projects/`; Codex keeps `rollout-*.jsonl` under `~/.codex/sessions/`. Any agent with filesystem access can read another's history when prompted. |

So the old pitch is dead. Here is what actually survives.

## 1. The claim that holds

Reading a transcript is not the same as being handed a message. A transcript read costs you:

- **context** — you load the whole history to find one decision;
- **format coupling** — a JSONL schema per harness, which changes;
- **no addressing** — nothing says "this is for you, and this is the reply to that";
- **no delivery semantics** — a file written while the reader is mid-turn is just a longer file;
- **no provenance** — no record of who asked, who answered, in reply to what.

The bus is not the eyes. It is the **mailbox with an index**: addressed, threaded, replayable, and cheap
because a message carries a decision, not a session. That is the defensible sentence:

> Other agents can read your logs. This one gets a letter — addressed, threaded, replayed on demand,
> and it costs a sentence instead of a transcript.

## 2. Generalising past "harness XYZ" — the OpenAI shim

The excuse I gave was "write an adapter per harness". The general answer already exists in the wild:
**OpenHands agent-server exposes `/v1/chat/completions` where the "model" is a full agent.** A request
runs the agent's whole tool loop and returns the final text in OpenAI shape. Conversation continuity
rides in a response header.

Do the same here:

```
bus/gateway.py     one process, two routes
  GET  /v1/models            participants as models: agent/qoder, agent/atlas, ...
  POST /v1/chat/completions  append a message, wait for the reply, return it as a completion
```

Any harness with a "custom base URL" field — which is now most of them — can address another harness
**without an adapter existing yet**. That is the honest answer to "why isn't XYZ supported": if it can
call an OpenAI-compatible endpoint, it is supported on day zero; if it can't, it needs ~80 lines.

State the limits instead of hiding them: the call blocks for a whole turn, streaming is one chunk at
the end, and the caller cannot see the callee's tool calls.

Two integration paths, not one:

| Path | For | Cost |
|---|---|---|
| MCP stdio (exists) | harnesses that expose tools but not model routing | 4 tools, no change to the harness |
| OpenAI shim (new) | harnesses that accept a custom base URL | one process, zero per-harness code |

## 3. A decision layer, and why it belongs here

Cloudflare released **Clef** (Apache-2.0 weights, 209 ms median, Clef-flash 38.8 ms) and Google shipped
**Gemini Decision 1** with a Decisions API. These models do not write prose: you give them a state and a
set of typed questions, they return a probability per allowed answer. Typesafe's Jev is the same family.

A bus has exactly one decision to make per message, and it is currently made by a human typing `--to`:

```
decision: route      which participant handles this, or hold
decision: kind       request | status | review | escalate
decision: escalate   does this wake S on Telegram, or wait
```

Store the answer on the envelope (`decision: {question, chosen, p}`) so it is auditable, and fall back
to explicit addressing when no decision model is configured. This is the one place a model belongs in
this repo: a 40 ms typed answer in the *router*, never free-form text in the *ledger*. It also gives the
project a second leg that is not "another chat app".

## 4. What the Python actually does

Answering the blunt question: no, it does not save tokens today, and it is not a plugin.

| File | Job | Not its job |
|---|---|---|
| `bus/store.py` | append, cursors, retry, dead-letter, prune | transport |
| `bus/router.py` | pending → adapter → record reply | decide who should answer |
| `bus/mcp_stdio.py` | four tools over stdio, stdlib only | speak to a harness directly |
| `bus/adapters/*` | one harness each: HTTP inject, SQLite cursor | hold state |
| `bin/pump.py` | turn ledger rows into real turns | choose policy |
| `bin/review.py` | commit metadata → review request | read the diff |

The token argument is real but **unmeasured**, so treat it as a hypothesis: a handoff as a 200-token
message versus a 20k-token transcript read. Plan §7 measures it before any README claims it.

## 5. Architecture, revised

Not bigger. Smaller:

```
core        ledger + cursors + idempotency          unchanged
entry       MCP stdio | OpenAI shim | CLI           two new surfaces, one process
adapters    only for harnesses with neither         Hermes inject, OpenBot event-log
decision    optional, routing only                  Clef / Jev / Decision 1, or none
```

The gateway and the decision layer **reduce** the adapter count, which is the opposite of overengineering.

## 6. Options

| | Scope | Effort | Risk |
|---|---|---|---|
| A | Ship as is; add the OpenAI shim | ~2 days | low — precedent exists (OpenHands) |
| B | A + decision-based routing with Clef-flash | ~4–5 days | medium — needs an account/key, and a fallback path |
| C | Multi-user, hosted, signed envelopes, ACLs | weeks | high — different product; `SECURITY.md` already says why |

Recommendation: **A now, B as the differentiator, C never in this repo.**

## 7. Measure before claiming

1. Tokens per handoff: same task, transcript-read vs bus message. Report both numbers.
2. Routing accuracy: Clef-flash vs explicit `--to`, on 20 real messages from the existing ledger.
3. Gateway latency: p50/p95 for a full agent turn, stated as slow and blocking.

## Sources

- `block/buzz` — Apache-2.0, self-hostable: github.com/block/buzz
- Self-host reference stack (Tailscale + relay + Postgres/Redis/MinIO): github.com/ciram-co/selfhost-buzz
- Claude Code transcripts: `~/.claude/projects/*.jsonl`; Codex: `~/.codex/sessions/**/rollout-*.jsonl`
- Agent-as-model precedent: docs.openhands.dev/sdk/guides/agent-server/openai-gateway
- Clef: developers.cloudflare.com/changelog/post/2026-10-01-clef-workers-ai (209 ms / 38.8 ms, Apache-2.0 weights)
- Jev: typesafe.ai — decision models, typed outputs
- Gemini Decision 1 / Decisions API, Nov 2026
