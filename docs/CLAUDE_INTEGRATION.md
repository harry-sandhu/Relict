# Integrating Relict with Claude Code

Relict is **not** wired into Claude Code automatically by cloning or
installing it. This file explains two ways to do it, explains what each
actually does (and doesn't do), and how to install either one safely
without clobbering your existing Claude Code configuration. Nothing in
this repo edits your Claude Code configuration for you.

## Why

Claude Code starts every session with no memory of what you've already
built. Without a nudge, it will happily re-implement a tool that already
exists somewhere on disk. Relict is a local, read-only index of what you've
already built; either integration below tells Claude Code to consult it
first, before writing something new.

## Option A (recommended): install the skill

A ready-made skill lives in this repo at `integration/relict-search/`. It's
the preferred mechanism because it's the **least invasive**: it never
touches your `~/.claude/CLAUDE.md` or any other existing configuration, it
loads only when Claude Code decides it's relevant (not on every single
request), and uninstalling it is just deleting one directory.

To install it:

1. Copy the skill into your personal skills directory:
   ```bash
   cp -r integration/relict-search ~/.claude/skills/relict-search
   ```
2. Replace the `<RELICT_REPO_PATH>` placeholder inside the copied
   `~/.claude/skills/relict-search/SKILL.md` with the absolute path to
   *this* checkout (e.g. `/home/you/code/relict`):
   ```bash
   sed -i "s#<RELICT_REPO_PATH>#$(pwd)#g" ~/.claude/skills/relict-search/SKILL.md
   ```
   (On macOS's BSD `sed`, use `sed -i '' "s#...#...#g" ...` instead.)
3. If `~/.claude/skills/relict-search/` already exists from a previous
   install, this overwrites just that one directory, not anything else
   under `~/.claude/skills/`.

Claude Code will pick up a new skill automatically on its next session in
any project — no restart of anything else required.

## Option B: a `~/.claude/CLAUDE.md` snippet

If you'd rather have an always-loaded instruction instead of a
contextually-triggered skill, append this block to your own
`~/.claude/CLAUDE.md`. **Never overwrite that file** — if it already has
content, open it in an editor and add this as a new section at the end.
If it doesn't exist yet, create it with just this content. Replace
`<RELICT_REPO_PATH>` with the absolute path to this checkout before saving.

```markdown
## Relict: check before building

Before writing a new tool, script, or reusable module, consult **Relict**,
a local read-only index of this machine's existing projects, tools,
skills, and libraries, at `<RELICT_REPO_PATH>`.

1. Search by the capability you need, not just the exact words the user
   used: `cd <RELICT_REPO_PATH> && .venv/bin/relict search "<capability>"`
   (try a couple of phrasings — e.g. "resize image" and "image processing").
2. If a candidate turns up, open its real path (the `path` field) and read
   the actual source before claiming it's reusable. `relict show <id>`
   prints the full record, path, and known relationships.
3. Check its dependencies, language, and `scan_status` for fit before
   suggesting reuse. A `scan_status` of `missing` means the file was gone
   on the last scan — verify before relying on it.
4. If it fits, reuse or adapt it and say where it came from. If it's close
   but not quite right, prefer extending it over duplicating it, when that
   does not conflict with what the user actually asked for.
5. If nothing fits, proceed normally. Afterward, if you built something
   reusable, mention to the user that it could be added to Relict on their
   next `relict scan` — Relict will pick it up automatically; don't run a
   scan yourself unless asked.

Relict can be stale (it only knows what the last `relict scan` saw).
Treat it as a lead to verify, not ground truth. It never grants Claude
Code any file access beyond what this environment's tools already have.
```

## What neither option does

- Neither gives Claude Code any new filesystem permissions — Claude Code
  can only read/run what its existing tool permissions already allow.
  Relict's own database is a plain file Claude Code can read like any other.
- Neither runs automatically on every request. The skill loads when Claude
  Code's own judgment says it's relevant; the CLAUDE.md snippet is always
  loaded as context but still leaves the decision of *when* to search to
  Claude Code's normal judgment, same as any other instruction in that
  file.
- Neither registers an MCP server. If you want one later (so Relict's
  search becomes a first-class tool instead of a shell command), that
  would be a separate, explicit step — see "Optional: MCP server" below.
  **This repo does not ship an MCP server today** — don't tell a user one
  exists unless you've actually built and tested it.

## Verifying it worked

Ask Claude Code, in a *different* project directory: *"Do I already have a
tool that can denoise audio?"* (or substitute a capability you know exists
in your own index). It should run `relict search`, report the real path of
anything it finds, and open that file before answering. If it doesn't,
check that the skill/snippet installed correctly and that
`<RELICT_REPO_PATH>` was actually replaced with a real, absolute path.

## Optional: MCP server

A small MCP server wrapping `relict search` / `relict show` as tools would
let Claude Code call Relict directly instead of shelling out, and would
work the same way across editors/IDEs that speak MCP. This repo does not
ship one, and nothing registers one automatically — Relict stays a plain
CLI + SQLite file until you decide you want that and ask for it to be
built and registered in `claude mcp` / `.mcp.json` yourself.
