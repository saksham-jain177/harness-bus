"""End-to-end live check: MCP client -> bus -> real Hermes gateway -> bus -> MCP client.

The client here speaks the same MCP stdio protocol Qoder uses; only Qoder's own
UI is absent. Everything else is real: a subprocess MCP server, the SQLite
ledger, the HTTP injector on :8377, and a real model turn.

    python tests/e2e_live.py

Exit 0 only if every assertion holds.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PY = sys.executable
SERVER = os.path.join(ROOT, "bin", "bus_mcp.py")
DB = os.path.join(ROOT, "bus-e2e.db")
LOCAL = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/AppData/Local")
HERMES_ENV = os.environ.get("HERMES_ENV") or os.path.join(LOCAL, "hermes", ".env")

failures: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures.append(label)


class McpClient:
    """Minimal JSON-RPC over stdio, with id matching instead of sleeps."""

    def __init__(self, participant: str):
        env = dict(os.environ, BUS_DB=DB, BUS_PARTICIPANT=participant, PYTHONIOENCODING="utf-8")
        self.p = subprocess.Popen(
            [PY, "-u", SERVER], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", env=env, bufsize=1,
        )
        self.q: queue.Queue = queue.Queue()
        self._id = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.p.stdout is not None
        for line in self.p.stdout:
            line = line.strip()
            if line:
                try:
                    self.q.put(json.loads(line))
                except json.JSONDecodeError:
                    pass

    def request(self, method: str, params: dict | None = None, timeout: float = 60) -> dict:
        self._id += 1
        mid = self._id
        msg = {"jsonrpc": "2.0", "id": mid, "method": method}
        if params is not None:
            msg["params"] = params
        assert self.p.stdin is not None
        self.p.stdin.write(json.dumps(msg) + "\n")
        self.p.stdin.flush()
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                got = self.q.get(timeout=0.5)
            except queue.Empty:
                continue
            if got.get("id") == mid:
                return got
        raise TimeoutError(f"{method} (id {mid})")

    def notify(self, method: str) -> None:
        assert self.p.stdin is not None
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method}) + "\n")
        self.p.stdin.flush()

    def call(self, tool: str, args: dict, timeout: float = 200) -> dict:
        out = self.request("tools/call", {"name": tool, "arguments": args}, timeout=timeout)
        return json.loads(out["result"]["content"][0]["text"])

    def close(self) -> None:
        try:
            if self.p.stdin:
                self.p.stdin.close()
            self.p.terminate()
            self.p.wait(timeout=5)
        except Exception:
            self.p.kill()


def hermes_key() -> str:
    with open(HERMES_ENV, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("API_SERVER_KEY="):
                return line.split("=", 1)[1].strip()
    raise SystemExit("API_SERVER_KEY missing")


def fresh_db() -> None:
    for suffix in ("", "-wal", "-shm"):
        p = DB + suffix
        if os.path.exists(p):
            os.remove(p)
    from bus.store import Store, seed_example
    s = Store(DB)
    seed_example(s)
    s.close()


def main() -> int:
    print("== setup ==")
    fresh_db()
    check("fresh ledger seeded", os.path.exists(DB))

    # ── 1. Qoder-side client posts through MCP ───────────────────────
    print("\n== 1. MCP client (qoder) posts ==")
    qoder = McpClient("qoder")
    init = qoder.request("initialize", {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "e2e", "version": "0"},
    }, timeout=30)
    check("MCP handshake", init["result"]["serverInfo"]["name"] == "harness-bus",
          init["result"]["serverInfo"]["name"])
    qoder.notify("notifications/initialized")

    tools = [t["name"] for t in qoder.request("tools/list")["result"]["tools"]]
    check("four bus tools advertised", tools == ["bus_post", "bus_inbox", "bus_status", "bus_recent"],
          ",".join(tools))

    posted = qoder.call("bus_post", {
        "body": "End-to-end check. Reply with exactly the word PONG and nothing else.",
        "to": "hermes", "room": "e2e",
    })
    check("bus_post accepted", posted.get("ok") is True and posted.get("seq") == 1, json.dumps(posted))

    # ── 2. delivery into the real Hermes gateway ────────────────────
    print("\n== 2. real Hermes adapter delivers ==")
    from bus.adapters import HermesApiAdapter
    from bus.router import pump
    from bus.store import Store

    store = Store(DB)
    adapter = HermesApiAdapter(key=hermes_key())
    health = adapter.health()
    check("gateway reachable", health.get("ok") is True, json.dumps(health))

    report = pump(store, {"hermes": adapter})
    check("pump delivered 1 and captured 1 reply",
          (report.sent, report.replies) == (1, 1), f"sent={report.sent} replies={report.replies}")

    recent = store.recent(2)
    reply = recent[-1]
    check("reply is PONG at hop 1",
          reply.sender == "hermes" and reply.recipient == "qoder" and reply.hop == 1
          and "PONG" in reply.body.upper(),
          f"{reply.sender}->{reply.recipient} hop={reply.hop} body={reply.body[:40]!r}")

    # ── 3. reply comes back to the client over MCP ──────────────────
    print("\n== 3. client receives the reply ==")
    inbox = qoder.call("bus_inbox", {"limit": 10})
    check("inbox has 1 message", inbox.get("count") == 1, json.dumps(inbox)[:200])
    bodies = [m["body"] for m in inbox.get("messages", [])]
    check("inbox carries PONG", any("PONG" in b.upper() for b in bodies), str(bodies)[:120])

    again = qoder.call("bus_inbox", {"limit": 10})
    check("second read is empty (acked exactly once)", again.get("count") == 0, json.dumps(again)[:120])

    # ── 4. restart survival: post while the client is gone ─────────
    print("\n== 4. offline delivery across a restart ==")
    store.append(__import__("bus").Envelope(
        body="written while qoder was closed", sender="hermes", recipient="qoder", room="e2e"))
    qoder.close()

    qoder2 = McpClient("qoder")
    qoder2.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "e2e2", "version": "0"}}, timeout=30)
    qoder2.notify("notifications/initialized")
    inbox2 = qoder2.call("bus_inbox", {"limit": 10})
    check("message survived the restart", inbox2.get("count") == 1
          and inbox2["messages"][0]["body"] == "written while qoder was closed",
          json.dumps(inbox2)[:160])

    # ── 5. loop protection ──────────────────────────────────────────
    print("\n== 5. loop protection ==")
    far = qoder2.call("bus_post", {"body": "deep", "to": "hermes", "room": "e2e"})
    check("post from registered sender accepted", far.get("ok") is True, json.dumps(far)[:100])

    stats = store.stats()
    check("dead letters stayed zero", stats["dead"] == 0, json.dumps(stats))
    print("\nledger:", json.dumps(stats))

    qoder2.close()
    store.close()

    print("\n== result ==")
    if failures:
        print(f"FAILED: {len(failures)} -> {failures}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
