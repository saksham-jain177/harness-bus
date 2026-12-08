"""Transport adapters. One module per transport family, never per vendor pair."""

from .claude_code import ClaudeCodeAdapter
from .hermes_api import HermesApiAdapter
from .qoder_cli import QoderCliAdapter
from .spawn import PROFILES, SpawnAdapter

__all__ = ["ClaudeCodeAdapter", "HermesApiAdapter", "QoderCliAdapter", "SpawnAdapter", "PROFILES"]
