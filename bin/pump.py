"""Deliver pending bus messages into harnesses, on a loop.

This is the piece that makes the relay real: without a pump, a message written by
one harness sits in the ledger until a human happens to run something. With it,
`hermes`-bound messages become actual turns within one interval.

    python bin/pump.py --once                 # a single delivery pass
    python bin/pump.py --interval 2           # foreground loop
    python bin/pump.py --interval 2 --quiet   # only report when something happened

Hermes needs HERMES_API_KEY (or HERMES_ENV pointing at a .env that has it) and
HERMES_SESSION. Without them the pump reports that it has nothing to drive and
exits non-zero rather than pretending to work.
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

from bus.adapters import ClaudeCodeAdapter, HermesApiAdapter, QoderCliAdapter  # noqa: E402
from bus.models import Receipt  # noqa: E402
from bus.router import pump  # noqa: E402
from bus.store import Store  # noqa: E402

DEFAULT_DB = os.environ.get("BUS_DB", os.path.join(ROOT, "bus.db"))


def _native(path: str) -> str:
    """Native Windows Python cannot open MSYS paths like /c/Users/...; translate them."""
    if os.name == "nt" and len(path) > 2 and path[0] == "/" and path[2] == "/":
        return f"{path[1].upper()}:{path[2:]}"
    return path


def default_env() -> str:
    local = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/AppData/Local")
    return os.path.join(local, "hermes", ".env")


def api_key() -> str:
    key = os.environ.get("HERMES_API_KEY", "").strip()
    if key:
        return key
    env_path = _native(os.environ.get("HERMES_ENV") or default_env())
    if env_path and os.path.exists(env_path):
        with open(env_path, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("API_SERVER_KEY="):
                    return line.split("=", 1)[1].strip()
    raise SystemExit(
        "pump: HERMES_API_KEY is not set (set it, or set HERMES_ENV to the .env that holds API_SERVER_KEY)"
    )


class _Unavailable:
    """Stand-in adapter so the cron keeps running when a harness is down."""

    def __init__(self, pid: str, reason: str):
        self.id, self.wake, self.reason = pid, "inject", reason

    def send(self, env) -> Receipt:
        return Receipt(delivered=False, detail=self.reason)

    def poll(self, since_cursor: int):
        return []

    def health(self) -> dict:
        return {"ok": False, "reason": self.reason}

    def describe(self):
        return None


def build_adapters(only: str | None, health: bool = True) -> dict:
    adapters: dict = {}
    if only in (None, "qoder"):
        try:
            qoder = QoderCliAdapter()
            # A health check on a spawn adapter is a full model turn. On a timer that is
            # 40s of latency per tick, so --no-health trusts the adapter and lets a real
            # failure surface through send() with the usual retry and dead-letter.
            ok, why = True, ""
            if health:
                h = qoder.health()
                ok, why = bool(h.get("ok")), h.get("error", "down")
            adapters["qoder"] = qoder if ok else _Unavailable("qoder", why)
        except Exception as exc:  # noqa: BLE001
            print(f"pump: qoder skipped — {type(exc).__name__}: {exc}", file=sys.stderr)
    if only in (None, "claude"):
        try:
            claude = ClaudeCodeAdapter()
            ok, why = True, ""
            if health:
                h = claude.health()
                ok, why = bool(h.get("ok")), h.get("error", "down")
            adapters["claude"] = claude if ok else _Unavailable("claude", why)
        except Exception as exc:  # noqa: BLE001 - a broken CLI must not stop the pump
            print(f"pump: claude skipped — {type(exc).__name__}: {exc}", file=sys.stderr)
    if only in (None, "hermes"):
        try:
            adapter = HermesApiAdapter(key=api_key())
            health = adapter.health()
            adapters["hermes"] = adapter if health.get("ok") else _Unavailable("hermes", health.get("error", "down"))
        except SystemExit as exc:
            if only == "hermes":
                raise
            print(f"pump: hermes skipped — {exc}", file=sys.stderr)
        except Exception as exc:
            print(f"pump: hermes skipped — {type(exc).__name__}: {exc}", file=sys.stderr)
    return adapters


def main() -> int:
    ap = argparse.ArgumentParser(prog="pump", description="Deliver bus messages into harnesses")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--interval", type=float, default=0, help="seconds between passes; 0 = once")
    ap.add_argument("--once", action="store_true", help="one pass (default when --interval is 0)")
    ap.add_argument("--only", default=None, help="deliver only to this participant")
    ap.add_argument("--quiet", action="store_true", help="log only non-empty passes")
    ap.add_argument("--no-health", action="store_true",
                    help="skip adapter health checks (each one is a model turn on a spawn adapter)")
    args = ap.parse_args()

    adapters = build_adapters(args.only, health=not args.no_health)
    if not adapters:
        print("pump: no adapters available; nothing to drive", file=sys.stderr)
        return 2

    def pass_once() -> dict:
        store = Store(args.db)
        try:
            if store.dead_letter():
                pass  # TTL sweep rides along with delivery
            report = pump(store, adapters)
            return {"sent": report.sent, "failed": report.failed,
                    "dead": report.dead, "replies": report.replies,
                    "pending": store.stats()["pending"]}
        finally:
            store.close()

    if args.interval <= 0 or args.once:
        stats = pass_once()
        print(json.dumps(stats))
        return 0 if stats["failed"] == 0 else 1

    print(f"pump: watching {args.db} every {args.interval}s", file=sys.stderr)
    try:
        while True:
            stats = pass_once()
            if not args.quiet or stats["sent"] or stats["failed"] or stats["dead"]:
                print(json.dumps({**stats, "t": round(time.time(), 3)}), flush=True)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("pump: stopped", file=sys.stderr)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
