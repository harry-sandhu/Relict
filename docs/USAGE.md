# Usage

All commands are read-only with respect to your source files. `scan`
(without `--dry-run`) is the only command that writes anything, and it
only writes to `data/relict.db`.

## `relict scan [--dry-run] [--root PATH ...] [--exclude NAME ...]`

Walks the configured roots (default: `~`), classifies every file, and
(unless `--dry-run`) upserts records/relationships into the index. Safe to
re-run any time: it's fully incremental, so unchanged files are skipped from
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

## `relict search "<query>" [--semantic]`

Full-text search (SQLite FTS5 with a fallback to `LIKE` if FTS can't parse
the query) over name, description, capabilities, dependencies, language,
and path. Matches on capability/intent, not just exact names:

```bash
relict search "audio denoising"
relict search "image resize"
relict search "API authentication"
```

Each result prints its real path. **Open and read that file before
claiming it can be reused**: the index stores a classification, not a
guarantee.

If a result shares its exact filename with a handful of other indexed
records that have *different* content (not the same script copied
somewhere, an actually different version), search prints a warning
listing those paths and mtimes, newest first. This is separate from
`indexer.py`'s exact-duplicate detection (identical content hash, linked
automatically as `shares_component_with`): that catches byte-for-byte
copies, this catches the "two or three versions of the same script, one
of them stale" case a content hash can't, since any edit at all changes
the hash. Neither claims to know which copy is correct, only which was
touched most recently; read the file. To avoid noise, this only fires
for names shared by a handful of records, not a boilerplate filename
(`__init__.py`, `index.js`, ...) that legitimately exists in hundreds of
unrelated places.

`--semantic` ranks by embedding similarity instead of keyword match, using
whatever `relict embed` has already generated. Requires the `embeddings`
extra and at least one prior `relict embed` run; otherwise it prints a
clear error telling you which of the two is missing, rather than silently
falling back to keyword search.

## `relict embed [--force]`

**Opt-in, requires `pip install 'relictindex[embeddings]'`.** Generates a
local semantic embedding for every indexed record that doesn't already
have one (or every record, with `--force`), storing the vectors in their
own `embeddings` table in `data/relict.db`. This is what `relict search
--semantic` reads from; running `relict embed` again after a `relict scan`
picks up anything new or changed, incrementally.

The only network access this (or `search --semantic`) ever makes is
downloading the embedding model the first time either command runs on a
given machine; it's cached locally after that and every later run is
fully offline. `relict embed` prints that disclosure before it happens,
every time the model needs loading, not just once silently.

```bash
relict embed                 # embed anything not already embedded
relict embed --force         # re-embed everything, e.g. after a model change
relict search --semantic "find something that resizes images"
```

## `relict watch [--root PATH ...] [--debounce SECONDS]`

**Opt-in, requires `pip install 'relictindex[watch]'`.** Watches the
configured roots and triggers a real `relict scan` automatically once a
burst of filesystem activity settles, instead of you having to remember to
re-run `relict scan` by hand. Makes no network calls. Runs in the
foreground; stop it with Ctrl+C.

```bash
relict watch                          # watch the configured roots
relict watch --root ~/projects        # watch a narrower scope
relict watch --debounce 5             # wait 5s of quiet before rescanning
```

A burst of saves (editors routinely touch a file several times per save)
is coalesced into one rescan, not one per file: by default it waits 2
seconds after the last change before scanning. This is the exact same
`indexer.run_scan` path `relict scan` uses, so every safety guarantee
already documented for `scan` applies here unchanged.

A rescan over a large existing index can take several seconds (it rebuilds
the full-text search index each time, same as `relict scan` does). If you
interrupt `relict watch` (Ctrl+C) while a rescan is actively running, that
one in-flight rescan may not finish before the process exits; nothing is
corrupted either way (SQLite's WAL commit is atomic per write), you'd just
pick up those particular changes on the next scan or watch run instead.

## `relict mcp-server`

**Opt-in, requires `pip install 'relictindex[mcp]'`.** Starts an MCP
server on stdio, exposing `search`, `show`, and `status` as tools so an
MCP client (Claude Code or any other) can call Relict directly instead of
shelling out to the CLI. See docs/CLAUDE_INTEGRATION.md's "Option C" for
the exact registration command.

Every tool this exposes is read-only: none of them scan, embed, watch, or
write to the database or filesystem. `relict scan`/`embed`/`watch` stay
CLI-only commands you run deliberately; an MCP client's tool call can
never trigger them. It makes no network calls of its own.

```bash
pip install -e ".[mcp]"
relict mcp-server              # normally started by an MCP client, not run by hand
```

## `relict portfolio add|remove|list|export`

**Curated, not automatic.** Everything else in Relict is a private index
of everything the scanner finds; `portfolio` is the one part meant to be
shown to other people, and it starts empty and stays empty until you add
to it one project at a time. Nothing appears here because the scanner
found it; it appears because you ran `relict portfolio add` on it.

```bash
relict portfolio add <id-or-path>                     # curate a project/tool record
relict portfolio add <id> --name "..." --tagline "..." --url "https://github.com/..."
relict portfolio list                                 # see what's currently curated
relict portfolio remove <id-or-path>                  # drop it again
relict portfolio export                               # write dashboard/dist/portfolio.json
relict portfolio export --out somewhere/else.json      # or to a path of your choosing
```

Only `project`/`tool` records can be added; the portfolio is a list of
things to show off, not individual files. `--name`/`--tagline`/`--url`
override the record's own name/description and add a public link-out URL
the scanner can't infer on its own; leaving them off falls back to
whatever the scan already extracted.

`relict portfolio export` writes a separate file, `portfolio.json`, next
to (but never instead of) `data.json`. It contains only what you curated:
no local filesystem paths, no file-level records, nothing beyond name,
tagline, type, language, URL, and capabilities for each entry. This is the
one file in Relict actually meant to be deployed somewhere public (a
static host, GitHub Pages, Vercel); `data.json` (the full private graph
from `relict map`) is not, and must never be the thing you ship there.

**Curating something here does not mean it's ready to publish.** Read
`portfolio.json`'s actual contents before deploying it anywhere; the
command writes what you told it to, not a judgment that the project is
presentable.

In the dashboard, toggle "Portfolio" in the header to see this as a card
grid instead of the graph. If nothing has been curated yet, it says so
plainly rather than showing a blank screen.

## `relict show <id-or-path>`

Full record for one tool/project/skill/etc., plus every relationship it
participates in (`contains`, `depends_on`, `shares_component_with`, ...)
and their confidence (`verified` = derived directly from the filesystem;
`inferred` = pattern/heuristic match, e.g. a dependency name match).

```bash
relict show 279971b3da26bac2a7c4b87a92f7e6f5e7ee5a20
relict show ~/.claude/skills/audio-denoising/SKILL.md
```

## `relict status`

Record counts by type, relationship count, and details of the last scan
run. Good first command to sanity-check the index is populated and fresh.

## `relict verify`

Read-only health check: for every indexed path, confirms it still exists
and that size/mtime still match what's recorded, without writing
anything. Use this between scans to see how stale the index is before
deciding whether to re-scan.

## `relict deploys [--source github|vercel] [--yes]`

**Opt-in; one of only two Relict commands that make a network call** (the
other being `relict embed`/`search --semantic`'s one-time model download,
above). Every other command in this list is local-filesystem-only. This
one shells out to
your own already-authenticated `gh` and `vercel` CLIs to list your live
GitHub repos and Vercel projects, then stores the result in a separate
`deployments` table in `data/relict.db` (never mixed into `records`, so
it's always clear which rows came from disk vs. from a remote API).

It never runs automatically, not from `relict scan`, not from anything
else, and it always explains what it's about to do and asks `Proceed?
[y/N]` before contacting anything, unless you pass `--yes` (for
non-interactive use, after you've already decided). If `gh`/`vercel` aren't
installed or aren't logged in, that source is skipped and reported, not
treated as an error.

Each result gets a best-effort match to a locally-scanned project path by
name similarity. This is a heuristic, not authoritative; confirm with
`relict show <path>` before trusting a specific match, especially for
generically-named projects (`web`, `frontend`, `backend`, etc.) where it's
more likely to be wrong.

## `relict map [--port N] [--no-browser] [--export-only]`

Exports the current index to `dashboard/dist/data.json` and serves the
built dashboard on `http://127.0.0.1:8743` (localhost only). Requires
`dashboard/dist` to already be built (`cd dashboard && npm run build`,
once). `--export-only` just refreshes `data.json` without starting a
server, useful if you're already serving `dashboard/dist` another way.

In the dashboard: search filters and dims non-matching nodes, the
sidebar toggles record types on/off, clicking a node opens its real path,
description, and relationships in the right-hand panel. Nodes outlined in
red are flagged `missing` on the last scan.

## Configuration

Drop a `config.toml` at `~/.relict/config.toml` (or `relict.toml` in this
repo's root) to override defaults without editing source:

```toml
[scan]
roots = ["~", "/mnt/extra-projects"]
exclude_dirs = ["my_cache_dir", "huge_dataset"]
exclude_paths = ["~/Downloads/scratch"]
```
