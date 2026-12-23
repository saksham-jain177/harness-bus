# Remote participants — joining the bus from another host

The local bus assumes one machine: `sender` is a config claim and the ledger
is a file. A participant on another host breaks both assumptions, so remote
joining is a transport with its own contract — generic, no vendor names in
the core, usable by any harness that can make an HTTPS request.

## Shape

```
remote harness ──HTTPS (private network)──▶ proxy ──▶ bus http face ──▶ bus.db
   poll/boundary        bearer token          loopback   sender forced
```

- The face (`bus/http_face.py`, `bin/bus_http.py`) binds loopback and speaks
  the same MCP tools as stdio: `bus_post`, `bus_inbox`, `bus_ack`,
  `bus_status`, `bus_recent`.
- Reachability + TLS come from a private-network proxy in front of it
  (Tailscale Serve, WireGuard + Caddy, an SSH tunnel). The bus never
  terminates public traffic and has no opinion about which overlay you use.
- A remote participant declares `wake: poll` or `boundary`. It is never
  `inject`: the bus cannot start a turn in a harness it cannot reach, and
  pretending otherwise would fake delivery.

## Identity

- One bearer token per participant, supplied via `BUS_TOKENS_JSON`
  (participant id → token), never committed, never in the ledger.
- The token is the identity. The face forces `sender` to the authenticated
  participant and strips identity fields from request arguments, so a
  remote participant cannot forge another sender.
- Revocation is deleting the token. Rotation is replacing it. There are no
  accounts to manage because there is still exactly one human operator.
- `bus_recent` is scoped the same way as the inbox: it returns only messages
  the authenticated participant sent, received, or that were broadcast,
  never another pair's mail.

## Delivery

- `bus_inbox(ack=false)` + `bus_ack(msg_ids)` gives at-least-once delivery:
  a crash after reading but before acking redelivers, and `msg_id` dedupe
  makes processing idempotent. Ack-on-read remains available for local
  participants that prefer a single-step read; it is at-most-once under a
  crash, so remote participants should use `ack=false` + `bus_ack`.
- Only the addressed participant can ack a message; unknown or foreign ids
  are reported back, not silently accepted.
- Hop cap, TTL/dead-letter, and body-size limits apply at the face exactly
  as they do locally.

## Trust

A delivered message is a request from another agent, not an instruction from
the operator. Each participant's own approval rules remain the safety
boundary for consequential actions (sends, spending, merges). The bus moves
text; it does not grant authority.

## Known limits

- Delivery state is still one row per message, so a broadcast acked by one
  remote participant is marked delivered for all. Per-recipient delivery
  rows are the next schema change if broadcasts to remote participants
  become real.
- Bearer tokens are symmetric secrets. Signed envelopes return when a
  second *operator* joins, not merely a second host.

## Transport shape

This face speaks MCP-shaped JSON-RPC over plain HTTPS POST. It is not the
Streamable HTTP transport: no session id, no SSE stream, no protocol
version negotiation beyond echoing the client's. The intended consumer is
a hand-rolled client with a static bearer header. A standard MCP client
needs the conformance items first; do not point one at this face and
expect handshake.
