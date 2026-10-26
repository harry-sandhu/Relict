"""Orchestrates a scan: walks the filesystem via `scanner`, writes records and
relationships via `db`, and performs the second-pass work that needs the
whole picture (dependency resolution, duplicate-content detection, marking
records that disappeared since the last scan as missing).

A dry run performs the identical walk and classification but never touches
the database -- it only returns a summary.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

from . import db as db_mod
from . import hashing, scanner
from .config import ScanScope

MAX_HASH_GROUP = 20  # skip dedup relationships for very common/boilerplate files


@dataclass
class ScanSummary:
    dry_run: bool
    roots: list[str]
    files_seen: int = 0
    files_written: int = 0
    files_skipped: int = 0
    dirs_excluded: int = 0
    projects_found: int = 0
    errors: int = 0
    by_type: dict = field(default_factory=dict)
    by_status: dict = field(default_factory=dict)
    sample_warnings: list[str] = field(default_factory=list)
    duration_s: float = 0.0


def _normalize_dep_name(name: str) -> str:
    return name.lower().lstrip("@").replace("_", "-").replace("/", "-")


def run_scan(scope: ScanScope, roots: list[str] | None = None, dry_run: bool = False,
             conn=None) -> ScanSummary:
    started = time.time()
    roots = roots or scope.roots
    own_conn = conn is None
    if own_conn and not dry_run:
        conn = db_mod.connect()

    run_id = None
    if not dry_run:
        run_id = db_mod.start_scan_run(conn, root=",".join(roots), dry_run=False)

    stats: dict = {}
    summary = ScanSummary(dry_run=dry_run, roots=roots)
    seen_paths: set[str] = set()
    project_records: dict[str, dict] = {}
    hash_index: dict[str, list[str]] = {}
    pending_deps: list[tuple[str, str]] = []  # (src_id, dep_name)
    warnings_sample: list[str] = []

    for entry in scanner.walk(scope, roots, stats=stats):
        if isinstance(entry, scanner.DirEntry):
            rid = hashing.record_id_for_path(entry.path)
            project_records.setdefault(entry.path, {
                "id": rid, "path": entry.path, "project_root": entry.path,
                "record_type": "project", "name": os.path.basename(entry.path) or entry.path,
                "language": None, "extension": "", "size_bytes": None, "mtime": None,
                "content_hash": None, "description": None, "capabilities": [],
                "dependencies": [], "entry_points": [], "invocation": None,
                "confidence": "medium", "scan_status": "ok", "warnings": [],
                "is_executable": 0, "is_symlink": 0,
            })
            seen_paths.add(entry.path)
            continue

        summary.files_seen += 1
        inspected = scanner.inspect_file(entry.path, entry.project_root)
        fields = dict(inspected.fields)
        rid = hashing.record_id_for_path(entry.path)
        fields["id"] = rid
        fields["warnings"] = inspected.warnings
        seen_paths.add(entry.path)

        summary.by_type[fields["record_type"]] = summary.by_type.get(fields["record_type"], 0) + 1
        summary.by_status[fields["scan_status"]] = summary.by_status.get(fields["scan_status"], 0) + 1
        if fields["scan_status"] == "error":
            summary.errors += 1
        if fields["scan_status"] != "ok":
            summary.files_skipped += 1
        if inspected.warnings and len(warnings_sample) < 25:
            warnings_sample.append(f"{entry.path}: {inspected.warnings[0]}")

        if not dry_run:
            db_mod.upsert_record(conn, fields)
            summary.files_written += 1
            if entry.project_root:
                proj_rid = hashing.record_id_for_path(entry.project_root)
                db_mod.upsert_relationship(
                    conn, proj_rid, rid, None, "contains", "verified", "filesystem location",
                )

        if entry.project_root:
            proj = project_records.get(entry.project_root)
            if proj is not None:
                is_direct_child = os.path.dirname(entry.path) == entry.project_root
                if is_direct_child and fields.get("record_type") == "configuration" and fields.get("name"):
                    candidate_name = fields["name"]
                    if candidate_name and candidate_name != os.path.basename(entry.path):
                        proj["name"] = candidate_name
                if (is_direct_child and not proj.get("description") and fields.get("description")
                        and fields.get("scan_status") == "ok"):
                    proj["description"] = fields["description"]
                if fields.get("dependencies"):
                    proj["dependencies"] = sorted(set(proj["dependencies"]) | set(fields["dependencies"]))

        src_for_deps = hashing.record_id_for_path(entry.project_root) if entry.project_root else rid
        for dep in fields.get("dependencies") or []:
            pending_deps.append((src_for_deps, dep))

        if fields.get("content_hash"):
            hash_index.setdefault(fields["content_hash"], []).append(rid)

    summary.projects_found = len(project_records)
    summary.sample_warnings = warnings_sample
    summary.dirs_excluded = stats.get("dirs_excluded", 0)
    summary.duration_s = time.time() - started

    if dry_run:
        return summary

    for proj in project_records.values():
        db_mod.upsert_record(conn, proj)

    name_to_project_id = {
        _normalize_dep_name(p["name"]): p["id"] for p in project_records.values() if p.get("name")
    }
    for src_id, dep in pending_deps:
        norm = _normalize_dep_name(dep)
        dst_id = name_to_project_id.get(norm)
        if dst_id and dst_id == src_id:
            continue
        db_mod.upsert_relationship(
            conn, src_id, dst_id, None if dst_id else dep, "depends_on", "inferred",
            "matched by package/module name" if dst_id else "external dependency (not found in index)",
        )

    for content_hash, ids in hash_index.items():
        if len(ids) < 2 or len(ids) > MAX_HASH_GROUP:
            continue
        anchor = ids[0]
        for other in ids[1:]:
            db_mod.upsert_relationship(
                conn, anchor, other, None, "shares_component_with", "inferred",
                f"identical content hash {content_hash[:12]}",
            )

    for root in roots:
        root_abs = os.path.abspath(os.path.expanduser(root))
        db_mod.mark_missing(conn, root_abs, seen_paths)

    db_mod.rebuild_fts(conn)
    conn.commit()

    db_mod.finish_scan_run(
        conn, run_id,
        files_seen=summary.files_seen, files_written=summary.files_written,
        files_skipped=summary.files_skipped, dirs_excluded=summary.dirs_excluded,
        errors=summary.errors, notes=f"{summary.projects_found} project roots found",
    )

    if own_conn:
        conn.close()
    return summary
