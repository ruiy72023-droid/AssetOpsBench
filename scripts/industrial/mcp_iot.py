"""Explicit app imports and project-only service configuration for native MCP."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from industrial_agent.native import launch_native

launch_native("iot")
