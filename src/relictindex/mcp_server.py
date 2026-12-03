"""Optional MCP server exposing Relict's existing index as first-class tools
for Claude Code, instead of Claude shelling out to the `relict` CLI.

This is the "optional MCP server" gap docs/CLAUDE_INTEGRATION.md used to
describe as not shipped. Nothing here adds new network exposure: it speaks
the standard MCP stdio transport, the same way any other local MCP server
Claude Code spawns as a subprocess does.

Every tool this module exposes is read-only. None of them scan, embed,
watch, or write to the database or filesystem -- those stay CLI-only
commands a human runs deliberately (`relict scan`/`embed`/`watch`). This
server only lets an MCP client query the index that already exists.

Nothing here runs unless the user explicitly installs the `mcp` extra and
explicitly registers/starts this server. A plain `relict scan`/`search`/
`show`/`status` on the CLI never touches this module.
"""
from __future__ import annotations

import json

from . import db as db_mod, embeddings as embeddings_mod


class MCPUnavailable(RuntimeError):
    """Raised when the `mcp` package isn't installed."""


def _get_mcp_server_class():
    try:
        from mcp.server.mcpserver import MCPServer
    except ImportError as e:
        raise MCPUnavailable(
            "The MCP server needs the 'mcp' extra, which isn't installed. "
            "Run: pip install 'relictindex[mcp]'"
        ) from e
    return MCPServer


def _record_to_dict(row) -> dict:
    d = dict(row)
    for field in ("capabilities", "dependencies", "entry_points", "warnings"):
        try:
            d[field] = json.loads(d[field]) if d[field] else []
        except (TypeError, json.JSONDecodeError):
            pass
    return d


def search_impl(query: str, semantic: bool = False, limit: int = 25) -> dict:
    """Read-only keyword or semantic search over the existing index.
    Never scans, embeds, or writes anything."""
    conn = db_mod.connect()
    if semantic:
        if db_mod.count_embeddings(conn, embeddings_mod.MODEL_NAME) == 0:
            return {
                "error": "No embeddings found yet. Run `relict embed` first "
                "(requires the 'embeddings' extra).",
                "results": [],
            }
        try:
            scored = embeddings_mod.semantic_search(conn, query, limit=limit)
        except embeddings_mod.EmbeddingsUnavailable as e:
            return {"error": str(e), "results": []}
        return {
            "results": [
                {**_record_to_dict(r), "score": score} for r, score in scored
            ]
        }
    rows = db_mod.search(conn, query, limit=limit)
    return {"results": [_record_to_dict(r) for r in rows]}


def show_impl(id_or_path: str) -> dict:
    """Read-only full detail (+ relationships) for one record.
    Never scans or writes anything."""
    conn = db_mod.connect()
    row = db_mod.get_record(conn, id_or_path)
    if not row:
        return {"error": f"No record found for '{id_or_path}'"}
    d = _record_to_dict(row)
    rels = db_mod.get_relationships(conn, row["id"])
    d["relationships"] = [
        {
            "direction": "outgoing" if rel["src_id"] == row["id"] else "incoming",
            "rel_type": rel["rel_type"],
            "other": rel["dst_label"] or rel["dst_id"],
            "confidence": rel["confidence"],
        }
        for rel in rels
    ]
    return d


def status_impl() -> dict:
    """Read-only summary of the current index. Never scans or writes
    anything."""
    conn = db_mod.connect()
    return db_mod.stats(conn)


def build_server():
    """Constructs the MCP server instance and registers the three
    read-only tools. Raises MCPUnavailable if the `mcp` package isn't
    installed."""
    MCPServer = _get_mcp_server_class()
    server = MCPServer(
        name="relict",
        instructions=(
            "Relict is a local, read-only index of this machine's existing "
            "projects, tools, skills, agents, and libraries. It can be stale "
            "(only knows what the last `relict scan` saw) -- treat a match as "
            "a lead to verify by reading the real file, not as ground truth."
        ),
    )

    @server.tool()
    def search(query: str, semantic: bool = False, limit: int = 25) -> dict:
        """Search the local Relict index by keyword (default) or semantic
        similarity (semantic=True, requires `relict embed` to have been run).
        Read-only: never scans, embeds, or writes anything."""
        return search_impl(query, semantic=semantic, limit=limit)

    @server.tool()
    def show(id_or_path: str) -> dict:
        """Show full detail and relationships for one record by its id or
        path. Read-only: never scans or writes anything."""
        return show_impl(id_or_path)

    @server.tool()
    def status() -> dict:
        """Summary stats of the current index (record counts, last scan).
        Read-only: never scans or writes anything."""
        return status_impl()

    return server


def main() -> int:
    try:
        server = build_server()
    except MCPUnavailable as e:
        import sys

        print(str(e), file=sys.stderr)
        return 1
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
