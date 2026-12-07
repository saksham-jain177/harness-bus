"""Adapter tests: a real HTTP stub for Hermes, a real sqlite file for OpenBot."""

from __future__ import annotations

import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from bus import Envelope
from bus.adapters.hermes_api import HermesApiAdapter
from bus.adapters.openbot import OpenBotEventLogAdapter

OPENBOT_SCHEMA = """
CREATE TABLE orchestration_events (
    sequence INTEGER PRIMARY KEY,
    event_id TEXT, command_id TEXT, aggregate_type TEXT, aggregate_id TEXT,
    event_type TEXT, occurred_at TEXT, payload_json TEXT
);
"""


def test_openbot_reads_event_log_and_refuses_writes(tmp_path):
    db = tmp_path / "openbot.db"
    conn = sqlite3.connect(db)
    conn.executescript(OPENBOT_SCHEMA)
    conn.executemany(
        "INSERT INTO orchestration_events VALUES (?,?,?,?,?,?,?,?)",
        [
            (1, "e1", "c1", "thread", "agg-1", "thread.created", "2026-12-06T00:00:00Z",
             json.dumps({"appendedMessage": {"content": "first event"}})),
            (2, "e2", "c1", "thread", "agg-2", "thread.replied", "2026-12-06T00:00:01Z", "{}"),
        ],
    )
    conn.commit()
    conn.close()

    adapter = OpenBotEventLogAdapter(str(db))
    assert adapter.health()["events"] == 2

    events = adapter.poll(0)
    assert [e.msg_id for e in events] == ["e1", "e2"]
    assert events[0].body == "first event"
    assert events[1].body == "thread.thread.replied"  # falls back to the event type
    assert adapter.poll(2) == []                     # cursor works

    receipt = adapter.send(Envelope(body="hello"))
    assert receipt.delivered is False
    assert "read-only" in receipt.detail


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # silence
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"status": "ok"}).encode())

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        assert "harness-bus" in body.get("message", "")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({
            "object": "hermes.session.chat.completion",
            "session_id": "s1",
            "message": {"role": "assistant", "content": "PONG"},
            "delivery_id": "d1",
        }).encode())


def test_hermes_adapter_posts_a_turn_and_reads_the_reply():
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        adapter = HermesApiAdapter(url=f"http://127.0.0.1:{server.server_port}",
                                   key="test-key", session="s1")
        assert adapter.health()["ok"] is True

        receipt = adapter.send(Envelope(body="ping", sender="qoder", author="qoder", room="t"))
        assert receipt.delivered is True
        assert receipt.reply == "PONG"
    finally:
        server.shutdown()
