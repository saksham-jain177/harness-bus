"""Launcher for MCP clients (Qoder IDE, Claude Code, Codex).

The client spawns this with its own working directory, so the project root and
the database path are resolved here rather than assumed.
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("BUS_DB", os.path.join(ROOT, "bus.db"))
os.environ.setdefault("BUS_PARTICIPANT", "qoder")

from bus.mcp_stdio import serve  # noqa: E402

serve()
