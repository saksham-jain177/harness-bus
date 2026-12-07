# Security

## Threat model: single user, one machine, loopback

This is a local coordination layer for agent harnesses that already run on your machine, under
your account, with your permissions. It is **not** a multi-user service and has no authentication
of its own.

What that means concretely:

- **The ledger is a file.** Anyone who can read `bus.db` can read every message. Anyone who can
  write it can forge one. File-system permissions are the only access control.
- **`sender` is a claim, not an identity.** A participant id is a config value. Nothing
  cryptographically binds a message to the harness that wrote it. On one machine that is
  acceptable; the moment a second person or host joins, it is not, and keypairs have to come back.
- **Anything the bus delivers is untrusted input.** A message from another agent is text that a
  model will read. Treat it the way you treat a web page: it can try to instruct your agent. The
  receiving harness's own approval rules remain the safety boundary — the bus never bypasses them.
- **The Hermes adapter holds a gateway token.** `HERMES_API_KEY` authenticates to a loopback API
  server that can start turns in your agent. Keep it in the environment or a gitignored file;
  never in a commit.
- **The MCP server is spawned by the client.** It inherits that client's environment. It does not
  listen on a socket, so there is nothing to port-scan.

## Explicit non-goals

Multi-tenancy, signed envelopes, quotas, replay protection against a hostile peer, remote
transport, and per-participant authorisation are all out of scope by design. A hosted deployment
would need all of them; that is a different project.

## Reporting

Open an issue. This project has no security team and no bounty.
