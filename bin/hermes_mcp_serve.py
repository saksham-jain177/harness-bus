"""Launch Hermes' messaging MCP server with minimal startup cost.

`hermes mcp-serve` boots the full CLI (config, plugin loader, platform registry)
before answering `initialize`; measured 35 s on this machine, which exceeds an
MCP client's 30 s connect timeout. Importing the plugin's bridge module directly
answers in ~2 s and exposes the same 10 tools.

Configuration, in order of precedence:
  HERMES_ROOT        path to the hermes-agent checkout  (default: <HERMES_HOME>/hermes-agent)
  HERMES_MCP_PLUGIN  path to the mcp-serve plugin dir   (default: <HERMES_HOME>/plugins/mcp-serve)
  HERMES_HOME        the Hermes home                    (default: %LOCALAPPDATA%/hermes)
"""

import os
import sys

LOCAL = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/AppData/Local")
HERMES_HOME = os.environ.get("HERMES_HOME") or os.path.join(LOCAL, "hermes")
HERMES_ROOT = os.environ.get("HERMES_ROOT") or os.path.join(HERMES_HOME, "hermes-agent")
PLUGIN_DIR = os.environ.get("HERMES_MCP_PLUGIN") or os.path.join(HERMES_HOME, "plugins", "mcp-serve")

if not os.path.isdir(PLUGIN_DIR):
    sys.exit(f"hermes_mcp_serve: plugin dir not found: {PLUGIN_DIR}\n"
             f"Install it with: hermes plugins install mcp-serve, or set HERMES_MCP_PLUGIN.")

# Appended, not inserted: the plugin's `bridge` module must win over anything
# else on the path. But it *must* be present — bridge -> hermes_state_registry
# -> persistence_assembly live at the hermes-agent root, and without this the
# session DB raises ModuleNotFoundError and every read returns
# {"error": "Session database unavailable"}.
if HERMES_ROOT not in sys.path:
    sys.path.append(HERMES_ROOT)
if PLUGIN_DIR not in sys.path:
    sys.path.insert(0, PLUGIN_DIR)

import bridge  # noqa: E402

bridge.run_mcp_server()
