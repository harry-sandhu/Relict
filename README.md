# Relict

A local-first, **read-only** index of the tools, scripts, projects, Claude
Code skills/agents, and libraries already on this machine, so Claude Code
(or you) can check "do I already have something for this?" before building
it again. The name is literal: a relict is a surviving fragment of
something built before. This is a map of everything you've already built,
not something that watches or changes it.

**No telemetry. No analytics. No account. Nothing phones home, ever.**
The only process that can read the index is whatever already has read
access to this folder, same as any other file on your disk; see the
safety table below for exactly how that's enforced and tested, not just
claimed. The one deliberate exception: the fully optional `relict embed` /
`relict search --semantic` commands, which only run if you install the
`embeddings` extra and type one of those commands yourself. The first
time either runs on a machine, it downloads a small (~80MB) embedding
model from Hugging Face; every run after that is fully offline. Plain
`relict scan` and `relict search` never touch this and never will.

- Scans once, incrementally thereafter; never modifies, moves, deletes, or
  executes anything it finds.
- Never opens image/video/audio file contents: filesystem metadata only.
- Never reads `.env*`, private keys, or other credential-shaped files, and
  excludes `.claude/`'s own session transcripts, shell snapshots, and env
  dumps from scanning entirely (see the safety table below).
- Stores everything in one local SQLite file (`data/relict.db`), with no
  network calls and no external services, with two disclosed exceptions:
  the opt-in `relict deploys` command (never runs on its own, always asks
  before contacting anything) and `relict embed`'s one-time model download
  (see below for both).
- Searchable from the CLI (`relict search "..."`) and visually, in an
  offline dashboard (`relict map`) with a force-directed graph, click-to-
  drill-down local views, and shareable deep links.

See [`docs/SETUP.md`](docs/SETUP.md) to install, [`docs/USAGE.md`](docs/USAGE.md)
for the full command reference, [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
for how it's built; [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) for
common issues, and [`docs/CLAUDE_INTEGRATION.md`](docs/CLAUDE_INTEGRATION.md)
for how to wire this into Claude Code on your own machine (not applied
automatically).

## Quickstart

```
clone  →  open in Claude Code  →  follow SETUP_PROMPT.md
       →  approve the scan scope  →  build your local index
       →  configure the integration  →  start asking "do I have this?"
```

1. `git clone <this-repo-url> relict && cd relict`
2. Open the directory in Claude Code.
3. Paste the contents of [`SETUP_PROMPT.md`](SETUP_PROMPT.md) (or just say
   "follow SETUP_PROMPT.md"). It installs the CLI, runs a `--dry-run`
   preview and gets your approval before any real scan, builds your own
   local index at `data/relict.db`, and wires in the Claude Code
   integration, all on **your** machine, from **your** files. Nothing is
   copied from the original developer's machine.

Prefer to do it by hand? The same steps, run yourself:

```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"
relict doctor               # confirm the environment is ready
relict scan --dry-run       # see what would be indexed/excluded, writes nothing
relict scan                 # commit it, builds data/relict.db fresh
relict search "audio denoising"

cd dashboard && npm install && npm run build && cd ..   # optional, for the visual dashboard
relict map                  # visual graph at http://127.0.0.1:8743
```

## The dashboard

`relict map` opens a full-screen force-directed graph of the architecture
layer (projects, tools, skills, agents, READMEs, and their dependency /
shared-component links). Everything else (stats, filters, node detail) is
floating drawers rather than fixed panels, so the graph itself stays
the primary view. A few things worth knowing:

- **Click a node → "Focus on this node"** drills into a local view centered
  on just that node and its neighbors (1 or 2 hops), with a breadcrumb
  trail back out. The camera flies there; nothing is removed from the
  graph, the rest just dims into the background.
- **Search box** finds any indexed node by name, path, description, or
  language; the **Jump to** combobox in the Filters drawer is a full
  keyboard/screen-reader path to any node, since the canvas itself is a
  mouse/touch surface.
- **Connectivity filters** (min-connections presets, orphans-only) declutter
  a few-thousand-node graph down to what matters for the question you're
  asking.
- **Deep links**: a focused view's URL (`?focus=<id>&hops=N`) is shareable
  and restores exactly that view on load.
- Exports the current view as a PNG.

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

## Accessibility

The dashboard's core interaction (the graph) is a `<canvas>`, which is a
mouse/touch surface by nature, so every action the canvas offers has a
real keyboard/screen-reader equivalent rather than being canvas-only:

- Clickable elements are real `<button>`s, not `span`/`li`/`div` with
  `onClick`: they're focusable, operable with Enter/Space, and announced
  correctly by assistive tech.
- The **Jump to** combobox (ARIA `combobox`/`listbox`/`option` pattern,
  arrow-key navigation, type-to-filter) is a complete keyboard path to any
  node on the map.
- A live region announces the selected node (name, type, relationship
  count) on selection, mirroring what the detail panel shows visually.
- Drawer and breadcrumb entrance motion respects `prefers-reduced-motion`.
- Mobile: tap targets are sized for touch, drawers go edge-to-edge instead
  of a narrow sliver, and the graph's auto-fit padding scales with the
  viewport instead of eating a fixed amount of a small screen.

## Status

Implemented and tested: scanner, classifier, manifest analyzers, SQLite
index + FTS5 search, CLI (`scan`/`search`/`show`/`status`/`verify`/
`deploys`/`embed`/`watch`/`mcp-server`/`map`/`doctor`), incremental rescans, the React/TypeScript
dashboard described above, and a portable clone-and-setup workflow
(`SETUP_PROMPT.md`) that installs, scans, and configures the Claude Code
integration on a fresh machine without depending on the original
developer's environment or database. Test suite: 256 tests, 99% line
coverage (`pytest tests/ -v`), covering the safety guarantees in the
table above plus scan/index/search/embed/watch/mcp-server behavior.

**Platform support**: Linux and macOS are tested and supported. Windows
runs (`relict doctor` will tell you so) but hasn't been run on real
Windows hardware/CI; the one known difference already handled is that
executability is inferred from file extension there instead of POSIX
permission bits, which Windows doesn't have. Open an issue if you hit
something else.

`relict deploys` (opt-in, see [`docs/USAGE.md`](docs/USAGE.md)) cross-
references your locally-scanned projects against your live GitHub repos
and Vercel deployments, using your own already-authenticated `gh`/`vercel`
CLI sessions. It never runs unless you explicitly invoke it, and it
always asks for confirmation first (`--yes` to skip the prompt once
you've decided).

`relict embed` (opt-in, requires `pip install 'relictindex[embeddings]'`)
generates local semantic embeddings for the index, stored in
`data/relict.db` alongside everything else; `relict search --semantic`
then ranks by embedding similarity instead of keyword match. The only
network access either makes is downloading the embedding model once,
the first time it ever runs on a machine; every run after that is fully
offline, and plain `relict search` (no flag) is untouched by any of this.

`relict watch` (opt-in, requires `pip install 'relictindex[watch]'`)
watches the configured roots and rescans automatically once a burst of
filesystem activity settles, instead of needing a manual `relict scan`
rerun. Makes no network calls; it calls the exact same scan path `relict
scan` does, so every safety guarantee above applies unchanged.

`relict mcp-server` (opt-in, requires `pip install 'relictindex[mcp]'`)
exposes `search`/`show`/`status` as MCP tools over stdio, so an MCP
client like Claude Code can call Relict directly instead of shelling out
to the CLI; see [`docs/CLAUDE_INTEGRATION.md`](docs/CLAUDE_INTEGRATION.md)'s
"Option C" for the exact registration command. Every tool it exposes is
read-only: none of them scan, embed, watch, or write anything, and it
makes no network calls of its own.

`relict portfolio` (curated, empty by default, no extra required) is a
different kind of thing from everything above: the rest of Relict is a
private index, and `relict map`'s `data.json` stays local-only, full stop.
`relict portfolio add <id-or-path>` lets you deliberately curate a list of
your own projects, one at a time, into a separate `portfolio.json`
(see [`docs/USAGE.md`](docs/USAGE.md)) that contains no local filesystem
paths and no file-level noise, the one output in Relict actually meant to
be deployed somewhere public. Curating a project into it doesn't mean it's
ready to publish; read what you're adding before you deploy it anywhere.

## License

[PolyForm Noncommercial 1.0.0](LICENSE): free for any noncommercial use
(personal, educational, research, nonprofit). For commercial licensing,
contact devindespair@gmail.com.
