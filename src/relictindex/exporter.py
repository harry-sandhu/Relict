"""Exports the SQLite index into a single JSON file the dashboard reads.
Read-only: never touches source files, only queries the local database.

The full index can hold hundreds of thousands of individual file records
(every source file on the machine). A force-directed graph of that many
nodes would be both unreadable and unusably slow in a browser, so the
graph export deliberately shows the *architectural* layer -- projects,
tools, skills, agents, and top-level READMEs -- plus dependency and
shared-component relationships rolled up to the project level. Everything
else stays fully searchable via `relict search` / `relict show`; it's
just not drawn as its own node.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from . import db as db_mod

GRAPH_RECORD_TYPES = ("project", "tool", "skill", "agent")
MAX_CONTAINS_PER_PROJECT = 80
MAX_EXTERNAL_DEP_NODES = 400


def export_graph(conn, out_path: Path) -> dict:
    primary = conn.execute(
        f"SELECT * FROM records WHERE scan_status != 'missing' "
        f"AND record_type IN ({','.join('?' for _ in GRAPH_RECORD_TYPES)})",
        GRAPH_RECORD_TYPES,
    ).fetchall()
    readmes = conn.execute(
        "SELECT * FROM records WHERE scan_status != 'missing' AND record_type = 'documentation' "
        "AND lower(name) IN ('readme.md', 'readme', 'readme.txt', 'readme.rst')"
    ).fetchall()
    graph_records = list(primary) + list(readmes)

    nodes: list[dict] = []
    by_id: dict[str, dict] = {}
    project_id_by_root: dict[str, str] = {}
    for r in graph_records:
        node = _node_from_record(r)
        nodes.append(node)
        by_id[r["id"]] = node
        if r["record_type"] == "project":
            project_id_by_root[r["path"]] = r["id"]

    node_ids = tuple(by_id.keys())
    rel_rows = conn.execute(
        f"SELECT * FROM relationships WHERE src_id IN ({','.join('?' for _ in node_ids)}) "
        f"OR dst_id IN ({','.join('?' for _ in node_ids)})",
        node_ids + node_ids,
    ).fetchall()

    edges: list[dict] = []
    seen_edges: set[tuple] = set()
    external_nodes: dict[str, dict] = {}
    contains_count: dict[str, int] = {}

    def add_edge(src, dst, rtype, confidence, evidence):
        key = (src, dst, rtype)
        if key in seen_edges:
            return
        seen_edges.add(key)
        edges.append({"source": src, "target": dst, "type": rtype, "confidence": confidence, "evidence": evidence})

    for rel in rel_rows:
        src, dst, label, rtype = rel["src_id"], rel["dst_id"], rel["dst_label"], rel["rel_type"]
        if rtype == "shares_component_with":
            continue  # handled separately, rolled up to project level
        if src not in by_id:
            continue
        if rtype == "contains":
            contains_count[src] = contains_count.get(src, 0) + 1
            if contains_count[src] > MAX_CONTAINS_PER_PROJECT or dst not in by_id:
                continue
            add_edge(src, dst, rtype, rel["confidence"], rel["evidence"])
            continue
        if dst is None and label:
            ext_id = f"ext:{label}"
            if ext_id not in external_nodes and len(external_nodes) >= MAX_EXTERNAL_DEP_NODES:
                continue
            external_nodes.setdefault(ext_id, {
                "id": ext_id, "label": label, "type": "external_dependency",
                "path": None, "projectRoot": None, "language": None,
                "description": "External dependency, not found in the local index.",
                "scanStatus": "external", "sizeBytes": None, "confidence": "inferred",
            })
            add_edge(src, ext_id, rtype, rel["confidence"], rel["evidence"])
            continue
        if dst in by_id:
            add_edge(src, dst, rtype, rel["confidence"], rel["evidence"])

    # Roll shares_component_with up from file-level pairs to project-level pairs.
    share_rows = conn.execute(
        "SELECT r1.project_root AS p1, r2.project_root AS p2 FROM relationships rel "
        "JOIN records r1 ON r1.id = rel.src_id JOIN records r2 ON r2.id = rel.dst_id "
        "WHERE rel.rel_type = 'shares_component_with'"
    ).fetchall()
    for row in share_rows:
        p1, p2 = row["p1"], row["p2"]
        if not p1 or not p2 or p1 == p2:
            continue
        id1, id2 = project_id_by_root.get(p1), project_id_by_root.get(p2)
        if not id1 or not id2:
            continue
        a, b = sorted((id1, id2))
        add_edge(a, b, "shares_component_with", "inferred", "projects contain at least one identical file")

    nodes.extend(external_nodes.values())
    summary = db_mod.stats(conn)
    summary["top_languages"] = [
        {"language": r["language"], "count": r["c"]}
        for r in conn.execute(
            "SELECT language, COUNT(*) c FROM records "
            "WHERE language IS NOT NULL AND scan_status != 'missing' "
            "GROUP BY language ORDER BY c DESC LIMIT 10"
        ).fetchall()
    ]
    summary["relationship_types"] = [
        {"type": r["rel_type"], "count": r["c"]}
        for r in conn.execute(
            "SELECT rel_type, COUNT(*) c FROM relationships GROUP BY rel_type ORDER BY c DESC"
        ).fetchall()
    ]

    # Real (uncapped) file counts per project, for a "biggest projects" chart --
    # the `contains` edges drawn in the graph are capped at MAX_CONTAINS_PER_PROJECT
    # for legibility, so this is computed separately from the full relationships table.
    file_counts = {
        r["src_id"]: r["c"]
        for r in conn.execute(
            "SELECT src_id, COUNT(*) c FROM relationships WHERE rel_type = 'contains' GROUP BY src_id"
        ).fetchall()
    }
    summary["top_projects_by_files"] = sorted(
        (
            {"label": n["label"], "id": pid, "count": file_counts[pid]}
            for pid, n in by_id.items()
            if n["type"] == "project" and pid in file_counts
        ),
        key=lambda d: -d["count"],
    )[:10]

    graph = {"generatedAt": summary["last_scan"], "stats": summary, "nodes": nodes, "edges": edges}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(graph, default=str))
    return graph


def export_portfolio(conn, out_path: Path) -> dict:
    """Exports only what the user has explicitly curated with `relict
    portfolio add`, in a shape safe to deploy publicly: no local filesystem
    paths, no file-level noise, nothing the scanner picked up on its own.
    This is a different file from export_graph's data.json on purpose --
    the two must never be confused with each other."""
    entries = db_mod.list_portfolio_entries(conn)
    projects: list[dict] = []
    for e in entries:
        r = conn.execute("SELECT * FROM records WHERE id = ?", (e["record_id"],)).fetchone()
        if not r:
            continue  # curated record no longer exists in the index; skip rather than guess
        try:
            capabilities = json.loads(r["capabilities"]) if r["capabilities"] else []
        except (TypeError, ValueError):
            capabilities = []
        projects.append({
            "id": r["id"],
            "name": e["display_name"] or r["name"],
            "tagline": e["tagline"] or r["description"],
            "type": r["record_type"],
            "language": r["language"],
            "url": e["public_url"],
            "capabilities": capabilities,
        })
    portfolio = {"generatedAt": time.time(), "projects": projects}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(portfolio, default=str))
    return portfolio


def _node_from_record(r) -> dict:
    return {
        "id": r["id"],
        "label": r["name"] or Path(r["path"]).name,
        "type": r["record_type"],
        "path": r["path"],
        "projectRoot": r["project_root"],
        "language": r["language"],
        "description": r["description"],
        "scanStatus": r["scan_status"],
        "sizeBytes": r["size_bytes"],
        "confidence": r["confidence"],
    }
