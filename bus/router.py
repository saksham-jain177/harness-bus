"""Routing and delivery: drain pending messages into adapters, record outcomes.

No planning, no capability matching yet — one room, explicit recipients, a hop
cap so two agents cannot talk forever.
"""

from __future__ import annotations

from .adapter import Adapter
from .models import Envelope, PumpReport
from .store import Store


def pump(
    store: Store,
    adapters: dict[str, Adapter],
    *,
    limit: int = 50,
    max_attempts: int = 3,
) -> PumpReport:
    """One delivery pass. Safe to call on a timer or from a CLI."""
    report = PumpReport()
    known = store.participants()

    for pid, adapter in adapters.items():
        if pid not in known:
            continue
        cursor = store.cursor(pid)
        for env in store.pending(pid, limit, after_seq=cursor):
            receipt = adapter.send(env)
            if not receipt.delivered:
                # A spawned harness may answer over the bus instead of on stdout (it has
                # the bus MCP). If the answer is already in the ledger, the message was
                # delivered -- the adapter simply could not see it.
                if store.reply_exists(env.msg_id):
                    store.mark(env.seq, "delivered")
                    store.advance_cursor(pid, env.seq)
                    report.sent += 1
                    continue
                state = store.fail(env.seq, max_attempts=max_attempts)
                report.dead += state == "dead"
                report.failed += state != "dead"
                continue

            store.mark(env.seq, "delivered")
            store.advance_cursor(pid, env.seq)
            report.sent += 1

            reply = (receipt.reply or "").strip()
            if not reply or reply.upper().startswith("[SILENT]"):
                continue
            if store.reply_exists(env.msg_id):
                continue  # the harness already answered over the bus
            reply = Envelope(
                body=reply,
                room=env.room,
                sender=pid,
                recipient=env.sender if env.sender != "user" else "*",
                author=pid,
                reply_to=env.msg_id,
                hop=env.hop + 1,
            )
            try:
                store.append(reply)
                report.replies += 1
            except Exception:
                # Hop cap reached: stop the exchange instead of dropping silently.
                report.dead += 1

    return report
