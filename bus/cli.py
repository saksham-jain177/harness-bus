"""CLI: enough to drive the ledger by hand and to demo it with no harness installed."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .adapter import FakeAdapter
from .models import Envelope
from .router import pump
from .store import HopCapExceeded, Store, UnknownSender, seed_example

DEFAULT_DB = Path("bus.db")


def _store(args) -> Store:
    return Store(args.db, hop_cap=args.hop_cap, ttl_hours=args.ttl)


def cmd_init(args) -> int:
    s = _store(args)
    seed_example(s)
    print(json.dumps({"db": str(args.db), **s.stats()}))
    return 0


def cmd_add(args) -> int:
    s = _store(args)
    s.add_participant(args.id, args.transport, args.wake)
    print(json.dumps({"added": args.id, "transport": args.transport, "wake": args.wake}))
    return 0


def cmd_post(args) -> int:
    s = _store(args)
    env = Envelope(body=args.body, room=args.room, sender=args.sender,
                   recipient=args.to, author=args.author or args.sender,
                   reply_to=args.reply_to, hop=args.hop)
    try:
        res = s.append(env)
    except (UnknownSender, HopCapExceeded) as exc:
        print(json.dumps({"error": type(exc).__name__, "detail": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps({"seq": res.seq, "msg_id": env.msg_id, "duplicate": res.duplicate}))
    return 0


def cmd_inbox(args) -> int:
    s = _store(args)
    rows = s.pending(args.participant, args.limit, after_seq=s.cursor(args.participant))
    print(json.dumps({"participant": args.participant, "cursor": s.cursor(args.participant),
                      "pending": len(rows),
                      "messages": [r.to_json() for r in rows]}, indent=2))
    return 0


def cmd_demo(args) -> int:
    """Two fake participants exchange one message — the README's runnable example."""
    s = _store(args)
    seed_example(s)
    qoder, hermes = FakeAdapter("qoder"), FakeAdapter("hermes")

    first = Envelope(body="give me the failing test name", room="demo",
                     sender="hermes", recipient="qoder", author="hermes")
    s.append(first)

    r1 = pump(s, {"qoder": qoder})
    qoder.outbox = [Envelope(body="test_token_refresh", room="demo", sender="qoder",
                             recipient="hermes", reply_to=first.msg_id, hop=1)]
    for env in qoder.poll(0):
        s.append(env)

    r2 = pump(s, {"hermes": hermes})
    from dataclasses import asdict
    print(json.dumps({
        "pass1": asdict(r1), "pass2": asdict(r2),
        "qoder_received": [e.body for e in qoder.received],
        "hermes_received": [e.body for e in hermes.received],
        "ledger": s.stats(),
    }, indent=2))
    return 0


def cmd_status(args) -> int:
    s = _store(args)
    print(json.dumps({"stats": s.stats(),
                      "participants": {p: {"transport": c.transport, "wake": c.wake}
                                       for p, c in s.participants().items()},
                      "cursors": {p: s.cursor(p) for p in s.participants()}}, indent=2))
    return 0


def cmd_prune(args) -> int:
    s = _store(args)
    before = s.disk_bytes()
    removed = s.prune(args.days, vacuum=args.vacuum)
    print(json.dumps({"removed": removed, "bytes_before": before, "bytes_after": s.disk_bytes(),
                      "messages": s.stats()["messages"]}))
    return 0


def cmd_recent(args) -> int:
    s = _store(args)
    for env in s.recent(args.limit):
        print(f"{env.seq:5d} {env.sender:>8} -> {env.recipient:<8} hop={env.hop} {env.body[:60]}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="bus", description="Local harness bus")
    p.add_argument("--db", default=str(DEFAULT_DB))
    p.add_argument("--hop-cap", type=int, default=6)
    p.add_argument("--ttl", type=float, default=72.0)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init").set_defaults(fn=cmd_init)

    a = sub.add_parser("add")
    a.add_argument("id")
    a.add_argument("--transport", required=True)
    a.add_argument("--wake", default="poll", choices=["inject", "boundary", "poll"])
    a.set_defaults(fn=cmd_add)

    po = sub.add_parser("post")
    po.add_argument("body")
    po.add_argument("--to", default="*")
    po.add_argument("--room", default="default")
    po.add_argument("--sender", default="user")
    po.add_argument("--author", default="")
    po.add_argument("--reply-to", default=None)
    po.add_argument("--hop", type=int, default=0)
    po.set_defaults(fn=cmd_post)

    i = sub.add_parser("inbox")
    i.add_argument("participant")
    i.add_argument("--limit", type=int, default=20)
    i.set_defaults(fn=cmd_inbox)

    d = sub.add_parser("demo")
    d.set_defaults(fn=cmd_demo)

    sub.add_parser("status").set_defaults(fn=cmd_status)

    pr = sub.add_parser("prune")
    pr.add_argument("--days", type=float, default=30.0)
    pr.add_argument("--vacuum", action="store_true")
    pr.set_defaults(fn=cmd_prune)

    r = sub.add_parser("recent")
    r.add_argument("--limit", type=int, default=20)
    r.set_defaults(fn=cmd_recent)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
