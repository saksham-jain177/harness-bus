"""The review handoff: message shape, truncation, and hook safety."""

import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import importlib.util

_spec = importlib.util.spec_from_file_location(
    "review", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "review.py")
)
review = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(review)


def _repo(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    run = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True,
                                    capture_output=True, text=True, env={**os.environ, **env})
    run("init", "-q")
    (repo / "a.py").write_text("x = 1\n")
    run("add", "-A")
    run("commit", "-q", "-m", "add a")
    return repo


def test_body_addresses_the_sender_not_the_reviewer(tmp_path):
    repo = _repo(tmp_path)
    body, subject = review.build_body(str(repo), "HEAD", "qoder", "review", "hermes")

    assert subject.startswith("add a")
    assert 'to="hermes"' in body          # the review comes back to us
    assert 'room="review"' in body
    assert "a.py" in body
    assert "reply_to=<this msg_id>" in body


def test_body_is_truncated_below_the_limit(tmp_path):
    repo = _repo(tmp_path)
    # 200 files -> the file list alone would exceed the cap
    for i in range(200):
        (repo / f"f{i}.py").write_text("pass\n")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "many"],
                   check=True, env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"})

    body, _ = review.build_body(str(repo), "HEAD", "qoder", "review", "hermes")
    assert len(body) <= review.BODY_LIMIT
    assert "truncated" in body


def test_install_hook_refuses_to_clobber_an_existing_hook(tmp_path):
    repo = _repo(tmp_path)
    hook = repo / ".git" / "hooks" / "pre-push"
    hook.write_text("#!/bin/sh\necho mine\n")

    with pytest.raises(SystemExit):
        review.install_hook(str(repo))
    assert "echo mine" in hook.read_text()


def test_install_hook_is_idempotent_for_its_own_hook(tmp_path):
    repo = _repo(tmp_path)
    first = review.install_hook(str(repo))
    second = review.install_hook(str(repo))

    assert first == second
    assert "bin/review.py" in open(second, encoding="utf-8").read()
