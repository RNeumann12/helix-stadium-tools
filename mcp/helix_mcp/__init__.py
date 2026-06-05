"""Helix Stadium MCP server.

Wraps the existing ``helix`` library (device control over Wi-Fi) and the
checked-in model knowledge (``generated/helix-gpt-knowledge``) so an LLM can
browse models, inspect the current patch, and edit sounds conversationally.
"""

from .catalog import Model, ModelCatalog, ModelParam
from .connection import ConnectionManager, NotConnectedError
from .tools import HelixTools

__all__ = [
    "ModelCatalog",
    "Model",
    "ModelParam",
    "ConnectionManager",
    "NotConnectedError",
    "HelixTools",
]
