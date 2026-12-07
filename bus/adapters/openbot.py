"""OpenBot adapter: read its event log. Write path is deliberately absent.

OpenBot is event-sourced: `orchestration_events(sequence, event_id, command_id,
aggregate_type, aggregate_id, event_type, occurred_at, payload_json)` with a
monotonic `sequence`, plus `orchestration_command_receipts`. That is the same
shape as this bus's ledger, so reading it is a cursor, not a schema guess.

No external command intake exists (commands arrive over Electron IPC), so `send`
reports failure instead of pretending. OpenBot joins as a read-only participant.
"""

from __future__ import annotations

import json
import os
import sqlite3

from ..models import Envelope, ParticipantCard, Receipt

DEFAULT_DB = os.path.expandvars(r"%APPDATA%\OpenBot\openbot.db")


class OpenBotEventLogAdapter:
    id = "openbot"
    wake = "poll"

    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or DEFAULT_DB

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def poll(self, since_cursor: int, limit: int = 50) -> list[Envelope]:
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT sequence, event_id, aggregate_type, aggregate_id, event_type, occurred_at, payload_json "
                "FROM orchestration_events WHERE sequence > ? ORDER BY sequence LIMIT ?",
                (since_cursor, limit),
            ).fetchall()
        except sqlite3.Error:
            return []
        finally:
            conn.close()

        out = []
        for r in rows:
            try:
                payload = json.loads(r["payload_json"] or "{}")
            except json.JSONDecodeError:
                payload = {}
            message = payload.get("appendedMessage") or {}
            body = message.get("content") or message.get("text") or ""
            if not body:
                body = f"{r['aggregate_type']}.{r['event_type']}"
            out.append(
                Envelope(
                    body=str(body)[:4000],
                    room=str(r["aggregate_id"] or "openbot"),
                    sender="openbot",
                    recipient="*",
                    author="openbot",
                    msg_id=str(r["event_id"]),
                    ts=float(r["sequence"]),  # sequence doubles as the ordering cursor
                )
            )
        return out

    def send(self, env: Envelope) -> Receipt:
        return Receipt(
            delivered=False,
            detail="openbot has no external command intake; read-only participant",
        )

    def health(self) -> dict:
        if not os.path.exists(self.db_path):
            return {"ok": False, "transport": "event-log", "error": "db not found"}
        try:
            conn = self._conn()
            n = conn.execute("SELECT COUNT(*) c FROM orchestration_events").fetchone()["c"]
            top = conn.execute("SELECT MAX(sequence) s FROM orchestration_events").fetchone()["s"]
            conn.close()
            return {"ok": True, "transport": "event-log", "events": int(n), "sequence": int(top or 0)}
        except sqlite3.Error as exc:
            return {"ok": False, "transport": "event-log", "error": str(exc)}

    def describe(self) -> ParticipantCard:
        return ParticipantCard(id=self.id, transport="event-log", wake="poll")
