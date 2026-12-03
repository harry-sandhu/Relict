# Integrating Relict with Claude Code

Relict is **not** wired into Claude Code automatically by cloning or
installing it. This file explains three ways to do it, explains what each
actually does (and doesn't do), and how to install any of them safely
without clobbering your existing Claude Code configuration. Nothing in
this repo edits your Claude Code configuration for you.

## Why

Claude Code starts every session with no memory of what you've already
built. Without a nudge, it will happily re-implement a tool that already
exists somewhere on disk. Relict is a local, read-only index of what you've
already built; any integration below tells Claude Code to consult it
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
any project, with no restart of anything else required.

## Option B: a `~/.claude/CLAUDE.md` snippet

If you'd rather have an always-loaded instruction instead of a
contextually-triggered skill, append this block to your own
`~/.claude/CLAUDE.md`. **Never overwrite that file**: if it already has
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
   (try a couple of phrasings, e.g. "resize image" and "image processing").
2. If a candidate turns up, open its real path (the `path` field) and read
   the actual source before claiming it's reusable. `relict show <id>`
   prints the full record, path, and known relationships.
3. Check its dependencies, language, and `scan_status` for fit before
   suggesting reuse. A `scan_status` of `missing` means the file was gone
   on the last scan; verify before relying on it.
4. If it fits, reuse or adapt it and say where it came from. If it's close
   but not quite right, prefer extending it over duplicating it, when that
   does not conflict with what the user actually asked for.
5. If nothing fits, proceed normally. Afterward, if you built something
   reusable, mention to the user that it could be added to Relict on their
   next `relict scan`. Relict will pick it up automatically; don't run a
   scan yourself unless asked.

Relict can be stale (it only knows what the last `relict scan` saw).
Treat it as a lead to verify, not ground truth. It never grants Claude
Code any file access beyond what this environment's tools already have.
```

## Option C: register the MCP server

Options A and B have Claude Code shell out to the `relict` CLI. This
option instead registers Relict as a proper MCP server, so `search`,
`show`, and `status` become first-class tools Claude Code can call
directly, the same way across any editor or IDE that speaks MCP. The
tradeoff: it needs the `mcp` extra installed, and it's one more thing
registered in your Claude Code configuration rather than nothing at all.

Every tool this server exposes is read-only. None of them scan, embed,
watch, or write anything; `relict scan`/`embed`/`watch` stay CLI-only
commands you run deliberately. It speaks the standard MCP stdio
transport, the same local-subprocess trust boundary as any other MCP
server Claude Code spawns; it makes no network calls of its own (the one
exception elsewhere in Relict, the embeddings model's one-time download,
is unrelated to this and unaffected by it).

1. Install the extra from this checkout:
   ```bash
   source .venv/bin/activate && pip install -e ".[mcp]"
   ```
2. Register it with Claude Code, replacing `<RELICT_REPO_PATH>` with the
   absolute path to this checkout:
   ```bash
   claude mcp add relict -- <RELICT_REPO_PATH>/.venv/bin/relict mcp-server
   ```
   Or, equivalently, add this to your `.mcp.json`:
   ```json
   {
     "mcpServers": {
       "relict": {
         "command": "<RELICT_REPO_PATH>/.venv/bin/relict",
         "args": ["mcp-server"]
       }
     }
   }
   ```
3. Restart Claude Code (or start a new session) so it picks up the newly
   registered server.

## What these options do and don't do

- None of them give Claude Code any new filesystem permissions. Claude
  Code can only read/run what its existing tool permissions already
  allow. Relict's own database is a plain file Claude Code can read like
  any other, whether through a shell command (A, B) or an MCP tool call
  (C).
- A and B don't run automatically on every request. The skill loads when
  Claude Code's own judgment says it's relevant; the CLAUDE.md snippet is
  always loaded as context but still leaves the decision of *when* to
  search to Claude Code's normal judgment, same as any other instruction
  in that file. C's tools are available every session once registered,
  the same as any other MCP tool, but still only get called when Claude
  Code decides a call is relevant, not on a fixed schedule.
- Only C touches your Claude Code configuration at all (the MCP server
  registration itself); A and B are plain files outside it.

## Verifying it worked

For A or B: ask Claude Code, in a *different* project directory, *"Do I
already have a tool that can denoise audio?"* (or substitute a capability
you know exists in your own index). It should run `relict search`,
report the real path of anything it finds, and open that file before
answering. If it doesn't, check that the skill/snippet installed
correctly and that `<RELICT_REPO_PATH>` was actually replaced with a
real, absolute path.

For C: ask Claude Code to search your Relict index for something you
know is there. It should call the registered `relict` MCP server's
`search` tool directly rather than running a shell command. If it
doesn't, confirm the server is registered (`claude mcp list`) and that
the `mcp` extra is actually installed in the venv the registered command
points at.
