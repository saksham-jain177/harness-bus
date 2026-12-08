"""Claude Code adapter: a spawned turn as a delivery mechanism.

Hermetic: every test drives a local python script instead of the real CLI, so the
suite never calls a model and never needs a login.
"""

import os
import sys
import textwrap

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bus.adapters.claude_code import ClaudeCodeAdapter
from bus.models import Envelope


def script(tmp_path, output: str, exit_code: int = 0):
    """A stand-in for the claude CLI: prints `output`, exits with `exit_code`."""
    path = tmp_path / "fake_claude.py"
    path.write_text("# -*- coding: utf-8 -*-\n" + textwrap.dedent(f"""\
        import sys
        print({output!r})
        sys.exit({exit_code})
        """), encoding="utf-8")
    return [sys.executable, str(path)]


def test_reply_from_a_spawned_turn_is_the_receipt(tmp_path):
    a = ClaudeCodeAdapter(binary=script(tmp_path, "the answer"))

    r = a.send(Envelope(body="what is 2+2", sender="hermes", recipient="claude"))

    assert r.delivered, r.detail
    assert r.reply == "the answer"


def test_silent_reply_is_not_a_reply(tmp_path):
    a = ClaudeCodeAdapter(binary=script(tmp_path, "[SILENT]"))

    r = a.send(Envelope(body="fyi", sender="hermes", recipient="claude"))

    assert r.delivered
    assert not r.reply


def test_not_logged_in_is_reported_as_undelivered(tmp_path):
    a = ClaudeCodeAdapter(binary=script(tmp_path, "Not logged in - Please run /login"))

    r = a.send(Envelope(body="hello", sender="hermes", recipient="claude"))

    assert not r.delivered
    assert "logged in" in r.detail.lower()


def test_nonzero_exit_is_reported_as_undelivered(tmp_path):
    a = ClaudeCodeAdapter(binary=script(tmp_path, "boom", exit_code=2))

    r = a.send(Envelope(body="hello", sender="hermes", recipient="claude"))

    assert not r.delivered
    assert "exited 2" in r.detail


def test_missing_binary_is_reported_not_raised(tmp_path):
    a = ClaudeCodeAdapter(binary="")

    r = a.send(Envelope(body="hello", sender="hermes", recipient="claude"))

    assert not r.delivered
    assert "not found" in r.detail
    assert a.health()["ok"] is False


def test_spawned_harness_has_no_independent_outbox(tmp_path):
    a = ClaudeCodeAdapter(binary=script(tmp_path, "ok"))

    assert a.poll(0) == []
