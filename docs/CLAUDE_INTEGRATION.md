# Integrating Global with Claude Code

Global is **not** wired into Claude Code automatically. This file gives you a
snippet to add to your own `~/.claude/CLAUDE.md` yourself, and explains what
it does. Nothing in this repo edits that file for you.

## Why

Claude Code starts every session with no memory of what you've already
built. Without a nudge, it will happily re-implement a tool that already
exists somewhere on disk. Global is a local, read-only index of what you've
already built; this snippet tells Claude Code to consult it first.

## What to add

Open `~/.claude/CLAUDE.md` in an editor and append the block below (don't
replace anything that's already there). If the file doesn't exist yet,
create it with just this content.

```markdown
## Global: check before building

Before writing a new tool, script, or reusable module, consult **Global**,
a local read-only index of this machine's existing projects, tools,
skills, and libraries, at `/home/primordic/projects/Global`.

1. Search by the capability you need, not just the exact words the user
   used: `cd /home/primordic/projects/Global && .venv/bin/global search "<capability>"`
   (try a couple of phrasings — e.g. "resize image" and "image processing").
2. If a candidate turns up, open its real path (the `path` field) and read
   the actual source before claiming it's reusable. `global show <id>`
   prints the full record, path, and known relationships.
3. Check its dependencies, language, and `scan_status` for fit before
   suggesting reuse. A `scan_status` of `missing` means the file was gone
   on the last scan — verify before relying on it.
4. If it fits, reuse or adapt it and say where it came from. If it's close
   but not quite right, prefer extending it over duplicating it, when that
   does not conflict with what the user actually asked for.
5. If nothing fits, proceed normally. Afterward, if you built something
   reusable, mention to the user that it could be added to Global on their
   next `global scan` — Global will pick it up automatically; don't run a
   scan yourself unless asked.

Global can be stale (it only knows what the last `global scan` saw).
Treat it as a lead to verify, not ground truth. It never grants Claude
Code any file access beyond what this environment's tools already have.
```

## What this does *not* do

- It does not give Claude Code any new filesystem permissions — Claude
  Code can only read/run what its existing tool permissions already allow.
  Global's own database is a plain file Claude Code can read like any other.
- It does not run automatically. Claude Code reads the instruction and
  decides, per the normal rules, whether to run `global search`/`global show`.
- It does not register an MCP server. If you want one later (so Global's
  search becomes a first-class tool instead of a shell command), that
  would be a separate, explicit step — see "Optional: MCP server" below.

## Verifying it worked

Ask Claude Code, in a *different* project directory: *"Do I already have a
tool that can denoise audio?"* It should run `global search`, report the
real path of anything it finds, and open that file before answering.

## Optional: MCP server

A small MCP server wrapping `global search` / `global show` as tools would
let Claude Code call Global directly instead of shelling out, and would
work the same way across editors/IDEs that speak MCP. This repo does not
ship one yet, and nothing registers one automatically — Global stays a
plain CLI + SQLite file until you decide you want that and ask for it to
be built and registered in `claude mcp` / `.mcp.json` yourself.
