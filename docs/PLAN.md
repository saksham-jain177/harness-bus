# Where this goes

A plan, not a promise. Written 2026-12-07, revised the same day after an adversarial review over the bus
(ledger seq 16). Where the review found an overclaim, the claim is cut, not defended.

## 0. What I got wrong

| I said | Reality |
|---|---|
| "Buzz is hosted, so your data leaves the machine" | `block/buzz` is Apache-2.0 and self-hostable. A community stack (`ciram-co/selfhost-buzz`, MIT) runs it as a **Tailscale-only relay** with Postgres, Redis and MinIO. The bus is smaller, not freer. |
| "Harnesses are silos; they can't see each other" | They can. Claude Code keeps JSONL under `~/.claude/projects/<project>/<session>.jsonl` (~30-day retention); Codex keeps `rollout-*.jsonl` under `~/.codex/sessions/YYYY/MM/DD/`. |

## 1. The claim that holds

Reading transcripts is real, and so is `grep`. The delta is not "files cannot be searched" — it is:

- **structured addressing** — a message names a recipient and a thread; a file names a directory;
- **managed delivery** — a cursor that advances after delivery, survives a restart, dedupes on `msg_id`;
- **provenance** — who asked, who answered, in reply to what, at which hop;
- **a wake contract** — `inject | boundary | poll` declared per participant, so nobody pretends an IDE
  was interrupted.

That is the sentence that survives an interviewer who has grepped a JSONL:

> Other agents can read your logs. This one gets a letter: addressed, threaded, deduped by `msg_id`,
> and replayed on demand — with a queue position that survives a restart.

**The cost claim is a hypothesis, not a fact.** A handoff may cost less than a cold transcript read, but
`grep` is one tool call. §7 measures cold read, grep and bus read like-for-like before any README says
"cheaper".

## 2. Generalising past "harness XYZ" — the OpenAI shim

Precedent, verified: OpenHands agent-server exposes `/v1/chat/completions` **and** `/v1/responses` and
supports SSE, where the "model" runs a full agent loop and returns final text in OpenAI shape.

That makes the shim plausible, not solved. A harness with a custom base-URL field is **not supported on
day zero** — it is supported once these are answered:

| Failure mode | What it means |
|---|---|
| Timeouts | A full agent turn is minutes; client connect and validation probes are seconds. A blocking endpoint gets rejected or retried before the turn ends. |
| Continuity | OpenHands works because the client echoes `X-OpenHands-ServerConversation-ID`. Generic clients discard response headers, so turn 2 starts fresh. |
| Payload fields | Callers send `tools`, `tool_choice`, `response_format`, images. An agent-as-model can neither honour nor honestly ignore them. |
| Validation | Clients probe model IDs and capabilities. `agent/qoder` may fail a name check; some clients only speak `/v1/responses`. |
| Recursion | A to B to A livelock. The ledger has a hop cap; the gateway must enforce it too. |
| Auth | Exposing HTTP means loopback binding, a per-participant bearer, and a rule for several model names under one key. |

No SSE unless it is implemented — so the honest line is **"clients with hard timeouts cannot use the
shim"**, not a neutral limitation. Effort is not 2 days until the matrix exists: which harnesses on this
machine accept a base URL, and what each one validates.

Three integration paths, named for this machine:

| Path | Today's users | Cost |
|---|---|---|
| MCP stdio (exists) | Qoder; any client that loads MCP servers | four tools, no change to the harness |
| OpenAI shim (new) | harnesses that accept a custom base URL and tolerate a blocking turn | one process, zero per-harness code |
| Adapters (exists) | Hermes (HTTP inject), OpenBot (SQLite cursor) — no MCP, no model routing | ~80 lines each |

## 3. Routing is not part of the core

A router inside this repo would contradict the README's "no planner". So:

- **core stays dumb** — ledger, cursors, idempotency, retry, dead-letter, prune;
- **routing is a separate opt-in process** that only *writes a suggestion* onto the envelope
  (`route: {to, p}`); it never delivers and never pages anyone;
- **delivery stays explicit** — `--to` is the default and the fallback when no router runs.

If a decision model is used, it is Clef-flash on Workers AI (**38.8 ms median, hosted**; self-hosted
weights will not be that fast) or Jev, returning a probability over typed answers. Two fields, not one
enum: `kind: request | status | review` is the payload class, `notify: hold | page` is policy. Mixing
them would break the envelope.

This does not reduce the adapter count — adapters are transports, routing chooses a recipient. It removes
a *manual reader* from the loop, as a fallback for messages that have no explicit recipient.

## 4. Trust is the attack surface

The first interview hit is trust, not features:

- **Identity is configuration.** A can write as B, and the shim adds a network listener that makes it
  worse. For now: loopback only, a per-participant bearer, hop and depth caps, and the sentence "this
  deliberately extends trust — that is the product, and `SECURITY.md` says so".
- **A delivered message is instructions, not data.** A poisoned line in A becomes a directive for a
  tool-using B. The control is the receiving harness's approvals; the bus never auto-executes delivered
  text, and says so out loud.
- **Crash semantics.** The contract is at-least-once with `msg_id` dedupe, not exactly-once: the
  cursor advances only after the adapter reports delivery, so a crash re-delivers and the receiving
  harness must treat `msg_id` as its idempotency key. True exactly-once would need append, cursor and
  adapter record to agree after a death mid-turn. The gateway needs the same retry and idempotency
  contract, plus request IDs and a defined meaning for 5xx.
- **Where the standards sit.** MCP is tools, A2A is task handoff between HTTP agents, ACP is a host
  spawning an agent CLI, Buzz is a Nostr relay with hook tools. This repo is a local durable ledger; the
  comparison lives in `docs/HOW-IT-WORKS.md` and belongs one click from the README.

## 5. What the Python actually does

No, it does not save tokens today, and it is not a plugin.

| File | Job | Not its job |
|---|---|---|
| `bus/store.py` | append, cursors, retry, dead-letter, prune | transport |
| `bus/router.py` | pending to adapter to record reply | decide who should answer |
| `bus/mcp_stdio.py` | four tools over stdio, stdlib only | speak to a harness directly |
| `bus/adapters/*` | one harness each: HTTP inject, SQLite cursor | hold state |
| `bin/pump.py` | turn ledger rows into real turns | choose policy |
| `bin/review.py` | commit metadata to review request | read the diff |

## 6. Options

| | Scope | Effort | Risk |
|---|---|---|---|
| A | Ship as is; measure the four numbers in §7 | ~1 day | low — no new surface |
| B | A plus the OpenAI shim, with the failure matrix answered | ~3–4 days | medium — timeouts and continuity are real work |
| C | B plus an opt-in router process (Clef-flash / Jev), suggestion only | +2 days | medium — a key, a fallback, a schema change |
| D | Multi-user, signed envelopes, ACLs, hosted | weeks | out of scope; `SECURITY.md` argues why |

Recommendation: **A, then B. C only if measurement shows routing is the actual bottleneck. D never here.**

## 7. Measure before claiming

1. **Handoff cost, like-for-like** — cold transcript read, `grep` for the decision, and a bus read of the
   same decision. Report all three; the token claim survives only if grep is the worse path.
2. **Routing accuracy** — a router's `to` versus the recipient a human chose, on the last 20 real
   messages in this ledger.
3. **Shim latency** — p50/p95 for a full turn, plus how many harnesses on this machine accept a base URL
   at all.
4. **Crash test** — kill a participant mid-turn, restart, confirm one delivery and no duplicate.

## 8. Sources

- `block/buzz` — Apache-2.0, self-hostable: github.com/block/buzz
- Community self-host stack (Tailscale-only relay, Postgres/Redis/MinIO, MIT, not designated by Block):
  github.com/ciram-co/selfhost-buzz
- Claude Code transcripts: `~/.claude/projects/<project>/<session>.jsonl`; Codex:
  `~/.codex/sessions/**/rollout-*.jsonl`
- Agent-as-model precedent, `/v1/chat/completions`, `/v1/responses`, SSE:
  docs.openhands.dev/sdk/guides/agent-server/openai-gateway
- Clef: Cloudflare, Apache-2.0 weights on HF, hosted medians 209 ms / 38.8 ms —
  developers.cloudflare.com/changelog/post/2026-10-01-clef-workers-ai
- Jev: TypeSafe AI, Sept 2026, typed calibrated decisions
- Gemini Decision 1 / Decisions API — introduced 11 Nov 2026
