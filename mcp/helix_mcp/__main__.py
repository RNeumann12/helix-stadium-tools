"""Entry point: run the Helix Stadium MCP server over stdio.

    python -m helix_mcp
"""

from __future__ import annotations

from .server import build_server


def main() -> None:
    server = build_server()
    server.run()  # stdio transport by default


if __name__ == "__main__":
    main()
