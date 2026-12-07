"""The adapter contract: four methods, nothing else.

A harness joins the bus by implementing this. The core never learns a vendor
name, a CLI flag, or a model id.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from .models import Envelope, ParticipantCard, Receipt


@runtime_checkable
class Adapter(Protocol):
    id: str
    wake: str  # "inject" | "boundary" | "poll"

    def send(self, env: Envelope) -> Receipt:
        """Deliver one message into the harness. Must be idempotent on msg_id."""
        ...

    def poll(self, since_cursor: int) -> list[Envelope]:
        """Return what the harness said since the last cursor (may be empty)."""
        ...

    def health(self) -> dict:
        """Report reachability honestly. Never synthesise a healthy answer."""
        ...

    def describe(self) -> ParticipantCard:
        ...


class FakeAdapter:
    """In-memory adapter for tests and for a demo that runs with no harness installed."""

    def __init__(self, pid: str, *, wake: str = "poll", fail: bool = False,
                 reply_text: str | None = None):
        self.id = pid
        self.wake = wake
        self.received: list[Envelope] = []
        self.fail = fail
        self.reply_text = reply_text
        self.outbox: list[Envelope] = []

    def send(self, env: Envelope) -> Receipt:
        if self.fail:
            return Receipt(delivered=False, detail="simulated transport failure")
        self.received.append(env)
        return Receipt(delivered=True, detail="fake", reply=self.reply_text)

    def poll(self, since_cursor: int) -> list[Envelope]:
        return self.outbox

    def health(self) -> dict:
        return {"ok": not self.fail, "transport": "fake"}

    def describe(self) -> ParticipantCard:
        return ParticipantCard(id=self.id, transport="fake", wake=self.wake)  # type: ignore[arg-type]
