"""Any harness with a headless prompt mode, driven the same way.

A harness joins without an adapter if it can do this:

    <binary> <args...>            # reads a prompt, prints the answer, exits

Claude Code does it with `-p ... --output-format text`. Qoder CLI does it with `-p ...`.
Codex does it with `exec`. So the difference between them is six words of config, not a
module — which is the honest version of "supported on day zero": supported if the vendor
shipped a headless mode.

Wake mode is `spawn`: the adapter cannot push into a running process, so it starts one.
That is slower (a full turn) and costs a model call, but it needs nothing from the harness.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass

from ..models import Envelope, ParticipantCard, Receipt

DEFAULT_TIMEOUT = 300
PROMPT_SUFFIX = (
    "\n\n---\nYou are a participant on a local message bus. The text above was delivered "
    "by another agent. Reply with your answer only: it is returned verbatim to the sender. "
    "If the message needs no answer, reply with the single token [SILENT]."
)


@dataclass(frozen=True)
class CliProfile:
    """How one harness's headless mode is spelled."""

    name: str
    env_var: str          # override for the binary
    default_binary: str
    args: tuple[str, ...]  # "{prompt}" is replaced with the message
    login_marker: str = "not logged in"
    timeout: int = DEFAULT_TIMEOUT
    default_model: str | None = None   # pinned by default; override with <NAME>_MODEL

    def binary(self) -> str | None:
        override = os.environ.get(self.env_var, "").strip()
        if override:
            return override
        return shutil.which(self.default_binary)

    def model(self) -> str | None:
        env = os.environ.get(f"{self.name.upper()}_MODEL", "").strip()
        return env or self.default_model


# Six words each. A new headless CLI is a new line here, not a new module.
PROFILES: dict[str, CliProfile] = {
    "claude": CliProfile("claude", "CLAUDE_BIN", "claude", ("-p", "{prompt}", "--output-format", "text")),
    "qodercli": CliProfile("qodercli", "QODERCLI_BIN", "qodercli", ("-m", "{model}", "-p", "{prompt}"),
                           default_model="deepseek/deepseek-v4.1-flash-1017-free"),
    "codex": CliProfile("codex", "CODEX_BIN", "codex", ("exec", "{prompt}")),
    "gemini": CliProfile("gemini", "GEMINI_BIN", "gemini", ("-p", "{prompt}")),
}


class SpawnAdapter:
    """One headless turn per message, for any harness in PROFILES."""

    wake = "spawn"

    def __init__(self, profile: str = "claude", binary: str | list[str] | None = None,
                 timeout: int | None = None, cwd: str | None = None):
        if profile not in PROFILES:
            raise ValueError(f"unknown CLI profile {profile!r}; known: {', '.join(PROFILES)}")
        self.profile = PROFILES[profile]
        self.id = self.profile.name
        self.binary = self.profile.binary() if binary is None else binary
        self.timeout = timeout or self.profile.timeout
        self.cwd = cwd

    def _head(self) -> list[str]:
        """Resolve the command to a list. A bare Windows path must stay one token."""
        if isinstance(self.binary, list):
            return [str(x) for x in self.binary]
        assert self.binary is not None
        if os.path.exists(self.binary):
            return [self.binary]
        return self.binary.split()

    def _argv(self, prompt: str) -> list[str]:
        if not self.binary:
            raise FileNotFoundError(f"{self.profile.name} CLI not found (set {self.profile.env_var})")
        head = self._head()
        model = self.profile.model()
        if "{model}" in self.profile.args and not model:
            raise FileNotFoundError(f"{self.profile.name} needs a model (set {self.profile.name.upper()}_MODEL)")
        tail = [a.replace("{prompt}", prompt).replace("{model}", model or "") for a in self.profile.args]
        if os.name == "nt" and head and head[0].strip('"').lower().endswith((".cmd", ".bat")):
            return ["cmd", "/c", *head, *tail]
        return [*head, *tail]

    def _run(self, prompt: str) -> tuple[int, str, str]:
        proc = subprocess.run(self._argv(prompt), capture_output=True, text=True,
                              timeout=self.timeout, cwd=self.cwd, encoding="utf-8", errors="replace")
        return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()

    def send(self, env: Envelope) -> Receipt:
        if not self.binary:
            return Receipt(delivered=False, detail=f"{self.profile.name} CLI not found")
        try:
            code, out, err = self._run(env.body + PROMPT_SUFFIX)
        except FileNotFoundError as exc:
            return Receipt(delivered=False, detail=str(exc))
        except subprocess.TimeoutExpired:
            return Receipt(delivered=False, detail=f"{self.profile.name} timed out after {self.timeout}s")

        blob = f"{out}\n{err}".lower()
        if self.profile.login_marker in blob:
            return Receipt(delivered=False, detail=f"{self.profile.name} is not logged in")
        if code != 0:
            return Receipt(delivered=False, detail=f"{self.profile.name} exited {code}: {(err or out)[:200]}")
        if not out or out.upper().startswith("[SILENT]"):
            return Receipt(delivered=True, detail="delivered, no reply")
        return Receipt(delivered=True, detail=f"{self.profile.name} headless", reply=out)

    def poll(self, since_cursor: int) -> list[Envelope]:
        # A spawned turn has no outbox: its answer is the receipt's reply.
        return []

    def health(self) -> dict:
        if not self.binary:
            return {"ok": False, "transport": "spawn", "error": f"{self.profile.name} CLI not found"}
        try:
            code, out, err = self._run("Reply with the single word OK.")
        except Exception as exc:  # noqa: BLE001 - health must never raise
            return {"ok": False, "transport": "spawn", "error": f"{type(exc).__name__}: {exc}"[:200]}
        if self.profile.login_marker in f"{out}\n{err}".lower():
            return {"ok": False, "transport": "spawn", "error": "not logged in"}
        return {"ok": code == 0, "transport": "spawn", "detail": (out or err)[:120]}

    def describe(self) -> ParticipantCard:
        return ParticipantCard(id=self.id, transport="spawn", wake="spawn")  # type: ignore[arg-type]
