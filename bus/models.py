"""Value types shared by the bus core and its adapters.

Deliberately dependency-free: the bus must run under whichever Python the
harness ships, not just the one with our libraries installed.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

Wake = Literal["inject", "boundary", "poll", "spawn"]  # spawn = start a headless turn
State = Literal["pending", "delivered", "dead"]


def new_id() -> str:
    return uuid.uuid4().hex


@dataclass(slots=True)
class Envelope:
    """One message on the bus. `sender` is a participant id, `author` a display name."""

    body: str
    room: str = "default"
    sender: str = "user"
    recipient: str = "*"
    author: str = ""
    msg_id: str = field(default_factory=new_id)
    reply_to: str | None = None
    hop: int = 0
    ts: float = field(default_factory=time.time)
    seq: int = 0  # assigned by the ledger; 0 means not yet stored

    def to_json(self) -> dict[str, Any]:
        return {
            "msg_id": self.msg_id,
            "room": self.room,
            "sender": self.sender,
            "recipient": self.recipient,
            "author": self.author or self.sender,
            "reply_to": self.reply_to,
            "hop": self.hop,
            "ts": self.ts,
            "body": self.body,
        }


@dataclass(slots=True)
class Receipt:
    """What an adapter reports after trying to hand a message to its harness."""

    delivered: bool
    detail: str = ""
    reply: str | None = None


@dataclass(slots=True)
class ParticipantCard:
    id: str
    transport: str
    wake: Wake
    capabilities: list[str] = field(default_factory=list)


@dataclass(slots=True)
class AppendResult:
    seq: int
    duplicate: bool


@dataclass(slots=True)
class PumpReport:
    sent: int = 0
    failed: int = 0
    dead: int = 0
    replies: int = 0
