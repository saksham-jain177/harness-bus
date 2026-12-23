"""SQLite ledger: append-only messages, participant registry, per-participant cursors.

Three tables, one file. No server, no daemon, no network.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Iterable

from .models import AppendResult, Envelope, ParticipantCard, State, Wake, new_id

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    seq          INTEGER PRIMARY KEY AUTOINCREMENT,
    msg_id       TEXT NOT NULL UNIQUE,
    room         TEXT NOT NULL,
    sender       TEXT NOT NULL,
    recipient    TEXT NOT NULL,
    author       TEXT NOT NULL,
    ts           REAL NOT NULL,
    reply_to     TEXT,
    body         TEXT NOT NULL,
    hop          INTEGER NOT NULL DEFAULT 0,
    state        TEXT NOT NULL DEFAULT 'pending',
    attempts     INTEGER NOT NULL DEFAULT 0,
    delivered_at REAL
);
CREATE INDEX IF NOT EXISTS messages_pending ON messages(recipient, state, seq);

CREATE TABLE IF NOT EXISTS participants (
    id         TEXT PRIMARY KEY,
    transport  TEXT NOT NULL,
    wake       TEXT NOT NULL,
    config     TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS cursors (
    participant_id TEXT PRIMARY KEY,
    seq            INTEGER NOT NULL DEFAULT 0
);
"""


class BusError(Exception):
    """Base class for refusals the caller is expected to handle."""


class UnknownSender(BusError):
    pass


class HopCapExceeded(BusError):
    pass


class Store:
    def __init__(self, path: str | Path, *, hop_cap: int = 6, ttl_hours: float = 72.0):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.hop_cap = hop_cap
        self.ttl_hours = ttl_hours
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # ── participants ────────────────────────────────────────────────

    def add_participant(
        self, pid: str, transport: str, wake: Wake, config: dict | None = None
    ) -> None:
        self.db.execute(
            "INSERT INTO participants(id, transport, wake, config, created_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET transport=excluded.transport, wake=excluded.wake, "
            "config=excluded.config",
            (pid, transport, wake, json.dumps(config or {}), time.time()),
        )

    def participants(self) -> dict[str, ParticipantCard]:
        rows = self.db.execute("SELECT id, transport, wake, config FROM participants").fetchall()
        out: dict[str, ParticipantCard] = {}
        for r in rows:
            cfg = json.loads(r["config"] or "{}")
            out[r["id"]] = ParticipantCard(
                id=r["id"], transport=r["transport"], wake=r["wake"],
                capabilities=list(cfg.get("capabilities") or []),
            )
        return out

    # ── messages ────────────────────────────────────────────────────

    def append(self, env: Envelope, *, allow_unknown_sender: bool = False) -> AppendResult:
        if env.hop > self.hop_cap:
            raise HopCapExceeded(f"hop {env.hop} exceeds cap {self.hop_cap} for {env.msg_id}")
        if not allow_unknown_sender and env.sender not in ("user", *self.participants()):
            raise UnknownSender(f"unknown sender {env.sender!r}; register the participant first")

        cur = self.db.execute(
            "INSERT INTO messages(msg_id, room, sender, recipient, author, ts, reply_to, body, hop) "
            "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(msg_id) DO NOTHING",
            (env.msg_id, env.room, env.sender, env.recipient,
             env.author or env.sender, env.ts, env.reply_to, env.body, env.hop),
        )
        duplicate = cur.rowcount == 0
        row = self.db.execute("SELECT seq FROM messages WHERE msg_id=?", (env.msg_id,)).fetchone()
        return AppendResult(seq=int(row["seq"]), duplicate=duplicate)

    def pending(self, participant: str, limit: int = 50, after_seq: int = 0) -> list[Envelope]:
        rows = self.db.execute(
            "SELECT * FROM messages WHERE state='pending' AND seq > ? "
            "AND (recipient=? OR recipient='*') AND sender<>? ORDER BY seq LIMIT ?",
            (after_seq, participant, participant, limit),
        ).fetchall()
        return [self._to_envelope(r) for r in rows]

    def mark(self, seq: int, state: State, *, attempts_delta: int = 0) -> None:
        self.db.execute(
            "UPDATE messages SET state=?, attempts=attempts+?, delivered_at=? WHERE seq=?",
            (state, attempts_delta, time.time() if state == "delivered" else None, seq),
        )

    def fail(self, seq: int, *, max_attempts: int = 3) -> str:
        """Count a failed delivery. Returns the resulting state (pending or dead)."""
        self.db.execute("UPDATE messages SET attempts=attempts+1 WHERE seq=?", (seq,))
        row = self.db.execute("SELECT attempts FROM messages WHERE seq=?", (seq,)).fetchone()
        if row["attempts"] >= max_attempts:
            self.mark(seq, "dead")
            return "dead"
        return "pending"

    def dead_letter(self, older_than_hours: float | None = None) -> int:
        hours = self.ttl_hours if older_than_hours is None else older_than_hours
        cutoff = time.time() - hours * 3600
        cur = self.db.execute(
            "UPDATE messages SET state='dead' WHERE state='pending' AND ts < ?", (cutoff,)
        )
        return cur.rowcount

    def prune(self, days: float = 30.0, *, vacuum: bool = False) -> int:
        """Delete delivered/dead messages older than `days`. Pending is never touched."""
        cutoff = time.time() - days * 86400
        cur = self.db.execute(
            "DELETE FROM messages WHERE state IN ('delivered','dead') AND ts < ?", (cutoff,)
        )
        removed = cur.rowcount
        if vacuum:
            # VACUUM is only worth the rewrite when pages are actually free.
            free = self.db.execute("PRAGMA freelist_count").fetchone()[0]
            if free:
                self.db.execute("VACUUM")
                # Without this the main file keeps its old size until the last
                # connection closes; readers then report a file that never shrank.
                self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return removed

    def disk_bytes(self) -> int:
        try:
            return self.path.stat().st_size
        except OSError:
            return 0

    def reply_exists(self, msg_id: str) -> bool:
        """True if some participant already answered this message over the bus.

        A harness with the bus MCP posts its own reply; a spawn adapter that also
        returns text would then record the same answer twice. This is the guard.
        """
        row = self.db.execute(
            "SELECT 1 FROM messages WHERE reply_to=? LIMIT 1", (msg_id,)
        ).fetchone()
        return row is not None

    def recent(self, limit: int = 20, participant: str | None = None) -> list[Envelope]:
        """Most recent messages, oldest first.

        With `participant`, only messages that participant can see: sent by it,
        addressed to it, or broadcast -- the same visibility rule as `pending`.
        Without it, the whole ledger (local CLI/diagnostics use).
        """
        if participant is None:
            rows = self.db.execute(
                "SELECT * FROM messages ORDER BY seq DESC LIMIT ?", (limit,)
            ).fetchall()
        else:
            rows = self.db.execute(
                "SELECT * FROM messages WHERE sender=? OR recipient=? OR recipient='*' "
                "ORDER BY seq DESC LIMIT ?", (participant, participant, limit)
            ).fetchall()
        return [self._to_envelope(r) for r in reversed(rows)]

    # ── cursors ─────────────────────────────────────────────────────

    def cursor(self, participant: str) -> int:
        row = self.db.execute(
            "SELECT seq FROM cursors WHERE participant_id=?", (participant,)
        ).fetchone()
        return int(row["seq"]) if row else 0

    def advance_cursor(self, participant: str, seq: int) -> None:
        self.db.execute(
            "INSERT INTO cursors(participant_id, seq) VALUES (?,?) "
            "ON CONFLICT(participant_id) DO UPDATE SET seq=MAX(seq, excluded.seq)",
            (participant, seq),
        )

    # ── diagnostics ─────────────────────────────────────────────────

    def stats(self) -> dict[str, int]:
        out = {"messages": 0, "pending": 0, "delivered": 0, "dead": 0, "participants": 0}
        for r in self.db.execute("SELECT state, COUNT(*) n FROM messages GROUP BY state"):
            out[r["state"]] = int(r["n"])
            out["messages"] += int(r["n"])
        out["participants"] = int(
            self.db.execute("SELECT COUNT(*) n FROM participants").fetchone()["n"]
        )
        return out

    @staticmethod
    def _to_envelope(r: sqlite3.Row) -> Envelope:
        return Envelope(
            msg_id=r["msg_id"], room=r["room"], sender=r["sender"], recipient=r["recipient"],
            author=r["author"], ts=r["ts"], reply_to=r["reply_to"], body=r["body"], hop=r["hop"],
            seq=int(r["seq"]),
        )


def seed_example(store: Store) -> None:
    """Two participants so the ledger is usable before any harness exists."""
    store.add_participant("hermes", "api", "inject")
    store.add_participant("qoder", "mcp", "boundary")
    for pid, transport, wake in (("openbot", "event-log", "poll"),):
        store.add_participant(pid, transport, wake)


__all__: Iterable[str] = ("Store", "BusError", "UnknownSender", "HopCapExceeded", "seed_example", "new_id")
