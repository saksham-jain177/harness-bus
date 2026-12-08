"""Spawn profiles: one headless CLI per harness, six words of config each."""

import os
import sys
import textwrap

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bus.adapters import PROFILES, QoderCliAdapter, SpawnAdapter
from bus.models import Envelope


def script(tmp_path, output: str, exit_code: int = 0):
    path = tmp_path / "fake_cli.py"
    path.write_text("# -*- coding: utf-8 -*-\n" + textwrap.dedent(f"""\
        import sys
        print({output!r})
        sys.exit({exit_code})
        """), encoding="utf-8")
    return [sys.executable, str(path)]


def test_qoder_profile_uses_print_mode(tmp_path):
    a = QoderCliAdapter(binary=script(tmp_path, "fine"))

    argv = a._argv("hello")

    assert "-p" in argv
    assert "hello" in argv


def test_every_profile_names_a_binary_and_an_env_override():
    for name, profile in PROFILES.items():
        assert profile.name == name
        assert profile.default_binary
        assert profile.env_var.endswith("_BIN")
        assert "{prompt}" in " ".join(profile.args)


def test_a_new_headless_cli_is_a_profile_not_a_module(tmp_path):
    profiles_before = len(PROFILES)
    a = SpawnAdapter("qodercli", binary=script(tmp_path, "ok"))
    assert a.id == "qodercli"
    assert len(PROFILES) == profiles_before  # no module was added


def test_unknown_profile_is_refused():
    try:
        SpawnAdapter("not-a-harness")
    except ValueError as exc:
        assert "known" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_qoder_not_logged_in_is_undelivered(tmp_path):
    a = QoderCliAdapter(binary=script(tmp_path, "Not logged in - Please run /login"))

    r = a.send(Envelope(body="hi", sender="hermes", recipient="qoder"))

    assert not r.delivered
    assert "not logged in" in r.detail


def test_reply_is_returned_verbatim(tmp_path):
    a = QoderCliAdapter(binary=script(tmp_path, "REVIEWED: looks fine"))

    r = a.send(Envelope(body="review this", sender="hermes", recipient="qoder"))

    assert r.delivered
    assert r.reply == "REVIEWED: looks fine"


def test_missing_qoder_binary_is_reported(tmp_path):
    a = QoderCliAdapter(binary="")

    r = a.send(Envelope(body="hi", sender="hermes", recipient="qoder"))

    assert not r.delivered
    assert "not found" in r.detail
