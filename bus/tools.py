"""Tool implementations, stdlib only.

Both front-ends (the stdio server in `mcp_stdio.py`, the SDK server in
`mcp_server.py`) call these, so the behaviour cannot drift.
"""

from __future__ import annotations

import json
import os

from .models import Envelope
from .store import HopCapExceeded, Store, UnknownSender

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB = os.path.join(ROOT, "bus.db")
DEFAULT_PARTICIPANT = "qoder"

TOOL_SPECS = [
    {
        "name": "bus_post",
        "description": ("Send a message to another agent harness through the bus. "
                        "Use this to hand off a task or answer one."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "body": {"type": "string", "description": "The message text."},
                "to": {"type": "string", "description": "Participant id, or '*' to broadcast."},
                "room": {"type": "string", "description": "Conversation name; reuse it to keep a thread."},
                "reply_to": {"type": "string", "description": "msg_id of the message being answered."},
            },
            "required": ["body"],
        },
    },
    {
        "name": "bus_inbox",
        "description": ("Read messages waiting for this participant. Reading acks by default, "
                        "so the same message is not returned twice."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Maximum messages to return."},
                "ack": {"type": "boolean", "description": "Mark them delivered (default true)."},
            },
        },
    },
    {
        "name": "bus_ack",
        "description": ("Acknowledge messages after processing them. Use with "
                        "bus_inbox ack=false for at-least-once delivery."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "msg_ids": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["msg_ids"],
        },
    },
    {
        "name": "bus_status",
        "description": "Ledger statistics, registered participants and this participant's cursor.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "bus_recent",
        "description": ("Most recent messages visible to this participant (sent by it, "
                        "addressed to it, or broadcast), for orientation. Does not "
                        "change delivery state or the cursor."),
        "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer"}}},
    },
]


def _db() -> str:
    return os.environ.get("BUS_DB", DEFAULT_DB)


def _me() -> str:
    return os.environ.get("BUS_PARTICIPANT", DEFAULT_PARTICIPANT)


def bus_post(body: str, to: str = "*", room: str = "default", reply_to: str | None = None,
             *, participant: str | None = None, db: str | None = None) -> dict:
    me = participant or _me()
    s = Store(db or _db())
    try:
        env = Envelope(body=body, room=room, sender=me, recipient=to, author=me, reply_to=reply_to)
        res = s.append(env)
        return {"ok": True, "seq": res.seq, "msg_id": env.msg_id, "duplicate": res.duplicate}
    except (UnknownSender, HopCapExceeded) as exc:
        return {"ok": False, "error": type(exc).__name__, "detail": str(exc)}
    finally:
        s.close()


def bus_inbox(limit: int = 20, ack: bool = True, *, participant: str | None = None,
              db: str | None = None) -> dict:
    me = participant or _me()
    s = Store(db or _db())
    try:
        rows = s.pending(me, limit, after_seq=s.cursor(me))
        if ack:
            for env in rows:
                s.mark(env.seq, "delivered")
                s.advance_cursor(me, env.seq)
        return {
            "participant": me,
            "count": len(rows),
            "messages": [
                {"seq": e.seq, "msg_id": e.msg_id, "from": e.sender, "room": e.room,
                 "reply_to": e.reply_to, "hop": e.hop, "body": e.body}
                for e in rows
            ],
        }
    finally:
        s.close()


def bus_ack(msg_ids: list[str], *, participant: str | None = None,
            db: str | None = None) -> dict:
    """Mark this participant's messages delivered after processing.

    Only messages addressed to this participant (or broadcast) and not sent
    by it can be acked; unknown ids are reported, never silently accepted.
    """
    me = participant or _me()
    s = Store(db or _db())
    try:
        acked, unknown = [], []
        for msg_id in msg_ids:
            row = s.db.execute(
                "SELECT seq, sender, recipient FROM messages WHERE msg_id=?",
                (msg_id,)).fetchone()
            if row is None or row["sender"] == me or row["recipient"] not in (me, "*"):
                unknown.append(msg_id)
                continue
            s.mark(int(row["seq"]), "delivered")
            acked.append(msg_id)
        # Advance only over the contiguous settled prefix. Acking seq 3
        # while 1 and 2 are still pending must not move the cursor past
        # them, or they would never be redelivered.
        cursor = s.cursor(me)
        rows = s.db.execute(
            "SELECT seq, state, sender, recipient FROM messages "
            "WHERE seq > ? ORDER BY seq", (cursor,)).fetchall()
        for row in rows:
            relevant = row["sender"] != me and row["recipient"] in (me, "*")
            if relevant and row["state"] == "pending":
                break
            cursor = int(row["seq"])
        s.advance_cursor(me, cursor)
        return {"participant": me, "acked": acked, "unknown": unknown,
                "cursor": s.cursor(me)}
    finally:
        s.close()


def bus_status(*, participant: str | None = None, db: str | None = None) -> dict:
    me = participant or _me()
    s = Store(db or _db())
    try:
        return {
            "me": me,
            "stats": s.stats(),
            "participants": {p: {"transport": c.transport, "wake": c.wake}
                             for p, c in s.participants().items()},
            "cursor": s.cursor(me),
        }
    finally:
        s.close()


def bus_recent(limit: int = 10, *, participant: str | None = None,
               db: str | None = None) -> dict:
    """Recent mail for this participant only; other participants' mail is not shown."""
    me = participant or _me()
    s = Store(db or _db())
    try:
        return {"participant": me,
                "messages": [e.to_json() for e in s.recent(limit, participant=me)]}
    finally:
        s.close()


HANDLERS = {
    "bus_post": bus_post,
    "bus_inbox": bus_inbox,
    "bus_ack": bus_ack,
    "bus_status": bus_status,
    "bus_recent": bus_recent,
}


def call(name: str, args: dict, *, participant: str | None = None,
         db: str | None = None) -> dict:
    fn = HANDLERS.get(name)
    if fn is None:
        raise KeyError(name)
    return fn(**(args or {}), participant=participant, db=db)


def as_text(payload: dict) -> str:
    return json.dumps(payload)
