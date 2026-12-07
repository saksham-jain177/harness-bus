"""Hand a commit to another harness for review, over the bus.

The bus carries text and pointers, not diffs. Pasting a diff into a message is how
you get a reviewer that argues about a truncated hunk, so this sends the shape of
the change -- commit metadata, diffstat, numstat, the changed file list -- plus
the instruction to read the files at that commit and answer by `bus_post`.

    python bin/review.py --repo F:/Projects/harness-bus
    python bin/review.py --repo . --sha 3f981b3 --to qoder --room review
    python bin/review.py --repo . --install-hook      # pre-push posts a request

The reply convention is in the message body itself: reply_to the msg_id, room
`review`, cite file:line. Nothing in this script interprets the answer.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from bus.models import Envelope  # noqa: E402
from bus.store import Store  # noqa: E402

DEFAULT_DB = os.environ.get("BUS_DB", os.path.join(ROOT, "bus.db"))
BODY_LIMIT = 3500

HOOK = """#!/bin/sh
# Post a review request for HEAD over the bus, then let the push continue.
# Installed by bin/review.py --install-hook; remove this file to disable.
python "{{script}}" --repo "$(git rev-parse --show-toplevel)" --sha "$(git rev-parse HEAD)" --quiet || true
exit 0
"""


def git(repo: str, *args: str) -> str:
    out = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if out.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {out.stderr.strip()[:300]}")
    return out.stdout


def build_body(repo: str, sha: str, to: str, room: str, reply_to: str) -> tuple[str, str]:
    subject = git(repo, "log", "-1", "--format=%s", sha).strip()
    author = git(repo, "log", "-1", "--format=%an <%ae> %ar", sha).strip()
    stat = git(repo, "show", "--no-color", "--stat=100,20", "--format=", sha).strip()
    numstat = git(repo, "show", "--numstat", "--format=", sha).strip()
    files = [ln.split("\t")[-1] for ln in numstat.splitlines() if ln.strip()]

    added = sum(int(p[0]) for p in (ln.split("\t")[:2] for ln in numstat.splitlines() if ln.strip()) if p[0].isdigit())
    removed = sum(int(p[1]) for p in (ln.split("\t")[:2] for ln in numstat.splitlines() if ln.strip()) if p[1].isdigit())

    body = f"""Review request: {subject}
repo {repo}
commit {sha}
author {author}
churn +{added}/-{removed} across {len(files)} files

Diffstat:
{stat}

Changed files (read these at {sha[:7]}):
""" + "\n".join(f"  {f}" for f in files[:60]) + f"""

How to answer: read the code at that commit with your own tools, then call
bus_post with to="{reply_to}", room="{room}", reply_to=<this msg_id>,
and a body that cites file:line for each finding. Grade each finding
blocker / major / minor / nit. If the change is clean, say so in one line --
do not invent findings to look useful.
"""
    if len(body) > BODY_LIMIT:
        tail = "\n[truncated: read the commit for the rest]\n"
        body = body[: BODY_LIMIT - len(tail)] + tail
    return body, subject


def install_hook(repo: str) -> str:
    hooks = os.path.join(repo, ".git", "hooks")
    if not os.path.isdir(hooks):
        raise SystemExit(f"not a git repo (no .git/hooks): {repo}")
    path = os.path.join(hooks, "pre-push")
    if os.path.exists(path) and "bin/review.py" not in open(path, encoding="utf-8", errors="ignore").read():
        raise SystemExit(f"refusing to overwrite an existing pre-push hook: {path}")
    script = os.path.abspath(__file__)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(HOOK.replace("{{script}}", script))
    try:
        os.chmod(path, 0o755)
    except OSError:
        pass
    return path


def main() -> int:
    ap = argparse.ArgumentParser(prog="review", description="Ask another harness to review a commit")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--sha", default="HEAD")
    ap.add_argument("--to", default="qoder", help="who reviews"
                    )
    ap.add_argument("--as", default="hermes", dest="reply_to", help="who the review comes back to")
    ap.add_argument("--room", default="review")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--install-hook", action="store_true", help="write .git/hooks/pre-push in --repo")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    repo = os.path.abspath(args.repo)
    if args.install_hook:
        path = install_hook(repo)
        print(f"pre-push hook written: {path}")
        return 0

    sha = git(repo, "rev-parse", args.sha).strip()
    body, subject = build_body(repo, sha, args.to, args.room, args.reply_to)

    store = Store(args.db)
    try:
        env = Envelope(body=body, room=args.room, sender="hermes", recipient=args.to, author="hermes")
        res = store.append(env)
        if not args.quiet:
            print(f"seq {res.seq}  msg_id {env.msg_id}  -> {args.to}  room {args.room}")
            print(f"'{subject}'  {datetime.now().isoformat(timespec='seconds')}")
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
