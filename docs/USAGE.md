# Usage

All commands are read-only with respect to your source files. `scan`
(without `--dry-run`) is the only command that writes anything, and it
only writes to `data/relict.db`.

## `relict scan [--dry-run] [--root PATH ...] [--exclude NAME ...]`

Walks the configured roots (default: `~`), classifies every file, and
(unless `--dry-run`) upserts records/relationships into the index. Safe to
re-run any time — it's fully incremental: unchanged files are skipped from
re-analysis by content hash comparison is not required since classification
is cheap, but writes are idempotent upserts keyed by path. Files that
existed in a previous scan but are no longer found are marked
`scan_status = missing`, never deleted.

```bash
relict scan --dry-run                      # preview, no writes
relict scan --dry-run --root ~/projects     # preview a narrower scope
relict scan --root ~/projects --root ~/.claude
relict scan --exclude "my_big_cache_dir"
```

## `relict search "<query>"`

Full-text search (SQLite FTS5 with a fallback to `LIKE` if FTS can't parse
the query) over name, description, capabilities, dependencies, language,
and path. Matches on capability/intent, not just exact names:

```bash
relict search "audio denoising"
relict search "image resize"
relict search "API authentication"
```

Each result prints its real path. **Open and read that file before
claiming it can be reused** — the index stores a classification, not a
guarantee.

## `relict show <id-or-path>`

Full record for one tool/project/skill/etc., plus every relationship it
participates in (`contains`, `depends_on`, `shares_component_with`, ...)
and their confidence (`verified` = derived directly from the filesystem;
`inferred` = pattern/heuristic match, e.g. a dependency name match).

```bash
relict show 279971b3da26bac2a7c4b87a92f7e6f5e7ee5a20
relict show /home/primordic/.claude/skills/audio-denoising/SKILL.md
```

## `relict status`

Record counts by type, relationship count, and details of the last scan
run. Good first command to sanity-check the index is populated and fresh.

## `relict verify`

Read-only health check: for every indexed path, confirms it still exists
and that size/mtime still match what's recorded, without writing
anything. Use this between scans to see how stale the index is before
deciding whether to re-scan.

## `relict map [--port N] [--no-browser] [--export-only]`

Exports the current index to `dashboard/dist/data.json` and serves the
built dashboard on `http://127.0.0.1:8743` (localhost only). Requires
`dashboard/dist` to already be built (`cd dashboard && npm run build`,
once). `--export-only` just refreshes `data.json` without starting a
server — useful if you're already serving `dashboard/dist` another way.

In the dashboard: search filters and dims non-matching nodes, the
sidebar toggles record types on/off, clicking a node opens its real path,
description, and relationships in the right-hand panel. Nodes outlined in
red are flagged `missing` on the last scan.

## Configuration

Drop a `config.toml` at `~/.relict/config.toml` (or `relict.toml` in this
repo's root) to override defaults without editing source:

```toml
[scan]
roots = ["/home/primordic", "/mnt/extra-projects"]
exclude_dirs = ["my_cache_dir", "huge_dataset"]
exclude_paths = ["/home/primordic/Downloads/scratch"]
```
