"""Live Hermes round trip: post a message as qoder, deliver it with the real adapter.

Requires the Hermes gateway on :8377 and API_SERVER_KEY in the Hermes .env
(read here, never printed).
"""

from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from bus.adapters import HermesApiAdapter  # noqa: E402
from bus.models import Envelope  # noqa: E402
from bus.router import pump  # noqa: E402
from bus.store import Store, seed_example  # noqa: E402

DB = os.path.join(ROOT, "bus.db")
LOCAL = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/AppData/Local")
HERMES_ENV = os.environ.get("HERMES_ENV") or os.path.join(LOCAL, "hermes", ".env")


def api_key() -> str:
    key = os.environ.get("HERMES_API_KEY", "")
    if key:
        return key
    with open(HERMES_ENV, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("API_SERVER_KEY="):
                return line.split("=", 1)[1].strip()
    raise SystemExit("API_SERVER_KEY not found")


def main() -> int:
    store = Store(DB)
    seed_example(store)

    env = Envelope(
        body="Reply with exactly the word PONG and nothing else.",
        room="live",
        sender="qoder",
        recipient="hermes",
        author="qoder",
    )
    appended = store.append(env)
    print(json.dumps({"posted": appended.seq, "msg_id": env.msg_id}))

    adapter = HermesApiAdapter(key=api_key())
    print(json.dumps({"health": adapter.health()}))
    report = pump(store, {"hermes": adapter})
    print(json.dumps({"pump": report.__dict__ if hasattr(report, "__dict__") else
                      {"sent": report.sent, "failed": report.failed, "dead": report.dead,
                       "replies": report.replies}}))
    print(json.dumps({"ledger": store.stats()}))
    for e in store.recent(4):
        print(f"  {e.seq:3d} {e.sender:>7} -> {e.recipient:<7} hop={e.hop} {e.body[:70]!r}")
    store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
