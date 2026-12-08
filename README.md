# Memory MCP server

Memory for robot agents, as an MCP server: where objects were seen, and what fixed a failed skill. One SQLite
file, no other service. Written for the REBOUND recovery agent, but robot-agnostic: names, frames and tool names
are plain strings.

## Tools

| Tool | What |
|---|---|
| `remember_object(name, x, y, z=0, frame="odom", source="")` | store a sighting |
| `recall_object(name)` | newest sighting per matching name, with its age; whole-word matching ("cube" finds "green cube", "cup" does not find "cupboard") |
| `remember_fix(skill, failure, tools, outcome, diagnosis="")` | store one recovery attempt; outcome `success`, `failure` or `none` (no re-run) |
| `recall_fixes(skill, failure)` | past attempts for this failure, per tool sequence: tried, re-run successes, rate (best rate first) |

There is no delete tool: agents cannot wipe the memory. Positions are hints: odometry drifts and objects get moved.

## Run

```bash
uv venv && uv pip install -e .
memory-mcp-server --port 8004                 # streamable-http, db in ~/.local/share/memory_mcp/memory.sqlite
memory-mcp-server --db /path/run.sqlite       # or MEMORY_DB=...
memory-mcp-server --reset                     # empty it (between experiment conditions)
```

Tests: `uv pip install -e ".[dev]" && pytest`.
