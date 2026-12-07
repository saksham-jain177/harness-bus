"""Wait for an inbound bus message, then exit. For arming a notification.

    python bin/watch.py --from qoder --to hermes --after 15

Polls the ledger every few seconds. Prints one JSON line and exits 0 as soon as a
matching message exists; exits 3 on timeout so a caller can tell "quiet" from "hit".
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from bus.store import Store  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(prog="watch", description="Wait for an inbound bus message")
    ap.add_argument("--db", default=os.environ.get("BUS_DB", os.path.join(ROOT, "bus.db")))
    ap.add_argument("--from", dest="sender", default=None)
    ap.add_argument("--to", dest="recipient", default="hermes")
    ap.add_argument("--after", type=int, default=0, help="only messages with seq greater than this")
    ap.add_argument("--interval", type=float, default=5.0)
    ap.add_argument("--timeout", type=int, default=1200)
    args = ap.parse_args()

    deadline = time.time() + args.timeout
    while time.time() < deadline:
        store = Store(args.db)
        try:
            for env in store.recent(50):
                if env.seq <= args.after:
                    continue
                if args.recipient and env.recipient != args.recipient:
                    continue
                if args.sender and env.sender != args.sender:
                    continue
                print(json.dumps({"seq": env.seq, "from": env.sender, "msg_id": env.msg_id,
                                  "reply_to": env.reply_to, "body": env.body[:400]}))
                return 0
        finally:
            store.close()
        time.sleep(args.interval)
    print(json.dumps({"timeout": True, "after": args.after}))
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
