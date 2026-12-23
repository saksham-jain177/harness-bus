"""Remote-participant HTTP face: identity is the credential, not a claim."""

import importlib.util
import inspect
import json
from pathlib import Path

import pytest

from bus.http_face import authenticate, handle_rpc, load_tokens, serve
from bus.store import Store

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def db(tmp_path):
    path = str(tmp_path / "bus.db")
    s = Store(path)
    s.add_participant("alice", "http", "poll")
    s.add_participant("bob", "http", "poll")
    s.add_participant("carol", "http", "poll")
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


def test_out_of_order_ack_keeps_unacked_mail(db):
    call(db, "alice", "bus_post", {"body": "a", "to": "bob"})
    call(db, "alice", "bus_post", {"body": "b", "to": "bob"})
    got = call(db, "bob", "bus_inbox", {"ack": False})
    call(db, "bob", "bus_ack",
         {"msg_ids": [got["messages"][1]["msg_id"]]})
    again = call(db, "bob", "bus_inbox", {"ack": False})
    assert again["count"] == 1
    assert again["messages"][0]["body"] == "a"


def test_recent_is_scoped_to_participant(db):
    """A remote token reads its own mail, not other participants' mail."""
    call(db, "alice", "bus_post", {"body": "a->b", "to": "bob"})
    call(db, "bob", "bus_post", {"body": "b->a", "to": "alice"})
    call(db, "alice", "bus_post", {"body": "a->all", "to": "*"})
    call(db, "bob", "bus_post", {"body": "b->bob", "to": "bob"})

    carol = call(db, "carol", "bus_recent", {"limit": 10})
    assert carol["participant"] == "carol"
    assert [m["body"] for m in carol["messages"]] == ["a->all"]

    bob = call(db, "bob", "bus_recent", {"limit": 10})
    assert [m["body"] for m in bob["messages"]] == ["a->b", "b->a", "a->all", "b->bob"]

    # The limit applies after the visibility filter, not before it.
    assert call(db, "carol", "bus_recent", {"limit": 1})["messages"][0]["body"] == "a->all"


def test_http_default_port_matches_ops_and_doc_names_https_port():
    """Script and server agree on 8788, and the doc example never publishes a
    bare port (Tailscale Serve would put that on 443)."""
    spec = importlib.util.spec_from_file_location("bus_http", ROOT / "bin" / "bus_http.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.DEFAULT_PORT == 8788
    assert inspect.signature(serve).parameters["port"].default == mod.DEFAULT_PORT
    doc = mod.__doc__
    assert "--https=8443" in doc and "http://127.0.0.1:8788" in doc
    assert "serve --bg 8787" not in doc
    assert "serve --bg 8788" not in doc
