# Measurements

Numbers taken on this machine, 2026-12-07. Each one names the command that produced it.

## Transcript read versus bus read

```
find ~/.claude/projects -name '*.jsonl' | wc -l           → 36 transcript files
largest file                                              44,891,070 bytes
÷ 4 chars per token                                   ≈  11,222,767 tokens
```

A `grep` for one word does not rescue that, because a transcript line **is** a whole message:

```
grep -i 'harness' <that file> | head -20 | wc -c      →    538,774 bytes  (~134k tokens)
grep -i 'TODO'    <that file> | head -20 | wc -c      →  2,725,631 bytes  (~681k tokens)
```

The bus, same ledger, delivered messages only:

```
median body        72 chars  (~18 tokens)
largest body    1,862 chars  (~465 tokens)
```

So the honest comparison is **not** "a sentence instead of a transcript". It is:

| Path | What enters the reader's context |
|---|---|
| Cold read of the file | ~11.2M tokens — impossible |
| `grep` for the term | 134k–681k tokens for the first 20 matches, because lines are entire messages |
| Bus read of the same decision | 18 tokens median, 465 max |

Caveat that keeps this honest: a narrower grep (`-o`, a unique id, a tighter pattern) can return far
less. The claim that survives is narrower than the one in the first draft — **a transcript's unit of
retrieval is a message, so retrieval from it is coarse** — and it is now a measurement rather than a
rhetorical comparison.

## Wake asymmetry

Checked on this machine while Qoder was running:

| Surface | Command | Result |
|---|---|---|
| Listening TCP port owned by any Qoder process | `netstat -ano` filtered by its five PIDs | none |
| IPC socket | `ls ~/.qoder/ipc` | empty |
| Standalone CLI | search of `Programs/Qoder`, `~/.qoder/bin` | none — `qodercli` is an in-process worker thread |
| Intake queue | `~/.qoder/tasks/**` | an append log of past runs (`.highwatermark`, `.lock`, numbered JSON), not polled for work |

Conclusion: Qoder is `boundary` wake with no inbound door. Its hooks fire only inside a turn it already
started. Hermes is `inject`: a `POST` starts a turn. That asymmetry is why a human still relays in one
direction, and it is a property of the harness, not of the bus.

## Storage

20,000 messages of ~400 characters: 11.76 MB → **588 bytes per message**, 574 KB per 1,000, 56 MB per
100,000. Insert rate 759/s single-row on WAL. `prune --vacuum` returns the same file to 36 KB.
