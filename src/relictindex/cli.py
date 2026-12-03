from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sqlite3
import sys
import time
from pathlib import Path

from . import config, db as db_mod, deploys as deploys_mod, embeddings as embeddings_mod, indexer
from . import mcp_server as mcp_server_mod
from . import watcher as watcher_mod
from .exporter import export_graph
from .server import serve_dashboard

RELICT_ROOT = Path(__file__).resolve().parents[2]
DASHBOARD_DIST = RELICT_ROOT / "dashboard" / "dist"
DASHBOARD_DATA = DASHBOARD_DIST / "data.json"
DASHBOARD_PORTFOLIO = DASHBOARD_DIST / "portfolio.json"
DASHBOARD_SRC = RELICT_ROOT / "dashboard"
MIN_PYTHON = (3, 11)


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
    if args.semantic:
        if db_mod.count_embeddings(conn, embeddings_mod.MODEL_NAME) == 0:
            print(
                "No embeddings found yet. Run `relict embed` first (requires the "
                "'embeddings' extra: pip install 'relictindex[embeddings]').",
                file=sys.stderr,
            )
            return 1
        try:
            scored = embeddings_mod.semantic_search(conn, args.query, limit=args.limit)
        except embeddings_mod.EmbeddingsUnavailable as e:
            print(str(e), file=sys.stderr)
            return 1
        if not scored:
            print("No matches.")
            return 0
        for r, score in scored:
            print(f"[{r['record_type']:<13}] {r['name'] or '(unnamed)'}  ({r['id'][:10]})  score={score:.3f}")
            print(f"    path: {r['path']}")
            if r["description"]:
                print(f"    desc: {r['description'][:160]}")
            if r["language"]:
                print(f"    lang: {r['language']}")
            print()
        return 0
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
        variants = db_mod.find_name_variants(conn, r["name"], exclude_id=r["id"])
        if variants:
            print(f"    ⚠ {len(variants)} other file(s) named '{r['name']}' with DIFFERENT content "
                  f"(possible other versions, not auto-linked, newest first):")
            for v in variants[:5]:
                print(f"        {v['path']}  (mtime {time.strftime('%Y-%m-%d', time.localtime(v['mtime']))})")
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


def cmd_deploys(args: argparse.Namespace) -> int:
    """Opt-in only: looks up live GitHub repos and Vercel projects via the
    user's own `gh`/`vercel` CLI logins. This is the one Relict command that
    makes a network call -- everything else never leaves the filesystem.
    Requires explicit confirmation (or --yes) every time; never runs as part
    of `relict scan` or any other command."""
    sources = args.source or ["github", "vercel"]
    print("`relict deploys` will contact GitHub and/or Vercel using your own")
    print("already-authenticated `gh`/`vercel` CLI sessions (no credentials are")
    print("read, stored, or requested by Relict itself) to list your live repos")
    print("and deployments, and store the result locally in data/relict.db.")
    print(f"Sources: {', '.join(sources)}")
    if not args.yes:
        try:
            answer = input("\nProceed? [y/N] ").strip().lower()
        except EOFError:
            answer = ""
        if answer not in ("y", "yes"):
            print("Aborted -- nothing was contacted or written. Re-run with --yes to skip this prompt.")
            return 0

    conn = db_mod.connect()
    record_paths = [r["path"] for r in conn.execute("SELECT path FROM records WHERE record_type='project'")]

    any_failed = False
    for source in sources:
        fetch = deploys_mod.fetch_github if source == "github" else deploys_mod.fetch_vercel
        summary = fetch()
        if not summary.available:
            print(f"\n[{source}] skipped: {summary.reason}")
            any_failed = True
            continue
        for row in summary.rows:
            row["matched_record_path"] = deploys_mod.match_record_path(row["name"], record_paths)
        db_mod.replace_deployments(conn, source, summary.rows)
        matched = sum(1 for r in summary.rows if r["matched_record_path"])
        print(f"\n[{source}] {len(summary.rows)} found, {matched} matched to a locally-scanned project")

    print("\nRun `relict search <name>` or inspect `deployments` in data/relict.db for the stored result.")
    return 1 if any_failed else 0


def cmd_embed(args: argparse.Namespace) -> int:
    """Opt-in only: generates semantic embeddings for the current index, for
    `relict search --semantic`. Requires the 'embeddings' extra. The one
    time this needs the network is loading the model the first time ever
    on this machine (cached locally after); nothing else here does."""
    conn = db_mod.connect()
    try:
        summary = embeddings_mod.generate_for_index(conn, force=args.force)
    except embeddings_mod.EmbeddingsUnavailable as e:
        print(str(e), file=sys.stderr)
        return 1
    print(f"Embedded:        {summary.embedded}")
    print(f"Already current: {summary.skipped_already_embedded}")
    print(f"Skipped (empty): {summary.skipped_empty_text}")
    print(f"Duration:        {summary.duration_s:.1f}s")
    print("\nRun `relict search --semantic \"<query>\"` to use it.")
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    """Opt-in only: watches the configured scan roots and triggers a real
    `relict scan` (the exact same indexer.run_scan path, no parallel logic)
    after each burst of filesystem activity settles. Requires the 'watch'
    extra. Makes no network calls -- it only watches local paths."""
    scope = config.load_scope()
    roots = [os.path.abspath(os.path.expanduser(r)) for r in (args.root or scope.roots)]
    try:
        watcher_mod.start_watching(scope=scope, roots=roots, debounce_seconds=args.debounce)
    except watcher_mod.WatcherUnavailable as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0


def cmd_mcp_server(args: argparse.Namespace) -> int:
    """Opt-in only: starts the MCP server on stdio, exposing search/show/
    status as tools for Claude Code or any other MCP client. Requires the
    'mcp' extra. Every exposed tool is read-only -- none of them scan,
    embed, watch, or write to the database or filesystem."""
    return mcp_server_mod.main()


PORTFOLIO_RECORD_TYPES = ("project", "tool")


def cmd_portfolio_add(args: argparse.Namespace) -> int:
    """Curated and explicit: adds exactly one record to the opt-in portfolio
    table. Nothing is ever added automatically by a scan. Only project/tool
    records are accepted -- the portfolio is a list of things to show off,
    not individual files."""
    conn = db_mod.connect()
    row = db_mod.get_record(conn, args.id)
    if not row:
        print(f"No record found for '{args.id}'", file=sys.stderr)
        return 1
    if row["record_type"] not in PORTFOLIO_RECORD_TYPES:
        print(
            f"'{args.id}' is a {row['record_type']} record. Portfolio entries must be "
            f"one of: {', '.join(PORTFOLIO_RECORD_TYPES)}.",
            file=sys.stderr,
        )
        return 1
    db_mod.upsert_portfolio_entry(conn, row["id"], display_name=args.name, tagline=args.tagline, public_url=args.url)
    print(f"Added to portfolio: {row['name'] or row['id']}")
    print("Run `relict portfolio export` and review the output before deploying anywhere.")
    return 0


def cmd_portfolio_remove(args: argparse.Namespace) -> int:
    conn = db_mod.connect()
    row = db_mod.get_record(conn, args.id)
    record_id = row["id"] if row else args.id
    removed = db_mod.remove_portfolio_entry(conn, record_id)
    if not removed:
        print(f"'{args.id}' was not in the portfolio.", file=sys.stderr)
        return 1
    print(f"Removed from portfolio: {args.id}")
    return 0


def cmd_portfolio_list(args: argparse.Namespace) -> int:
    conn = db_mod.connect()
    entries = db_mod.list_portfolio_entries(conn)
    if not entries:
        print("Portfolio is empty. Add a project with: relict portfolio add <id-or-path>")
        return 0
    for e in entries:
        row = db_mod.get_record(conn, e["record_id"])
        name = e["display_name"] or (row["name"] if row else e["record_id"])
        status = "" if row else "  (record no longer in index)"
        print(f"{e['record_id']}  {name}{status}")
    return 0


def cmd_portfolio_export(args: argparse.Namespace) -> int:
    """Writes the privacy-scrubbed portfolio.json: curated entries only,
    no local filesystem paths, no file-level records. This is the one file
    in Relict meant to ever be deployed somewhere public -- data.json (the
    full private graph from `relict map`) never is."""
    from .exporter import export_portfolio

    conn = db_mod.connect()
    out_path = Path(args.out) if args.out else DASHBOARD_PORTFOLIO
    portfolio = export_portfolio(conn, out_path)
    print(f"Exported {len(portfolio['projects'])} curated project(s) to {out_path}")
    print("Read the file before deploying it anywhere -- curating a project here doesn't")
    print("mean it's ready to publish; that's still your call.")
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


def cmd_doctor(args: argparse.Namespace) -> int:
    """Read-only environment/readiness check -- never writes anything.
    Each line is a concrete pass/warn/fail with an actionable next step,
    so setup failures are diagnosable instead of a bare traceback."""
    checks: list[tuple[str, str, str]] = []  # (status, label, detail)

    def ok(label: str, detail: str = "") -> None:
        checks.append(("OK", label, detail))

    def warn(label: str, detail: str) -> None:
        checks.append(("WARN", label, detail))

    def fail(label: str, detail: str) -> None:
        checks.append(("FAIL", label, detail))

    pyver = sys.version_info[:2]
    if pyver >= MIN_PYTHON:
        ok("Python", f"{platform.python_version()} (>= {'.'.join(map(str, MIN_PYTHON))} required)")
    else:
        fail("Python", f"{platform.python_version()} is older than the required {'.'.join(map(str, MIN_PYTHON))}")

    system = platform.system()
    if system in ("Linux", "Darwin"):
        ok("Platform", f"{system} -- supported")
    elif system == "Windows":
        warn("Platform", "Windows runs but has not been tested on real Windows hardware/CI. "
             "Known difference: executability is inferred from file extension "
             "(.exe/.bat/.cmd/.com/.ps1/.msi) instead of POSIX permission bits, since "
             "Windows doesn't expose those. Symlink reparse-point handling is also unverified. "
             "File an issue if you hit something.")
    else:
        warn("Platform", f"{system} is untested. Linux and macOS are the supported platforms.")

    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        probe = config.DATA_DIR / ".write_check"
        probe.write_text("ok")
        probe.unlink()
        ok("Data directory", f"writable at {config.DATA_DIR}")
    except OSError as e:
        fail("Data directory", f"cannot write to {config.DATA_DIR}: {e}")

    if config.DB_PATH.exists():
        try:
            conn = db_mod.connect()
            s = db_mod.stats(conn)
            conn.close()
            if s["total_records"] == 0:
                warn("Index", f"{config.DB_PATH} exists but is empty -- run `relict scan --dry-run` then `relict scan`.")
            else:
                ok("Index", f"{s['total_records']} records at {config.DB_PATH}")
        except sqlite3.DatabaseError as e:
            fail("Index", f"{config.DB_PATH} exists but could not be read ({e}). "
                 "If it's corrupted, delete it and re-run `relict scan` -- nothing outside this file is affected.")
    else:
        warn("Index", f"no database yet at {config.DB_PATH} -- run `relict scan --dry-run` then `relict scan`.")

    node = shutil.which("node")
    npm = shutil.which("npm")
    if node and npm:
        ok("Node.js/npm", f"node at {node}, npm at {npm} (needed only for the dashboard)")
    else:
        warn("Node.js/npm", "not found on PATH -- only needed for `relict map`; "
             "install Node 18+ if you want the visual dashboard, skip it if you only need the CLI.")

    if DASHBOARD_DIST.is_dir() and (DASHBOARD_DIST / "index.html").exists():
        ok("Dashboard build", f"found at {DASHBOARD_DIST}")
    else:
        warn("Dashboard build", f"not built -- run: cd {DASHBOARD_SRC} && npm install && npm run build")

    print("Relict environment check (read-only):\n")
    worst = "OK"
    for status, label, detail in checks:
        print(f"  [{status:<4}] {label:<16} {detail}")
        if status == "FAIL" or (status == "WARN" and worst == "OK"):
            worst = status if status == "FAIL" else worst if worst == "FAIL" else "WARN"
    print()
    if any(s == "FAIL" for s, _, _ in checks):
        print("One or more checks failed -- fix those before scanning.")
        return 1
    if any(s == "WARN" for s, _, _ in checks):
        print("Ready, with warnings above -- most setups can proceed.")
        return 0
    print("Everything looks ready.")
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
    sp.add_argument("--semantic", action="store_true",
                     help="Rank by embedding similarity instead of keyword match. "
                          "Requires `relict embed` to have been run first.")
    sp.set_defaults(func=cmd_search)

    sp = sub.add_parser("show", help="Show full detail for a record (id or path).")
    sp.add_argument("id")
    sp.set_defaults(func=cmd_show)

    sp = sub.add_parser("status", help="Summary of the current index.")
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("verify", help="Read-only check that indexed paths still match disk.")
    sp.set_defaults(func=cmd_verify)

    sp = sub.add_parser(
        "deploys",
        help="Opt-in: look up live GitHub repos / Vercel projects via your own CLI logins. "
             "Makes a network call every run (the other opt-in exception is `embed`'s "
             "one-time model download).",
    )
    sp.add_argument("--source", action="append", choices=["github", "vercel"],
                     help="Limit to one source. Repeatable. Default: both.")
    sp.add_argument("--yes", action="store_true", help="Skip the confirmation prompt.")
    sp.set_defaults(func=cmd_deploys)

    sp = sub.add_parser(
        "embed",
        help="Opt-in: generate semantic embeddings for the index, for `search --semantic`. "
             "Requires the 'embeddings' extra; downloads a model once, then runs offline.",
    )
    sp.add_argument("--force", action="store_true", help="Re-embed records that already have a current embedding.")
    sp.set_defaults(func=cmd_embed)

    sp = sub.add_parser(
        "watch",
        help="Opt-in: watch configured roots and rescan automatically when files settle. "
             "Requires the 'watch' extra. Makes no network calls.",
    )
    sp.add_argument("--root", action="append", help="Override watched root(s). Repeatable.")
    sp.add_argument("--debounce", type=float, default=watcher_mod.DEBOUNCE_SECONDS,
                     help=f"Seconds of quiet before a rescan fires (default: {watcher_mod.DEBOUNCE_SECONDS}).")
    sp.set_defaults(func=cmd_watch)

    sp = sub.add_parser(
        "mcp-server",
        help="Opt-in: start an MCP server (stdio) exposing search/show/status as tools. "
             "Requires the 'mcp' extra. Every exposed tool is read-only.",
    )
    sp.set_defaults(func=cmd_mcp_server)

    sp = sub.add_parser(
        "portfolio",
        help="Curate a safe-to-publish subset of your own projects (see docs/USAGE.md). "
             "Empty by default; nothing is added without an explicit `add`.",
    )
    portfolio_sub = sp.add_subparsers(dest="portfolio_command", required=True)

    psp = portfolio_sub.add_parser("add", help="Add one project/tool record to the portfolio.")
    psp.add_argument("id", help="Record id or path, as shown by `relict search`/`relict show`.")
    psp.add_argument("--name", help="Display name override.")
    psp.add_argument("--tagline", help="One-line pitch override (default: the record's own description).")
    psp.add_argument("--url", help="Public URL to link out to (e.g. a GitHub repo).")
    psp.set_defaults(func=cmd_portfolio_add)

    psp = portfolio_sub.add_parser("remove", help="Remove a record from the portfolio.")
    psp.add_argument("id", help="Record id or path.")
    psp.set_defaults(func=cmd_portfolio_remove)

    psp = portfolio_sub.add_parser("list", help="List what's currently curated.")
    psp.set_defaults(func=cmd_portfolio_list)

    psp = portfolio_sub.add_parser(
        "export",
        help="Write the privacy-scrubbed portfolio.json (default: dashboard/dist/portfolio.json). "
             "Never includes local filesystem paths.",
    )
    psp.add_argument("--out", help="Override the output path.")
    psp.set_defaults(func=cmd_portfolio_export)

    sp = sub.add_parser("map", help="Export the graph and serve the visual dashboard.")
    sp.add_argument("--port", type=int, default=8743)
    sp.add_argument("--no-browser", action="store_true")
    sp.add_argument("--export-only", action="store_true", help="Only refresh data.json, don't start the server.")
    sp.set_defaults(func=cmd_map)

    sp = sub.add_parser("doctor", help="Read-only environment/readiness check (Python, platform, index, Node.js, dashboard build).")
    sp.set_defaults(func=cmd_doctor)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
