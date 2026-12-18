# Discovery — the agent finds the connection

The bus does not advertise a list of supported harnesses. It knows
transport families and wake modes; everything else is configuration.
Connecting two harnesses is therefore a discovery problem, and discovery
is work an agent can do — with deterministic probes underneath and a human
approval before anything joins.

## The loop

1. **Describe surfaces, not names.** A candidate harness is a set of
   surfaces it already exposes: an HTTP API, an MCP client, lifecycle
   hooks, a headless CLI, a readable event-log store, or a remote HTTPS
   endpoint. No vendor branches anywhere.
2. **Probe.** `bus/discovery.py` checks what is actually present: TCP
   reachability for endpoints (no credentials, no model turn), CLI on
   PATH, store file exists. Absent surfaces are never proposed.
3. **Rank.** The strongest honest wake mode wins:
   `inject` > `poll` > `boundary` > `spawn`. Spawn is last because a
   headless turn is a full model call with fresh context.
4. **Propose.** Discovery emits one participant config plus what the
   operator must supply (endpoint, token env var, hook script). It never
   connects anything by itself.
5. **Approve and verify.** The operator accepts the proposal; the
   participant is registered; a nonce round trip in both directions marks
   it verified. A harness with no joinable surface gets an honest
   "cannot join", not a fabricated adapter.

## Why this shape

- The agent contributes judgement — which surfaces to look for, reading a
  harness's docs or config to find them, writing the one adapter module if
  a transport family is genuinely new.
- The code contributes determinism — probing, ranking, cursors, delivery.
  The same surfaces always produce the same proposal.
- The operator contributes consent — tokens, hook installation, and the
  decision that this harness may talk to the others at all.

## What discovery must never do

- Send credentials or start a model turn while probing.
- Register a participant, install a hook, or edit another harness's
  config without approval.
- Claim a wake mode the surface cannot honour. Queued is a valid state;
  fake delivery is not.
