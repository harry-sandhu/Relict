# Global

A local-first, **read-only** index of the tools, scripts, projects, Claude
Code skills/agents, and libraries already on this machine — so Claude Code
(or you) can check "do I already have something for this?" before building
it again.

- Scans once, incrementally thereafter; never modifies, moves, deletes, or
  executes anything it finds.
- Never opens image/video/audio file contents — filesystem metadata only.
- Never reads `.env*`, private keys, or other credential-shaped files.
- Stores everything in one local SQLite file (`data/global.db`) — no
  network calls, no external services.
- Searchable from the CLI (`global search "..."`) and visually, in an
  offline dashboard (`global map`).

See [`docs/SETUP.md`](docs/SETUP.md) to install, [`docs/USAGE.md`](docs/USAGE.md)
for the full command reference, [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
for how it's built, [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) for
common issues, and [`docs/CLAUDE_INTEGRATION.md`](docs/CLAUDE_INTEGRATION.md)
for the snippet to add to your own `~/.claude/CLAUDE.md` (not applied
automatically).

## Quickstart

```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"
cd dashboard && npm install && npm run build && cd ..

global scan --dry-run      # see what would be indexed/excluded, writes nothing
global scan                # commit it
global search "audio denoising"
global map                 # visual graph at http://127.0.0.1:8743
```

## Safety guarantees, and how they're tested

| Guarantee | Enforced in | Tested in |
|---|---|---|
| Media files (`image/video/audio` extensions) never opened | `scanner.inspect_file` returns before any `open()` call for these extensions | `tests/test_scanner_safety.py::test_media_files_are_never_opened` (monkeypatches `open` to raise if called on one) |
| `.env`/keys/credential files never read | `secrets.is_sensitive_file` checked before any `open()` | `test_sensitive_env_file_content_never_read` |
| Symlinks never followed/opened | `os.walk(..., followlinks=False)` + explicit symlink check before dir descent and before file read | `test_symlinks_are_not_followed_outside_root` |
| `.claude/` scanned only for developer content (skills/agents/commands/hooks/plugins/plans/settings), never session transcripts, shell snapshots, or env dumps | `scanner.should_exclude_dir` + the file filter in `scanner._walk_one` gate on `config.CLAUDE_DIR_INCLUDE_SUBDIRS`/`CLAUDE_DIR_INCLUDE_FILES` for any dir named `.claude` | `tests/test_claude_dir_scope.py::test_claude_internal_dirs_never_scanned` |
| Source files never modified | scanner only calls `os.lstat`/`open(..., "rb")` (read) | `test_no_source_files_modified_by_scan` (hashes every fixture file before/after) |
| Discovered scripts never executed | scanner never calls `subprocess`/`os.system`/`exec*` | `test_scan_never_executes_discovered_scripts` (monkeypatches those to raise) |
| Removed files flagged, not deleted | `db.mark_missing` only updates a status column | `test_removed_file_marked_missing_not_deleted` |
| `--dry-run` writes nothing | `indexer.run_scan` only calls `db.upsert_*` when `dry_run=False` | `test_dry_run_writes_nothing` |

Run them yourself: `source .venv/bin/activate && python -m pytest tests/ -v`.

## Status

Implemented and tested: scanner, classifier, manifest analyzers, SQLite
index + FTS5 search, CLI (`scan`/`search`/`show`/`status`/`verify`/`map`),
incremental rescans, React/TypeScript graph dashboard.

Not implemented (noted here rather than silently skipped): a filesystem
watcher for live updates (`watchdog` is listed as an optional dependency
but no watcher process exists yet — rescanning today means re-running
`global scan`), a semantic/embedding search layer (keyword/FTS search only,
per the brief's "start with reliable local search before introducing
optional embeddings"), and the optional MCP server described in
`docs/CLAUDE_INTEGRATION.md` (deliberately not built or registered without
an explicit ask).
