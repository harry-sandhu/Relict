# Architecture

```
src/relictindex/
  config.py     default scan roots, exclusions, size/depth limits, safety toggles
  secrets.py    sensitive-filename detection + text redaction
  hashing.py    stable record ids (sha1 of path), content hashing (sha256)
  classify.py   pure functions: path/name/context -> record_type, language
  analyzers.py  manifest parsers (package.json, pyproject.toml, Cargo.toml,
                go.mod, composer.json, requirements.txt), README/SKILL.md
                frontmatter extraction, shebang detection
  scanner.py    the only module that touches the filesystem during a scan:
                os.walk with exclusions, per-file inspection, binary/media/
                sensitive detection -- returns plain dicts, writes nothing
  indexer.py    orchestrates a scan: walk -> classify -> write (or dry-run),
                builds project-root records, resolves dependency edges,
                detects duplicate content across locations, marks removed
                files as `missing` (never deletes)
  db.py         SQLite schema, upserts, FTS5 search, stats, embedding storage
  exporter.py   SQLite -> single data.json for the dashboard
  server.py     localhost-only static file server (stdlib http.server)
  embeddings.py opt-in semantic search: sentence-transformers (lazy import,
                raises a clear error if the `embeddings` extra isn't
                installed), cosine similarity, vector pack/unpack
  cli.py        `relict scan|search|show|map|status|verify|doctor|embed`

dashboard/      Vite + React + TypeScript, d3-force graph on <canvas>,
                reads ./data.json at runtime, no backend required

integration/
  relict-search/  a Claude Code skill (SKILL.md) users copy into their own
                  ~/.claude/skills/ -- see docs/CLAUDE_INTEGRATION.md
```

## Data flow

```
 disk (read-only)
     │  os.walk, lstat, bounded reads
     ▼
 scanner.inspect_file()  ──►  dict of fields + warnings
     │
     ▼
 indexer.run_scan()
     │  ├─ dry_run=True  → ScanSummary only, nothing written
     │  └─ dry_run=False → db.upsert_record / upsert_relationship
     ▼
 SQLite (data/relict.db)
     │
     ├─ relict search / show / status / verify  (direct SQL)
     └─ exporter.export_graph() → dashboard/dist/data.json → browser
```

## Why these choices

- **SQLite + FTS5**: single file, no server, full-text search without an
  external index, trivially backed up by copying one file.
- **Embeddings are opt-in and additive, never a replacement for FTS5**:
  `embeddings.py` is only imported by `cli.py`'s `embed`/`search --semantic`
  paths, lazily imports `sentence_transformers` inside a function (not at
  module level), and raises a clear error pointing at `pip install
  'relictindex[embeddings]'` if it's missing. Vectors are stored as packed
  floats in their own `embeddings` table, keyed by `model_name` so a model
  change doesn't silently mix incompatible vectors.
- **Record id = sha1(absolute path)**: stable across rescans regardless of
  content changes, so incremental updates are plain upserts keyed by path.
- **Dry run and real scan share one code path** (`indexer.run_scan`): the
  only difference is whether `db.upsert_*` is called, so a dry run is
  guaranteed to classify exactly what a real scan would.
- **Canvas instead of SVG/WebGL for the graph**: handles a few thousand
  nodes smoothly without the dependency weight of Three.js/WebGL, and
  degrades gracefully: it's drawing circles and lines, not 3D geometry.
- **No backend process for the dashboard**: `relict map` just refreshes a
  static JSON file next to the built dashboard and serves both with
  `http.server`. The dashboard works from that file alone if opened later
  without re-running the exporter (shows the last export).

## Confidence and status fields

- `confidence`: `high` (parsed structured data, e.g. a valid package.json),
  `medium` (heuristic, e.g. README first paragraph), `low` (best-effort or
  the content wasn't readable), `inferred` (derived relationship, not an
  explicit declaration).
- `scan_status`: `ok`, `skipped_large`, `skipped_binary`, `skipped_sensitive`,
  `skipped_symlink`, `skipped_permission`, `error`, `missing`. Anything other
  than `ok` means the record's fields beyond path/size/mtime are incomplete
  by design, not a bug.
