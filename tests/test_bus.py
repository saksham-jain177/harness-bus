"""Behaviour tests for the ledger and router. No harness, no network, no model."""

from __future__ import annotations

import time

import pytest

from bus import Envelope, FakeAdapter, HopCapExceeded, Store, UnknownSender, pump


@pytest.fixture()
def store(tmp_path):
    s = Store(tmp_path / "bus.db", hop_cap=6)
    s.add_participant("hermes", "api", "inject")
    s.add_participant("qoder", "mcp", "boundary")
    yield s
    s.close()


def test_post_is_idempotent(store):
    env = Envelope(body="hello", sender="hermes", recipient="qoder")
    first = store.append(env)
    second = store.append(env)  # same msg_id, e.g. a retrying client
    assert first.duplicate is False
    assert second.duplicate is True
    assert first.seq == second.seq
    assert store.stats()["messages"] == 1


def test_unknown_sender_refused(store):
    with pytest.raises(UnknownSender):
        store.append(Envelope(body="x", sender="ghost", recipient="qoder"))


def test_inbox_is_scoped_and_ordered(store):
    for i in range(3):
        store.append(Envelope(body=f"m{i}", sender="hermes", recipient="qoder"))
    store.append(Envelope(body="not-yours", sender="hermes", recipient="hermes"))

    rows = store.pending("qoder")
    assert [r.body for r in rows] == ["m0", "m1", "m2"]
    assert all(r.recipient == "qoder" for r in rows)


def test_pump_delivers_and_advances_cursor(store):
    store.append(Envelope(body="task", sender="hermes", recipient="qoder"))
    adapter = FakeAdapter("qoder")

    report = pump(store, {"qoder": adapter})

    assert report.sent == 1
    assert [e.body for e in adapter.received] == ["task"]
    assert store.cursor("qoder") == 1
    assert store.stats()["pending"] == 0


def test_offline_message_delivered_once_and_not_redelivered(store, tmp_path):
    """Participant absent for the post, present later: one delivery, not zero and not two."""
    store.append(Envelope(body="while you were out", sender="hermes", recipient="qoder"))
    assert store.stats()["pending"] == 1

    adapter = FakeAdapter("qoder")
    pump(store, {"qoder": adapter})
    pump(store, {"qoder": adapter})  # second pass must not re-deliver

    assert len(adapter.received) == 1
    assert store.stats()["delivered"] == 1


def test_failed_delivery_retries_then_dies(store):
    store.append(Envelope(body="unreachable", sender="hermes", recipient="qoder"))
    adapter = FakeAdapter("qoder", fail=True)

    states = []
    for _ in range(3):
        pump(store, {"qoder": adapter})
        states.append(store.stats()["pending"])

    assert states[:2] == [1, 1]      # still pending after two failures
    assert store.stats()["dead"] == 1  # dead-lettered on the third


def test_router_records_reply(store):
    store.append(Envelope(body="status?", sender="hermes", recipient="qoder"))
    adapter = FakeAdapter("qoder", reply_text="green")

    report = pump(store, {"qoder": adapter})

    assert report.replies == 1
    reply = [e for e in store.pending("hermes") if e.body == "green"]
    assert len(reply) == 1
    assert reply[0].reply_to is not None
    assert reply[0].hop == 1


def test_silent_reply_is_not_recorded(store):
    """Hermes answers [SILENT] when it deliberately says nothing; that must not become a message."""
    store.append(Envelope(body="ack", sender="qoder", recipient="hermes"))
    adapter = FakeAdapter("hermes", reply_text="[SILENT]")

    report = pump(store, {"hermes": adapter})

    assert report.sent == 1
    assert report.replies == 0
    assert store.pending("qoder") == []
    assert store.stats()["messages"] == 1


def test_inbox_payload_carries_msg_id(store, monkeypatch):
    """Threading needs the id: bus_inbox must return msg_id, not only seq."""
    import bus.tools as tools_mod

    monkeypatch.setenv("BUS_DB", str(store.path))
    monkeypatch.setenv("BUS_PARTICIPANT", "qoder")
    store.append(Envelope(body="thread me", sender="hermes", recipient="qoder"))

    payload = tools_mod.bus_inbox(ack=False)
    assert payload["count"] == 1
    assert payload["messages"][0]["msg_id"]
    assert payload["messages"][0]["seq"] == 1


def test_recent_can_be_scoped_to_participant(store):
    store.append(Envelope(body="hermes->qoder", sender="hermes", recipient="qoder"))
    store.append(Envelope(body="hermes->hermes", sender="hermes", recipient="hermes"))

    assert [e.body for e in store.recent(10)] == ["hermes->qoder", "hermes->hermes"]
    assert [e.body for e in store.recent(10, participant="qoder")] == ["hermes->qoder"]


def test_hop_cap_stops_a_loop(store):
    ok = Envelope(body="ping", sender="hermes", recipient="qoder", hop=6)
    too_far = Envelope(body="ping", sender="hermes", recipient="qoder", hop=7)
    store.append(ok)
    with pytest.raises(HopCapExceeded):
        store.append(too_far)


def test_broadcast_reaches_everyone_but_sender(store):
    store.add_participant("openbot", "event-log", "poll")
    store.append(Envelope(body="all hands", sender="hermes", recipient="*"))

    assert [e.body for e in store.pending("qoder")] == ["all hands"]
    assert [e.body for e in store.pending("openbot")] == ["all hands"]
    assert store.pending("hermes") == []


def test_prune_removes_old_delivered_but_never_pending(store):
    old_done = Envelope(body="done long ago", sender="hermes", recipient="qoder",
                        ts=time.time() - 40 * 86400)
    old_waiting = Envelope(body="still waiting", sender="hermes", recipient="qoder",
                           ts=time.time() - 40 * 86400)
    store.append(old_done)
    store.append(old_waiting)
    store.mark(1, "delivered")   # first message is the delivered one

    removed = store.prune(days=30)

    assert removed == 1
    assert [e.body for e in store.pending("qoder")] == ["still waiting"]
    assert store.stats()["messages"] == 1


def test_ttl_dead_letters_stale_messages(store):
    env = Envelope(body="stale", sender="hermes", recipient="qoder", ts=time.time() - 3 * 86400)
    store.append(env)
    moved = store.dead_letter(older_than_hours=72)
    assert moved == 1
    assert store.stats()["dead"] == 1
