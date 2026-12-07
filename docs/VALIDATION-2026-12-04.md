# Validation Pass 2 — Qoder × Hermes Interop

**Date:** 2026-12-04 (IST)
**Scope:** Second, adversarial validation of the first proposal. No installs, no config changes, no implementation.
**Evidence base:** local Hermes source (`plugins/platforms/a2a/`, `acp_adapter/`), local test run, Qoder docs (ACP / SDK / hooks / cross-session / cloud agents / CLI reference), npm + PyPI metadata, acpx docs/source, a2a-adapter source.

---

## 0. What changed from the first report

Four things were wrong or underspecified. Corrected here:

| First report said | Evidence says |
|---|---|
| "MCP inbox is the inbound channel" | **MCP cannot wake an agent.** It is a tool the model chooses to call. The real wake path is Qoder **hooks** (`Stop` exit 2 / `asyncRewake` exit 2) and, for Hermes, A2A's live-session injection. MCP is demoted to a reply/read surface. |
| "Qoder harness = `qoder --acp`" | Only the **local** harness. Qoder has three runtimes: local CLI/SDK (ACP-capable), the IDE app (no programmatic API), and **Cloud Agents** (a separate HTTP API runtime, not ACP). |
| "Qoder adapter on `qoder-agent-sdk` (Python)" | **The Python SDK has no Windows wheel.** Files on PyPI 1.0.18: macOS arm64/x64, manylinux x86_64/aarch64, musllinux x86_64/aarch64 — no `win_amd64`. On this machine the Python SDK path is unavailable. |
| "Extend a2a-adapter / fork it" | `register_adapter(name)` is a public extension point: a third-party package can register an adapter with **no fork**. a2a-adapter is the A2A *edge*, not the bus. Forking buys nothing. |

Also newly discovered, and central: **Qoder already ships a cross-session bus** — beta, macOS/Linux only, same user, Unix domain sockets, `/peers` + `SendMessage`, messages delivered into the peer's *next turn*, `security.crossSessionInbound = accept|hold|refuse`. It proves the pattern and, at the same time, proves the gap: it reaches only Qoder sessions, on only two operating systems.

---

## 1. Is the "Qoder Agent Harness" the same thing as `qoder --acp`?

**No — three runtimes, one of which speaks ACP.**

| Runtime | Programmatic surface | Same engine? | Addressable from Hermes? |
|---|---|---|---|
| **Local CLI / Agent SDK** (`qoder`, `qodercli`) | `--acp` (ACP server, stdio) · `-p -o stream-json` · `--input-format stream-json` · SDK (TS/Py/Java) | Yes — SDK docs: "opens the Harness behind the Qoder product family in SDK form"; CLI blog: shares account, quotas, configuration with the IDE | **Yes.** |
| **IDE app** | None documented. "Remote control" is device-level (phone/web/another PC controls a device), not an API; conversations stay on the executing device | Same product family, same config/memory files | **No.** |
| **Cloud Agents** | `POST /api/v1/cloud/agents`, `/environments`, `/sessions`, `/sessions/{id}/events`, SSE stream with `Last-Event-ID` replay, multiagent coordinator + Session Threads, vaults, schedules | **No.** Separate runtime in Qoder's cloud sandbox; external session storage is explicitly "cannot be combined with … the experimental Cloud Agent runtime" | Yes, but via HTTP, and not the local harness. |

Consequences that matter for design:

- An A2A adapter built on ACP reaches **the local harness only** — file edits run on this machine, sessions are local, quotas are the CLI's.
- A Qoder IDE session cannot be adopted by an external process. It can only be *driven by a human* through remote control.
- The Cloud Agents API is the only *server-shaped* Qoder surface. It is a legitimate alternative backing for an A2A adapter (Qoder-as-a-cloud-worker), but it is a different product with different semantics — do not conflate it with "Qoder on my machine".
- Verified capability parity for ACP vs CLI: built-in tools, subagents, MCP (stdio/SSE/HTTP), permissions, context compression, multimodal, IDE-provided fs/terminal. So ACP is a faithful remote control of the local harness, minus the TUI.

**Verdict on the user's question:** ACP is compatible with the local Agent Harness; it is not a path to the IDE harness or the cloud runtime. If the POC is "Hermes asks Qoder to do repo work on this machine", ACP/CLI is correct. If it is "talk to the Qoder I have open in the IDE", the honest answer is no such API exists.

---

## 2. Conceptual proof: Qoder exposed as an A2A agent

Three implementations, tested conceptually against documented surfaces:

**A. ACP-host adapter (recommended on Windows).**
```
A2A client (Hermes) --message/send--> [adapter]
[adapter] --spawn/attach--> acpx --cwd R qoder -s <session> --format json "…"
                        <-- NDJSON ACP session/update (agent_message_chunk, tool_call, permission)
[adapter] --> A2A task result / SSE artifactUpdate
```
- `acpx` is a real ACP client binary *and* a library: `package.json` exports `./runtime`, `./flows`, `./agent-registry`; `--format json` emits raw ACP JSON-RPC NDJSON; `sessions new/ensure/history/export/import`; `-s` named sessions; `--no-wait` queues into a warm owner; `--approve-all|--approve-reads|--deny-all`; `--cwd`, `--mcp-config`.
- Persistent session without holding a process open: acpx's *warm session owner* design keeps one owner process per session in the background with single-writer serialization and crash reclamation. That is precisely the "resident host" an A2A adapter needs.
- Agent Card `skills` can be generated from Qoder's slash-command/subagent inventory; `contextId` maps to the acpx session name.

**B. CLI-process adapter (zero Node dependency).**
`qoder -p "<prompt>" -o stream-json --session-id <uuid> [--resume <uuid>] [--max-turns N] [--permission-mode …]`.
Session continuity across processes is documented (`--session-id`, `--resume`, `--continue`, `--fork-session`; `--no-session-persistence` exists, so persistence is on by default). Parses line-delimited JSON events. Cheapest possible adapter: subprocess + JSON parse, works on any OS where `qoder` exists.

**C. SDK adapter (richest, but not on Windows for Python).**
Python `qoder-agent-sdk`: `QoderSDKClient`, `session_id` caller-assigned, `resume`, `fork_session`, `session_store` (external mirror), approval callbacks, in-process MCP. TS SDK (`@qoder-ai/qoder-agent-sdk`, Node 18+, `v1.0.61`) has no `os`/`cpu` restriction and is the viable SDK on Windows. Both are licensed under the **Qoder Product Service Terms**, not an OSI license.

**A2A shape of all three:** adapter implements `BaseA2AAdapter` (`invoke`, optional `stream`), emits an Agent Card, and maps `contextId → qoder session`. `a2a-adapter` already does card/JSON-RPC/task-store/streaming/push for you; you supply ~150 lines of Qoder-specific code.

---

## 3. Hermes native A2A: both directions, no wrapper

Read from `plugins/platforms/a2a/` (2,641 lines) and executed its tests.

**Inbound (others → Hermes).** Stdlib `http.server` on a daemon thread; JSON-RPC `message/send`, `message/stream` (SSE), `tasks/get|list|cancel|subscribe`, `tasks/pushNotificationConfig/*` (+ legacy `set` names). Tasks are injected through the normal `MessageEvent → handle_message` path keyed by `contextId`, so the answering agent is the live one with its memory and tools — not a clone. Per-context FIFO futures prevent cross-talk. `[INPUT_REQUIRED]` → `TASK_STATE_INPUT_REQUIRED`.

**Outbound (Hermes → others).** `a2a_discover`, `a2a_call(agent, message, context_id?)`, `a2a_list`, `a2a_history`, `a2a_orchestrate(capability, mode=all|first|best)`. Peers from `config.yaml → a2a_agents` or a raw URL.

**Not wrappers, but gates:** A2A is a plugin with `kind: platform`, zero core edits. Today on this machine it is **not enabled**: `a2a` toolset shows `✗ disabled`, nothing listens on `:9900`, and `gateway.platforms.a2a` is absent. Enabling is two config lines plus `hermes tools enable a2a`.

**Hard limits worth designing around:**
- JSON-RPC binding only. No gRPC, no HTTP+JSON binding. Card advertises exactly that.
- No `tenant`, no extended Agent Card, no state-transition history.
- `tasks/cancel` marks canceled and drops the reply but **cannot abort an in-flight turn**.
- Streaming only for local agents (`streaming=bool(agent.local)`).
- Forwarded profile sessions from before the ownership cutover return `runtime_coordination_required`; no automatic migration. Historical titles cannot be adopted.
- Anti-loop cap 5 turns per context (max 20) — good default, and it will silently end a long ping-pong. Raise deliberately for a demo, never globally.

**Test evidence (run today, this venv):**
`tests/plugins/test_a2a_plugin.py`, `test_a2a_phase23.py`, `tests/gateway/test_session_a2a.py` → **159 passed, 4 failed**. All 4 failures are in `test_session_a2a.py`, whose async tests cannot run because this venv lacks `pytest-asyncio` (`PytestUnknownMarkWarning: Unknown pytest.mark.asyncio`, "You need to install a suitable plugin for your async framework"). Environmental, not a product failure — but it means the forwarded-profile async paths are **unverified on this machine**, and the POC must not depend on forwarded-profile sessions.

**Result: both directions work with no custom wrapper. The only missing piece is turning the platform on.**

---

## 4. Challenging the MCP inbox: how does anything actually wake?

MCP is pull-only. A tool call happens because the model decided to make it. There is no server→model push in MCP. So an "inbox tool" is a mailbox the agent checks when it feels like it — not a wake mechanism. Three real mechanisms exist, and they differ per harness:

| Harness | Wake mechanism | Delivery timing | Evidence |
|---|---|---|---|
| **Hermes** | Inbound A2A injects into the live gateway session; push callbacks on terminal transition (HMAC-SHA256 `X-A2A-Signature`, SSRF-guarded) | Immediate (session turn) | `plugins/platforms/a2a/adapter.py`, `DESIGN.md` |
| **Qoder (session open)** | `Stop` hook: exit 2 → stderr injected as a message and the agent continues. `asyncRewake: true`: background hook, exit 2 → CLI builds a system reminder and **wakes the model**. `SessionStart` / `UserPromptSubmit` → `hookSpecificOutput.additionalContext`. `http` hook type POSTs event JSON to a URL. | **Next turn** (matches Qoder's own cross-session semantics) | `docs.qoder.com/cli/hooks.md` |
| **Qoder (cold)** | Nothing. The bus must spawn `qoder -p` / `session/new`. Qoder daemon mode exists but is driven by the Qoder mobile app, not an open protocol | Bus-initiated only | `cli/remote-control.md` |
| **Claude Code / Codex** | hooks + `-p`/app-server respectively | next turn | docs |
| **Any MCP-only agent** | none | pull only | MCP spec |

**So the honest architecture is:**

1. **Wake = hooks (Qoder) or A2A inbound (Hermes).** The Qoder integration is a *hook script that long-polls the bus and exits 2 when a message is waiting* — Qoder's documented purpose for `asyncRewake` is exactly "useful for long-running checks". Configure it on `Stop` (fires when the agent finishes a turn) so a reply never sits unseen, and on `SessionStart` to deliver backlog.
2. **Reply/send = MCP tools** (`bus_post`, `bus_inbox`). Registered either with `qoder mcp add` (stdio/SSE/HTTP) or by the bus exposing a streamable-HTTP MCP endpoint. This is also how Claude Code and Codex join with zero custom code.
3. **Routing = A2A.** The bus is an A2A peer to Hermes and an A2A server for remote peers.
4. **Cold start = the bus owns the process** (`qoder -p` or `acpx … sessions new`), because a harness that is not running cannot be woken.

That ordering survives the challenge: MCP is not the wake path, hooks are; MCP is the universal *send* path.

**Residual unknown that must be tested before anything else:** *do Qoder hooks fire in headless `-p` mode?* Hooks are documented around sessions and the TUI; `Stop`/`SessionStart` in a one-shot print run may never fire. If they don't, the wake path requires a persistent interactive/ACP session owned by the bus (acpx warm owner), and the "cheap CLI adapter" variant loses initiation. This is the single highest-risk assumption in the design and it is a 5-minute test.

---

## 5. Persistent cross-harness conversations

Three stores exist; none may be treated as the source of truth.

| Layer | Store | Key | Notes |
|---|---|---|---|
| Canonical | Bus ledger (append-only JSONL + SQLite index) | `conversation_id` | Written only by the bus. Survives harness restarts, reinstall, model swap. |
| Hermes | SessionDB + `~/.hermes/a2a_conversations/<context>.jsonl` | `a2a-{context_id}` | Persisted outside compaction — the only reason A2A history survives `/compact`. |
| Qoder | `~/.qoder` session files (or external `session_store` mirror) | `session_id` UUID | `resume`, `fork_session`, caller-assigned IDs; external mirror is TS/Python only, subprocess transport only, best-effort writes, opaque entries. |

**Mapping:** `conversation_id == A2A contextId == bus key`. Table `(conversation_id, harness, native_session_id, cwd, policy_snapshot, last_turn)`.

**Continuity policy (the part that actually matters):**
- Switching harness **must not** replay the full transcript. Inject a bounded digest: last N turns verbatim + a summary of earlier turns + open tasks/files touched. Otherwise every hop doubles token cost and blows the target's context window. This is the same conclusion SuperQode reaches ("bounded context handoffs").
- Fork, don't migrate, when the target harness cannot resume: `qoder --fork-session` / SDK `fork_session=True` preserves the original for audit.
- Write-back is one-way: harness → bus ledger (append), bus → harness (digest only). Never let two harnesses own the same native session; the per-conversation lock is in the bus.
- Compaction events are first-class: Qoder `PreCompact`/`PostCompact` hooks, Hermes compaction pipeline. On `PostCompact`, snapshot the summary into the ledger so the next harness sees what was lost.

**Failure mode to design for:** a conversation resumed in Qoder after Hermes compacted will contain a digest of a summary. That is expected and must be visible in the transcript as a `[handoff]` marker, not silently blended into the agent's own words.

---

## 6. Extend a2a-adapter, or build a small independent component?

**Neither, exactly: depend on it, extend it without forking, and build the bus separately.**

| Capability | a2a-adapter (0.4.7, Apache-2.0, Py≥3.11) | Bus (new) |
|---|---|---|
| A2A server, Agent Card, JSON-RPC, task lifecycle, SSE, push | ✅ | reuse |
| Adapter base class + loader + tests | ✅ (`BaseA2AAdapter`, `load_adapter`, `register_adapter`) | reuse |
| Third-party adapter without fork | ✅ `@register_adapter("qoder")` | — |
| Qoder harness invocation | ❌ | write (~150 lines) |
| Wake / next-turn delivery | ❌ | hooks + poller |
| MCP inbox / send tools | ❌ | write |
| Conversation ledger + session map | ❌ | write |
| Routing across >1 peer, loop guard, policy | partial (`serve_agent` only) | write |
| Windows-tested | unknown; adapters are subprocess wrappers | must test |

**Why not fork:** `CONTRIBUTING.md` explicitly welcomes new adapters; `adapter_request.md` is an issue template for exactly this; the registry is a supported extension point. A fork inherits daily upstream churn (repo pushed today, 3-week-old org) with zero benefit. A standalone `a2a-adapter-qoder` package that imports `register_adapter` gets discovered by `load_adapter({"adapter": "qoder"})` and stays independently versioned.

**Why not put the bus inside a2a-adapter:** it would invert the project's purpose (one agent per server, no routing, no inbox), and every bus feature would become a PR negotiation with a fast-moving upstream.

**Why not the `HermesAdapter`:** it imports `run_agent.AIAgent` and writes Hermes's SessionDB directly — internal-API coupling. Hermes already speaks A2A natively. Use the network interface, not the Python internals. (Keep the adapter in the comparison only as evidence that the ecosystem pattern exists.)

**Net split:** ~150 lines Qoder adapter (upstream-shaped, publishable), ~700–900 lines bus (ledger, router, A2A edge, HTTP inbox, hook poller, policy, audit), plus config snippets for Hermes/Qoder/Claude/Codex. That is small enough to finish and maintain.

---

## 7. Licensing, maintenance, security, Windows

**Licensing**
- A2A Apache-2.0; ACP Apache-2.0 (pre-1.0, expect breakage); acpx MIT; a2a-adapter Apache-2.0; openagents Apache-2.0; Hermes plugin ships with Hermes.
- **Qoder SDK: `SEE LICENSE IN LICENSE` on npm, and PyPI text = "Use of this software is governed by the Qoder Product Service Terms … https://qoder.com/product-service". Not open source.** Shipping an adapter that *requires* it means your repo's license cannot extend to Qoder's runtime, and redistributing the SDK/wheels is not permitted by default. Keep it an optional extra with a clear notice; never vendor the SDK.
- Apache-2.0 for the bus is the safer choice than MIT: it matches A2A/ACP/acpx/a2a-adapter and carries an explicit patent grant. MIT's only advantage is brevity.

**Maintenance**
- a2a-adapter: young org (created 2026-06-24 for hybro; adapter repo 2025-11-15), 109★, 19 forks, pushed today, 3 open issues. Pin a version; isolate its imports in one module.
- acpx: 3.5k★, pre-1.0, 0.23.0, node ≥22.13, aggressive churn (design docs dated 2026-02..04). Pin; wrap behind one module.
- A2A v1.0 stable, AAIF-governed. ACP pre-1.0, Zed+JetBrains co-stewarded.
- Qoder: closed roadmap; ACP/SDK are recent additions (CLI public beta). Anything built on them can be changed unilaterally. Mitigation: two interchangeable Qoder backends (CLI stream-json, ACP) behind one adapter interface.

**Security**
- ACP grants the agent the user's privileges; permission callbacks are cooperative, **not a sandbox** (Zed and goose both say so). Qoder `bypass_permissions`/`--yolo` disables checks entirely.
- Qoder cross-session messaging: isolation rests on filesystem permissions; the sender's name is self-reported and unverified; "any process already running as you could present itself as any peer". The bus must not inherit that model — it needs per-peer tokens, not names.
- Hermes A2A already does this well: per-peer tokens → authenticated identity, constant-time compare, injection defanging, outbound credential redaction, rate limit, anti-loop, audit JSONL, SSRF-guarded push. Copy the shape.
- Data egress: local Qoder CLI sends prompts + inference context to Qoder's model service; Cloud Agents go further (repo access via GitHub authorization, cloud VMs). The bus needs a per-harness classification gate before it fans out 100x/NDA context. Non-optional.
- Supply chain: `npx -y tinyfish…` style one-liners demonstrate how easily a bus becomes an execution vector. Pin adapter versions; no `npx latest` in the bus.

**Windows (this machine, Windows 11 + git-bash)**
- Qoder CLI: supported (Windows Terminal recommended), **amd64 only, arm64 unsupported**; native installer preferred, npm path slower. `qoder` not currently on PATH here; `~/.qoder` exists from the IDE.
- **Qoder Python SDK: no Windows wheel → unusable here.** TS SDK is the SDK path on Windows; otherwise process-based CLI.
- Qoder cross-session messaging: **macOS/Linux only** (Unix domain sockets).
- Qoder hooks: `shell: "powershell"` supported; exec form cannot run `.bat/.cmd` directly (`cmd.exe /c` needed) — relevant when spawning from Python.
- Java SDK external sessions on Windows need `SeCreateSymbolicLinkPrivilege` — another reason not to choose Java.
- Hermes A2A: stdlib `http.server`, no Windows issue. Hermes ACP server: stdio, no issue.
- Python `subprocess` spawning a `.cmd` shim requires `shell=True` or `cmd /c`; prefer the native `qoder.exe` installer to avoid it. `a2a-adapter`'s CLI adapters spawn executables directly, so this bites on day one if you use the npm shim.

---

## 8. Can new harnesses be added by installing adapters?

Yes, if the seam is **transport family**, not vendor. The bus core never learns a harness name.

| Harness | Transport | New code | What it needs |
|---|---|---|---|
| Hermes | A2A (native, both ways) + MCP | none | `gateway.platforms.a2a.enabled`, `hermes tools enable a2a`, peer token |
| Qoder (local) | ACP / stream-json + hooks | adapter + hook script | `qoder` CLI, PAT, `qoder mcp add`, `settings.json` hooks |
| Claude Code | MCP + `-p`/Agent SDK + hooks | none | `claude mcp add`, hook config |
| Codex | MCP + app-server | none | config |
| DeepSeek Harness | local HTTP `:59187` | tiny adapter | auth-gated local API |
| OpenBot | file/SQLite relay | relay adapter | reads `openbot.db`, DB-backed inbox |
| Future A2A agent | A2A | none | Agent Card + token |

N+M is real here: adding a harness means picking one of five transports and writing config. The bus's only requirement of a peer is "has an inbox and can send" — and for any harness that is an MCP client, the bus supplies both.

---

## 9. Minimal Hermes × Qoder POC plan (Windows-feasible)

Nothing here is run yet. Order matters: each step kills the next if it fails.

**P0 — De-risk in 30 minutes (no bus code).**
1. Install Qoder CLI natively (`irm https://qoder.com/install.ps1 | iex`), `qoder --version`, `qoder login` (or PAT).
2. `qoder -p "print hello" -o stream-json` → confirm JSONL events.
3. `qoder -p "remember 42" -o stream-json --session-id t-1` then `qoder -p "what number?" -o stream-json --resume t-1` → confirm cross-process continuity.
4. **Hook-in-headless test:** register a `Stop` hook writing a file; run `qoder -p "say hi"`. Does the hook fire? Repeat with `SessionStart`. This decides whether wake works without a persistent session.
5. `acpx qoder sessions new` + `acpx qoder -s <name> "…"` on Windows → confirms the warm-owner/ACP path and how `qoder.exe` vs `qoder.cmd` behaves.
6. Enable Hermes A2A on loopback, `a2a_cli`/curl the Agent Card, one `message/send`, one `a2a_call` out.

**P1 — Bus v0 (2–3 days).** SQLite envelope store, `/post` + `/inbox` HTTP, A2A client (JSON-RPC `message/send`), per-peer token, audit JSONL, loop cap, session map. No UI, no planner.

**P2 — Hermes → Qoder (1–2 days).** `QoderAdapter(BaseA2AAdapter)` over `stream-json` (fallback to acpx). Hermes `a2a_call(qoder, msg, context_id)` → adapter spawns/resumes Qoder by `session_id = uuid5(context_id)` → returns text. Acceptance: second call with the same `contextId` continues the same Qoder session (assert `session_id` in Qoder's init event and the model recalling turn-1 content).

**P3 — Qoder → Hermes (1–2 days).** `qoder mcp add bus` (stdio or HTTP) + `Stop` hook poller (`asyncRewake`, exit 2). Acceptance: a Qoder session, with no Hermes prompt, posts `bus_post(to="hermes")`; Hermes replies via A2A; the hook injects the reply on Qoder's next turn; one `conversation_id` in the ledger holds both turns.

**P4 — Generalize (1 week).** Entry-point adapters, `harness-bus doctor`, Claude Code + DSH + OpenBot configs, publish Apache-2.0 with P0 transcripts as evidence, and open the `a2a-adapter` adapter-request issue with the working package.

**Pass/fail per phase, not per feature.** If P0 step 4 fails (hooks don't fire headless), P3 is redesigned around a persistent acpx session and the cold-start path becomes mandatory.

---

## 10. Remaining technical uncertainties (ranked)

1. **Do Qoder hooks fire in `-p` headless runs?** Unverified. Decides whether wake needs a persistent session. Test: P0.4.
2. **`qoder -p --session-id/--resume` semantics across separate processes on Windows** — including whether the session is locked while another process holds it. Test: P0.3.
3. **acpx + native `qoder.exe` on Windows** — profile spawns `qodercli --acp`; the native installer may place `qoder.exe` only. Test: P0.5.
4. **A2A binding gap** — Hermes serves JSON-RPC only. Confirm the `a2a-sdk` client binding you use negotiates JSON-RPC (it should) and that no peer requires gRPC.
5. **Qoder ToS on automated multi-agent traffic** — public SDK, personal subscription, per-hop quota. Legal/account risk, not technical; needs a read of qoder.com/product-service before publishing.
6. **Context growth on hops** — digest strategy needs a real measurement (tokens in/out per hop) before it is claimed as "bounded".
7. **Hermes async forwarded-session tests** unrun here (missing `pytest-asyncio`). Do not build on forwarded-profile sessions.
8. **`a2a-adapter` on Windows** — its CLI adapters spawn executables; no Windows CI evidence found.
9. **Cloud Agents API as an alternate Qoder backend** — genuinely server-shaped, but it is a different runtime (cloud, GitHub-authorized repos) and cannot share local sessions. Keep out of v1.

---

## 11. Bottom line

- Hermes: **no custom wrapper needed**, two config lines away from being an A2A peer in both directions.
- Qoder: **ACP reaches only the local harness**; the IDE has no API; Cloud Agents are a separate HTTP product; the Python SDK does not exist for Windows.
- Bidirectional messaging is achievable **today** with hooks (wake, next-turn) + MCP (send) + A2A (route). The MCP-only inbox cannot wake anything.
- Persistence is a ledger problem, not a transport problem: one `conversation_id`, native session IDs as foreign keys, bounded digests on handoff, forks instead of migrations.
- Build ~800 lines of bus; publish ~150 lines of Qoder adapter against `register_adapter`; reuse Hermes A2A, a2a-adapter, acpx, and Qoder hooks. Do not fork, do not build a framework, do not route NDA context through Qoder without a gate.
