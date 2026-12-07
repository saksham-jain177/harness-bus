"""Qoder hook: tell the agent that bus messages are waiting.

Two modes, because acking on a guess loses messages:

  default        print a nudge (count + senders), exit 2, DO NOT ack. The agent
                 then calls the `bus_inbox` tool, which returns the content and
                 acks. A duplicate nudge is harmless; a lost message is not.
  BUS_HOOK_ACK=1 print the content, ack, exit 2. Only enable after confirming
                 this harness injects hook stdout into the conversation (the CLI
                 does; the IDE is unverified).

Exit codes:
  0  nothing waiting (agent stops normally)
  2  message(s) waiting
  1  bus unavailable (reported, never fatal to the agent)
"""

from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

DB = os.environ.get("BUS_DB", os.path.join(ROOT, "bus.db"))
ME = os.environ.get("BUS_PARTICIPANT", "qoder")
LIMIT = int(os.environ.get("BUS_HOOK_LIMIT", "5"))
ACK = os.environ.get("BUS_HOOK_ACK", "0") == "1"


def main() -> int:
    try:
        from bus.store import Store
    except Exception as exc:  # pragma: no cover - misconfigured install
        print(f"bus hook: cannot import bus ({exc})", file=sys.stderr)
        return 1

    try:
        store = Store(DB)
    except Exception as exc:
        print(f"bus hook: cannot open {DB} ({exc})", file=sys.stderr)
        return 1

    try:
        rows = store.pending(ME, LIMIT, after_seq=store.cursor(ME))
        if not rows:
            return 0

        if ACK:
            for env in rows:
                origin = env.author or env.sender
                print(f"[{origin} -> {ME} room={env.room} hop={env.hop}]\n{env.body}\n")
                store.mark(env.seq, "delivered")
                store.advance_cursor(ME, env.seq)
        else:
            senders = sorted({e.author or e.sender for e in rows})
            print(
                f"[harness-bus] {len(rows)} message(s) waiting from {', '.join(senders)}. "
                f"Call bus_inbox to read them."
            )

        print(json.dumps({"bus": "pending", "count": len(rows), "acked": ACK}), file=sys.stderr)
        return 2
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
