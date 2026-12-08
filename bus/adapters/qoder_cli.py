"""Qoder CLI: headless mode, so the IDE's missing inbound door stops mattering.

`qodercli -p "<prompt>"` starts a turn, runs it, prints the answer -- the same shape as
`claude -p`. The IDE itself has no port, no socket and no spawnable entry point (checked),
which is why relaying by hand was ever necessary. With the CLI installed, delivery is a
spawned turn like any other.
"""

from __future__ import annotations

from .spawn import SpawnAdapter


class QoderCliAdapter(SpawnAdapter):
    def __init__(self, binary: str | list[str] | None = None,
                 timeout: int | None = None, cwd: str | None = None):
        super().__init__("qodercli", binary=binary, timeout=timeout, cwd=cwd)
