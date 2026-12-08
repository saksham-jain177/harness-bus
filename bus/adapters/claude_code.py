"""Claude Code, woken by its own headless mode.

Qoder has no inbound door: no port, no socket, no spawnable CLI. Claude Code does --
`claude -p "<prompt>"` starts a turn, runs it to completion, prints the final text.
That makes it `spawn` wake: the adapter does not push into a running process, it
starts one, which is the only way to wake a harness that has no server.

    claude -p "..." --output-format text

Cost is a real model call per message, so this is for handoffs, not chatter. The
adapter refuses at the first sign of a broken install instead of pretending.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess

from ..models import Envelope, ParticipantCard, Receipt

DEFAULT_TIMEOUT = 300
PROMPT_SUFFIX = (
    "\n\n---\nYou are a participant on a local message bus. The text above was delivered "
    "by another agent. Reply with your answer only: it is returned verbatim to the sender. "
    "If the message needs no answer, reply with the single token [SILENT]."
)


def find_binary() -> str | None:
    override = os.environ.get("CLAUDE_BIN", "").strip()
    if override:
        return override
    return shutil.which("claude")


class ClaudeCodeAdapter:
    id = "claude"
    wake = "spawn"

    def __init__(self, binary: str | None = None, timeout: int = DEFAULT_TIMEOUT, cwd: str | None = None):
        # None means "look it up"; "" means "explicitly none" (used by tests and by a broken install).
        self.binary: str | list[str] = find_binary() if binary is None else binary
        self.timeout = timeout
        self.cwd = cwd

    # -- plumbing ---------------------------------------------------------
    def _head(self) -> list[str]:
        """Resolve the command to a list. A list stays a list; a path stays one token.

        shlex on a Windows path is a trap: it eats the backslashes. Only split when the
        caller passed an actual command line (quoted, or with flags), never a bare path.
        """
        if isinstance(self.binary, list):
            return [str(x) for x in self.binary]
        if os.path.exists(self.binary):
            return [self.binary]
        return shlex.split(self.binary, posix=False)

    def _argv(self, prompt: str) -> list[str]:
        if not self.binary:
            raise FileNotFoundError("claude CLI not found (set CLAUDE_BIN)")
        head = self._head()
        base = [*head, "-p", prompt, "--output-format", "text"]
        # A .cmd shim cannot be exec'd directly on Windows.
        if os.name == "nt" and head and head[0].strip('"').lower().endswith((".cmd", ".bat")):
            return ["cmd", "/c", *base]
        return base

    def _run(self, prompt: str) -> tuple[int, str, str]:
        proc = subprocess.run(
            self._argv(prompt),
            capture_output=True,
            text=True,
            timeout=self.timeout,
            cwd=self.cwd,
            encoding="utf-8",
            errors="replace",
        )
        return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()

    # -- contract ---------------------------------------------------------
    def send(self, env: Envelope) -> Receipt:
        if not self.binary:
            return Receipt(delivered=False, detail="claude CLI not found (set CLAUDE_BIN)")
        try:
            code, out, err = self._run(env.body + PROMPT_SUFFIX)
        except FileNotFoundError as exc:
            return Receipt(delivered=False, detail=str(exc))
        except subprocess.TimeoutExpired:
            return Receipt(delivered=False, detail=f"claude timed out after {self.timeout}s")

        if code != 0:
            return Receipt(delivered=False, detail=f"claude exited {code}: {(err or out)[:200]}")
        if "Not logged in" in out or "Not logged in" in err:
            return Receipt(delivered=False, detail="claude is not logged in; run `claude` once and /login")
        if not out or out.upper().startswith("[SILENT]"):
            return Receipt(delivered=True, detail="delivered, no reply")
        return Receipt(delivered=True, detail="claude -p", reply=out)

    def poll(self, since_cursor: int) -> list[Envelope]:
        # A spawned turn has no independent outbox: its answer is the receipt's reply.
        return []

    def health(self) -> dict:
        if not self.binary:
            return {"ok": False, "transport": "spawn", "error": "claude CLI not found"}
        try:
            code, out, err = self._run("Reply with the single word OK.")
        except Exception as exc:  # noqa: BLE001 - health must never raise
            return {"ok": False, "transport": "spawn", "error": f"{type(exc).__name__}: {exc}"[:200]}
        if "Not logged in" in (out + err):
            return {"ok": False, "transport": "spawn", "error": "not logged in"}
        return {"ok": code == 0, "transport": "spawn", "detail": (out or err)[:120]}

    def describe(self) -> ParticipantCard:
        return ParticipantCard(id=self.id, transport="spawn", wake="spawn")  # type: ignore[arg-type]
