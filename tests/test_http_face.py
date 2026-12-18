"""Remote-participant HTTP face: identity is the credential, not a claim."""

import json

import pytest

from bus.http_face import authenticate, handle_rpc, load_tokens
from bus.store import Store


@pytest.fixture()
def db(tmp_path):
    path = str(tmp_path / "bus.db")
    s = Store(path)
    s.add_participant("alice", "http", "poll")
    s.add_participant("bob", "http", "poll")
    s.close()
    return path


def call(db, participant, name, args):
    resp = handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": name, "arguments": args}},
                      participant, db=db)
    return json.loads(resp["result"]["content"][0]["text"])


def test_token_is_identity():
    tokens = {"alice": "s3cret-a", "bob": "s3cret-b"}
    assert authenticate("Bearer s3cret-a", tokens) == "alice"
    assert authenticate("Bearer wrong", tokens) is None
    assert authenticate(None, tokens) is None
    with pytest.raises(ValueError):
        load_tokens({"BUS_TOKENS_JSON": '{"alice": 1}'})


def test_sender_cannot_be_forged(db):
    out = call(db, "alice", "bus_post",
               {"body": "hi", "to": "bob", "sender": "bob",
                "participant": "bob"})
    assert out["ok"]
    inbox = call(db, "bob", "bus_inbox", {"ack": False})
    assert inbox["messages"][0]["from"] == "alice"


def test_at_least_once_until_ack(db):
    call(db, "alice", "bus_post", {"body": "task", "to": "bob"})
    first = call(db, "bob", "bus_inbox", {"ack": False})
    again = call(db, "bob", "bus_inbox", {"ack": False})
    assert first["count"] == again["count"] == 1  # redelivered, not lost
    msg_id = first["messages"][0]["msg_id"]
    # Alice cannot ack Bob's mail.
    assert call(db, "alice", "bus_ack", {"msg_ids": [msg_id]})["unknown"]
    assert call(db, "bob", "bus_ack", {"msg_ids": [msg_id]})["acked"]
    assert call(db, "bob", "bus_inbox", {"ack": False})["count"] == 0


def test_ack_out_of_order_keeps_earlier_pending(db):
    call(db, "alice", "bus_post", {"body": "one", "to": "bob"})
    call(db, "alice", "bus_post", {"body": "two", "to": "bob"})
    got = call(db, "bob", "bus_inbox", {"ack": False})
    assert got["count"] == 2
    second = got["messages"][1]["msg_id"]
    assert call(db, "bob", "bus_ack", {"msg_ids": [second]})["acked"]
    left = call(db, "bob", "bus_inbox", {"ack": False})
    assert left["count"] == 1
    assert left["messages"][0]["body"] == "one"
