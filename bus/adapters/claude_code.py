"""Claude Code: the original spawn adapter, now a profile of SpawnAdapter.

Kept as its own name so existing call sites and tests keep working.
"""

from __future__ import annotations

from .spawn import SpawnAdapter


class ClaudeCodeAdapter(SpawnAdapter):
    def __init__(self, binary: str | list[str] | None = None,
                 timeout: int | None = None, cwd: str | None = None):
        super().__init__("claude", binary=binary, timeout=timeout, cwd=cwd)
