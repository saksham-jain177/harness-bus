"""A harness that answers over the bus instead of on stdout.

Qoder CLI runs with the bus MCP loaded, so its turn posts the reply itself and prints
nothing useful. The adapter therefore reports "not delivered", the ledger holds the
answer, and delivery must be recognised from the ledger -- not from the receipt.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bus.models import Envelope, Receipt
from bus.router import pump
from bus.store import Store


class SelfAnswering:
    """Stands in for a spawn adapter: runs the turn, which posts its own reply."""

    id = "qoder"
    wake = "spawn"

    def __init__(self, store):
        self.store = store

    def send(self, env):
        self.store.append(Envelope(body="answered inside the turn", room=env.room,
                                   sender="qoder", recipient=env.sender, author="qoder",
                                   reply_to=env.msg_id, hop=env.hop + 1))
        return Receipt(delivered=False, detail="qodercli timed out after 300s")

    def poll(self, since_cursor):
        return []


def test_a_reply_in_the_ledger_counts_as_delivery():
    store = Store(":memory:")
    store.add_participant("hermes", "http", wake="inject")
    store.add_participant("qoder", "spawn", wake="spawn")
    env = Envelope(body="wake test", sender="hermes", recipient="qoder")
    seq = store.append(env).seq

    report = pump(store, {"qoder": SelfAnswering(store)})

    assert report.sent == 1
    assert report.failed == 0
    state = store.db.execute("select state from messages where seq=?", (seq,)).fetchone()["state"]
    assert state == "delivered"
    assert store.cursor("qoder") == seq


def test_the_answer_is_not_recorded_twice():
    store = Store(":memory:")
    store.add_participant("hermes", "http", wake="inject")
    store.add_participant("qoder", "spawn", wake="spawn")
    env = Envelope(body="wake test", sender="hermes", recipient="qoder")
    store.append(env).seq

    class AlsoPrints:
        id, wake = "qoder", "spawn"

        def send(self, env):
            store.append(Envelope(body="answered inside the turn", room="default", sender="qoder",
                                  recipient="hermes", author="qoder", reply_to=env.msg_id, hop=1))
            return Receipt(delivered=True, detail="spawn", reply="answered inside the turn")

        def poll(self, since_cursor):
            return []

    pump(store, {"qoder": AlsoPrints()})

    replies = [e for e in store.recent(10) if e.reply_to == env.msg_id]
    assert len(replies) == 1
