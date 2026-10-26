from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import config, db as db_mod, indexer
from .exporter import export_graph
from .server import serve_dashboard

RELICT_ROOT = Path(__file__).resolve().parents[2]
DASHBOARD_DIST = RELICT_ROOT / "dashboard" / "dist"
DASHBOARD_DATA = DASHBOARD_DIST / "data.json"


def _human_size(n) -> str:
    if n is None:
        return "-"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}TB"


def cmd_scan(args: argparse.Namespace) -> int:
    scope = config.load_scope()
    roots = [os.path.abspath(os.path.expanduser(r)) for r in (args.root or scope.roots)]
    for extra in args.exclude or []:
        scope.excluded_dir_names.add(extra)
    print(f"{'[DRY RUN] ' if args.dry_run else ''}Scanning: {', '.join(roots)}")
    summary = indexer.run_scan(scope, roots=roots, dry_run=args.dry_run)
    print()
    print(f"Files seen:      {summary.files_seen}")
    print(f"Files written:   {summary.files_written}")
    print(f"Files skipped:   {summary.files_skipped} (large/binary/sensitive/symlink/error)")
    print(f"Dirs excluded:   {summary.dirs_excluded}")
    print(f"Project roots:   {summary.projects_found}")
    print(f"Errors:          {summary.errors}")
    print(f"Duration:        {summary.duration_s:.1f}s")
    print()
    print("By record type:")
    for k, v in sorted(summary.by_type.items(), key=lambda kv: -kv[1]):
        print(f"  {k:<14} {v}")
    print()
    print("By scan status:")
    for k, v in sorted(summary.by_status.items(), key=lambda kv: -kv[1]):
        print(f"  {k:<18} {v}")
    if summary.sample_warnings:
        print()
        print(f"Sample warnings (showing {len(summary.sample_warnings)}):")
        for w in summary.sample_warnings:
            print(f"  - {w}")
    if args.dry_run:
        print()
        print("Dry run only -- nothing was written to the index.")
        print("Run `relict scan` (without --dry-run) to commit this scope to the index.")
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    conn = db_mod.connect()
    rows = db_mod.search(conn, args.query, limit=args.limit)
    if not rows:
        print("No matches.")
        return 0
    for r in rows:
        print(f"[{r['record_type']:<13}] {r['name'] or '(unnamed)'}  ({r['id'][:10]})")
        print(f"    path: {r['path']}")
        if r["description"]:
            print(f"    desc: {r['description'][:160]}")
        if r["language"]:
            print(f"    lang: {r['language']}")
        print()
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    conn = db_mod.connect()
    row = db_mod.get_record(conn, args.id)
    if not row:
        print(f"No record found for '{args.id}'", file=sys.stderr)
        return 1
    d = dict(row)
    for field in ("capabilities", "dependencies", "entry_points", "warnings"):
        try:
            d[field] = json.loads(d[field]) if d[field] else []
        except Exception:
            pass
    print(json.dumps(d, indent=2, default=str))
    rels = db_mod.get_relationships(conn, row["id"])
    if rels:
        print("\nRelationships:")
        for rel in rels:
            direction = "->" if rel["src_id"] == row["id"] else "<-"
            other = rel["dst_label"] or rel["dst_id"]
            print(f"  {direction} {rel['rel_type']} {other} ({rel['confidence']})")
    print(f"\nInspect the real source at: {row['path']}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    conn = db_mod.connect()
    s = db_mod.stats(conn)
    print(f"Index: {config.DB_PATH}")
    print(f"Total records:    {s['total_records']}")
    print(f"Missing records:  {s['missing_records']}")
    print(f"Relationships:    {s['relationships']}")
    print("By type:")
    for k, v in sorted(s["by_type"].items(), key=lambda kv: -kv[1]):
        print(f"  {k:<14} {v}")
    if s["last_scan"]:
        ls = s["last_scan"]
        started = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ls["started_at"])) if ls["started_at"] else "-"
        print(f"\nLast scan: {started}  root(s): {ls['root']}")
        print(f"  files_seen={ls['files_seen']} written={ls['files_written']} "
              f"skipped={ls['files_skipped']} errors={ls['errors']}")
    else:
        print("\nNo scan has been run yet. Try: relict scan --dry-run")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Read-only check: do recorded paths still exist, and does mtime/size
    still match what's indexed? Never modifies files or the database."""
    conn = db_mod.connect()
    rows = conn.execute("SELECT id, path, size_bytes, mtime, scan_status FROM records").fetchall()
    ok = missing = changed = already_missing = 0
    drift_sample = []
    for r in rows:
        if r["scan_status"] == "missing":
            already_missing += 1
            continue
        try:
            st = os.lstat(r["path"])
        except OSError:
            missing += 1
            if len(drift_sample) < 20:
                drift_sample.append(f"MISSING  {r['path']}")
            continue
        if r["size_bytes"] is not None and (st.st_size != r["size_bytes"] or abs(st.st_mtime - (r["mtime"] or 0)) > 1):
            changed += 1
            if len(drift_sample) < 20:
                drift_sample.append(f"CHANGED  {r['path']}")
            continue
        ok += 1
    print(f"Verified {len(rows)} indexed records (read-only, no changes made):")
    print(f"  ok:               {ok}")
    print(f"  changed on disk:  {changed}")
    print(f"  missing now:      {missing}")
    print(f"  already flagged missing: {already_missing}")
    if drift_sample:
        print("\nSample drift (run `relict scan` to refresh):")
        for line in drift_sample:
            print(f"  {line}")
    return 0


def cmd_map(args: argparse.Namespace) -> int:
    conn = db_mod.connect()
    if not DASHBOARD_DIST.is_dir():
        print(
            "Dashboard is not built yet. From the Relict project root run:\n"
            "  cd dashboard && npm install && npm run build",
            file=sys.stderr,
        )
        return 1
    graph = export_graph(conn, DASHBOARD_DATA)
    print(f"Exported {len(graph['nodes'])} nodes / {len(graph['edges'])} edges to {DASHBOARD_DATA}")
    if args.export_only:
        return 0
    serve_dashboard(DASHBOARD_DIST, port=args.port, open_browser=not args.no_browser)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="relict", description="Local-first developer tool index.")
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("scan", help="Scan configured roots and update the index.")
    sp.add_argument("--dry-run", action="store_true", help="Classify and report without writing the index.")
    sp.add_argument("--root", action="append", help="Override scan root(s). Repeatable.")
    sp.add_argument("--exclude", action="append", help="Additional directory basename to exclude. Repeatable.")
    sp.set_defaults(func=cmd_scan)

    sp = sub.add_parser("search", help="Search the index.")
    sp.add_argument("query")
    sp.add_argument("--limit", type=int, default=25)
    sp.set_defaults(func=cmd_search)

    sp = sub.add_parser("show", help="Show full detail for a record (id or path).")
    sp.add_argument("id")
    sp.set_defaults(func=cmd_show)

    sp = sub.add_parser("status", help="Summary of the current index.")
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("verify", help="Read-only check that indexed paths still match disk.")
    sp.set_defaults(func=cmd_verify)

    sp = sub.add_parser("map", help="Export the graph and serve the visual dashboard.")
    sp.add_argument("--port", type=int, default=8743)
    sp.add_argument("--no-browser", action="store_true")
    sp.add_argument("--export-only", action="store_true", help="Only refresh data.json, don't start the server.")
    sp.set_defaults(func=cmd_map)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
