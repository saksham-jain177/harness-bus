"""Minimal MCP stdio server, stdlib only.

Why not the `mcp` SDK: importing it costs ~24 s on this machine (pydantic 1 s,
httpx 7.8 s, anyio 2.3 s), and it defines one type of MCP server — ours. The
protocol over stdio is JSON-RPC 2.0, one JSON object per line; four tools and
three methods is less code than the dependency.
"""

from __future__ import annotations

import json
import sys

from . import tools

PROTOCOL_VERSION = "2025-06-18"
SERVER_INFO = {"name": "harness-bus", "version": "0.1.0"}
INSTRUCTIONS = (
    "Message bus shared with other agent harnesses on this machine. "
    "bus_post sends a message; bus_inbox returns what arrived for you. "
    "Messages persist across restarts, so a reply can arrive later."
)


def _result(mid, result) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _error(mid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def handle(msg: dict) -> dict | None:
    method = msg.get("method")
    mid = msg.get("id")
    params = msg.get("params") or {}

    if method == "initialize":
        requested = params.get("protocolVersion") or PROTOCOL_VERSION
        return _result(mid, {
            "protocolVersion": requested,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
            "instructions": INSTRUCTIONS,
        })
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return _result(mid, {})
    if method == "tools/list":
        return _result(mid, {"tools": tools.TOOL_SPECS})
    if method == "prompts/list":
        return _result(mid, {"prompts": []})
    if method == "resources/list":
        return _result(mid, {"resources": []})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            payload = tools.call(name, args)
        except KeyError:
            return _error(mid, -32602, f"unknown tool: {name}")
        except TypeError as exc:
            return _error(mid, -32602, f"bad arguments for {name}: {exc}")
        except Exception as exc:  # a broken ledger must not kill the server
            return _result(mid, {
                "content": [{"type": "text", "text": json.dumps({
                    "ok": False, "error": type(exc).__name__, "detail": str(exc)})}],
                "isError": True,
            })
        return _result(mid, {
            "content": [{"type": "text", "text": tools.as_text(payload)}],
            "isError": False,
        })
    if mid is None:
        return None
    return _error(mid, -32601, f"method not found: {method}")


def serve() -> None:
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            out.write(json.dumps(_error(None, -32700, "parse error")) + "\n")
            out.flush()
            continue
        response = handle(msg)
        if response is not None:
            out.write(json.dumps(response) + "\n")
            out.flush()
