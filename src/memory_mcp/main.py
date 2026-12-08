"""Memory MCP server: where objects were seen, and what fixed a failed skill.

Persistent: one SQLite file (MEMORY_DB or --db). Empty it between experiment
conditions with --reset; the agents get no tool to delete memory.
"""

import argparse
import os
import sys
from pathlib import Path

from fastmcp import FastMCP

from memory_mcp.store import Store

DEFAULT_DB = Path(os.environ.get("MEMORY_DB", Path.home() / ".local" / "share" / "memory_mcp" / "memory.sqlite"))


def build(store: Store) -> FastMCP:
    mcp = FastMCP("memory-mcp-server")

    @mcp.tool(name="remember_object")
    def remember_object(name: str, x: float, y: float, z: float = 0.0, frame: str = "odom", source: str = "") -> dict:
        """Store where an object was seen: its name and position in ``frame`` (default odom).
        ``source`` says who saw it, e.g. 'approach front camera'."""
        return store.remember_object(name, x, y, z, frame, source)

    @mcp.tool(name="recall_object")
    def recall_object(name: str) -> dict:
        """Where an object was last seen, with the age of that sighting in seconds. Also finds close
        names ('cube' finds 'green cube'). A position is a hint: odometry drifts and objects get moved."""
        return store.recall_object(name)

    @mcp.tool(name="remember_fix")
    def remember_fix(skill: str, failure: str, tools: list[str], outcome: str, diagnosis: str = "") -> dict:
        """Store one recovery: the failed skill and failure code, the tools tried in order, and the
        re-run's outcome ('success', 'failure', or 'none' if there was no re-run)."""
        return store.remember_fix(skill, failure, tools, outcome, diagnosis)

    @mcp.tool(name="recall_fixes")
    def recall_fixes(skill: str, failure: str) -> dict:
        """Past recoveries of this skill and failure code: per tool sequence how often it was tried
        and how often the re-run then worked, plus the most recent ones."""
        return store.recall_fixes(skill, failure)

    return mcp


def main() -> None:
    parser = argparse.ArgumentParser(description="Memory MCP server (objects and fixes, SQLite)")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help=f"SQLite file (default {DEFAULT_DB})")
    parser.add_argument("--reset", action="store_true", help="Empty the memory and exit (between conditions)")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="streamable-http")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8004)
    args = parser.parse_args()

    args.db.parent.mkdir(parents=True, exist_ok=True)
    store = Store(args.db)
    if args.reset:
        print(f"memory reset: {store.reset()} ({args.db})")
        return
    print(f"memory db: {args.db}", file=sys.stderr)
    mcp = build(store)
    if args.transport == "stdio":
        mcp.run(transport="stdio")
    else:
        mcp.run(transport="streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
