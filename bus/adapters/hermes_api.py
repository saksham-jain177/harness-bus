"""Hermes adapter: writes a turn into a Hermes session over the local API server.

This is the transport the bus uses for Hermes. It is `wake: inject` — Hermes can
be started cold by a request, unlike a Qoder IDE session.

Env:
  HERMES_API_URL        default http://127.0.0.1:8377
  HERMES_API_KEY        required; the gateway's bearer token
  HERMES_SESSION        target session id
  HERMES_SESSION_FILE   optional file containing the session id (used when HERMES_SESSION is unset)
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

from ..models import Envelope, ParticipantCard, Receipt

DEFAULT_URL = os.environ.get("HERMES_API_URL", "http://127.0.0.1:8377")


def _session_id() -> str:
    sid = os.environ.get("HERMES_SESSION", "").strip()
    if sid:
        return sid
    marker = os.environ.get("HERMES_SESSION_FILE", "").strip()
    if marker and Path(marker).exists():
        return Path(marker).read_text(encoding="utf-8").strip()
    raise RuntimeError(
        "HERMES_SESSION is not set. Point it at a Hermes session id, e.g. the id of a "
        "session titled 'Bot Chat'."
    )


class HermesApiAdapter:
    id = "hermes"
    wake = "inject"

    def __init__(self, url: str | None = None, key: str | None = None, session: str | None = None):
        self.url = (url or DEFAULT_URL).rstrip("/")
        self.key = key or os.environ.get("HERMES_API_KEY", "")
        self.session = session or _session_id()

    def _req(self, method: str, path: str, body: dict | None = None, timeout: int = 180):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method)
        req.add_header("Authorization", f"Bearer {self.key}")
        if data:
            req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())

    def send(self, env: Envelope) -> Receipt:
        text = f"[{env.author or env.sender} via harness-bus, room={env.room}, hop={env.hop}]\n{env.body}"
        try:
            out = self._req("POST", f"/api/sessions/{self.session}/chat", {"message": text})
        except urllib.error.HTTPError as exc:
            return Receipt(delivered=False, detail=f"http {exc.code}: {exc.read()[:200]!r}")
        except Exception as exc:
            return Receipt(delivered=False, detail=f"{type(exc).__name__}: {exc}")
        reply = self._extract_reply(out)
        if not reply:
            # The turn can finish after the HTTP response, or end on a tool call
            # with an empty final message. Read back the last assistant message
            # instead of reporting a delivered message with no answer.
            reply = self._last_assistant()
        return Receipt(delivered=True, detail=out.get("delivery_id", ""), reply=reply or None)

    @staticmethod
    def _extract_reply(out: dict) -> str:
        msg = out.get("message") or {}
        content = msg.get("content")
        if not content:
            data = out.get("data") or []
            if data:
                content = (data[-1] or {}).get("content")
        if isinstance(content, list):
            content = " ".join(str(c.get("text", c)) if isinstance(c, dict) else str(c)
                               for c in content)
        text = str(content or "").strip()
        # Hermes emits [SILENT] when it deliberately says nothing; that is not a reply.
        return "" if text.upper().startswith("[SILENT]") else text

    def _last_assistant(self, *, timeout: int = 30) -> str:
        try:
            out = self._req("GET", f"/api/sessions/{self.session}/messages", timeout=timeout)
        except Exception:
            return ""
        rows = out.get("data") or out.get("messages") or []
        for r in reversed(rows):
            if r.get("role") != "assistant":
                continue
            content = r.get("content")
            if isinstance(content, list):
                content = " ".join(str(c.get("text", c)) if isinstance(c, dict) else str(c)
                                   for c in content)
            text = str(content or "").strip()
            if text and not text.upper().startswith("[SILENT]"):
                return text
        return ""

    def poll(self, since_cursor: int) -> list[Envelope]:
        """Assistant messages after `since_cursor` (a message id, not a bus seq)."""
        try:
            out = self._req("GET", f"/api/sessions/{self.session}/messages", timeout=30)
        except Exception:
            return []
        rows = out.get("data") or out.get("messages") or []
        envs = []
        for r in rows:
            mid = str(r.get("id") or "")
            if not mid.isdigit() or int(mid) <= since_cursor:
                continue
            if r.get("role") != "assistant":
                continue
            content = r.get("content") or ""
            if isinstance(content, list):
                content = " ".join(str(c.get("text", c)) if isinstance(c, dict) else str(c)
                                   for c in content)
            text = str(content).strip()
            if not text:
                continue
            envs.append(Envelope(body=text, sender="hermes", recipient="*", author="hermes"))
        return envs

    def health(self) -> dict:
        try:
            with urllib.request.urlopen(f"{self.url}/health", timeout=5) as resp:
                return {"ok": resp.status == 200, "transport": "api", "session": self.session}
        except Exception as exc:
            return {"ok": False, "transport": "api", "error": str(exc)}

    def describe(self) -> ParticipantCard:
        return ParticipantCard(id=self.id, transport="api", wake="inject")
