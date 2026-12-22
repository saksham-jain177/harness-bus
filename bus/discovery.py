"""Discovery: propose how a harness joins, from what it already exposes.

The agent's job is to find the connection; the core's job is to stay dumb.
Discovery is deterministic probing plus a ranked proposal — never an
automatic connection. A human (or the operator's agent, with approval)
accepts the proposal, which becomes one participant row and config.

A candidate is described by the surfaces it exposes, not by its name:

    {"id": "some-harness",
     "surfaces": {"http_api": "http://127.0.0.1:9000",
                  "mcp_client": True, "hooks": True,
                  "cli": "some-cli", "event_log": "/path/to/store.db",
                  "remote_https": "https://host.example/mcp"}}

Ranking prefers the strongest wake mode the surface honestly supports:
inject (start a turn cold) > poll (read a store) > boundary (next task
boundary) > spawn (headless turn, fresh context, full model call).
"""

from __future__ import annotations

import os
import shutil
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

# transport -> (wake, rank, what the operator must supply)
TRANSPORTS = {
    "http_api": ("inject", 0, "endpoint + token env var"),
    "remote_https": ("poll", 1, "endpoint + per-participant token"),
    "event_log": ("poll", 2, "readable store path"),
    "mcp_client": ("boundary", 3, "MCP server registration in the harness"),
    "hooks": ("boundary", 4, "one lifecycle hook script"),
    "cli": ("spawn", 5, "headless CLI profile"),
}


@dataclass(slots=True)
class Proposal:
    participant: str
    transport: str
    wake: str
    endpoint: str
    needs: str
    verified: bool = False  # set only after a nonce round trip

    def config(self) -> dict:
        return {"id": self.participant, "transport": self.transport,
                "wake": self.wake, "endpoint": self.endpoint}


def propose(candidate: dict) -> Proposal | None:
    """Best transport for a candidate's surfaces, or None if it cannot join.

    A harness with no inbound, no readable store, no MCP and no CLI cannot
    join; returning None is the honest answer, not a failure to hide.
    """
    surfaces = candidate.get("surfaces") or {}
    options = []
    for transport, (wake, rank, needs) in TRANSPORTS.items():
        value = surfaces.get(transport)
        if value:
            endpoint = value if isinstance(value, str) else ""
            options.append((rank, Proposal(candidate["id"], transport,
                                           wake, endpoint, needs)))
    if not options:
        return None
    return min(options, key=lambda o: o[0])[1]


def probe_http(url: str, timeout: float = 1.5) -> bool:
    """TCP reachability only; never sends credentials or a model turn."""
    parsed = urlparse(url)
    if not parsed.hostname:
        return False
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((parsed.hostname, port), timeout):
            return True
    except OSError:
        return False


def probe_candidate(candidate: dict) -> dict:
    """Annotate surfaces with what is actually present on this machine."""
    surfaces = dict(candidate.get("surfaces") or {})
    checked = {}
    for name, value in surfaces.items():
        if name in ("http_api", "remote_https") and isinstance(value, str):
            checked[name] = probe_http(value)
        elif name == "cli" and isinstance(value, str):
            checked[name] = shutil.which(value) is not None
        elif name == "event_log" and isinstance(value, str):
            checked[name] = os.path.exists(os.path.expandvars(value))
        else:
            checked[name] = bool(value)
    return {"id": candidate["id"], "surfaces": surfaces, "present": checked}


def discover(candidates: list[dict]) -> list[dict]:
    """Probe candidates and return ranked proposals for operator approval."""
    out = []
    for candidate in candidates:
        probed = probe_candidate(candidate)
        live = {k: v for k, v in probed["surfaces"].items()
                if probed["present"].get(k)}
        proposal = propose({"id": candidate["id"], "surfaces": live})
        out.append({"id": candidate["id"], "present": probed["present"],
                    "proposal": proposal.config() if proposal else None,
                    "needs": proposal.needs if proposal else
                    "no joinable surface found"})
    return out
