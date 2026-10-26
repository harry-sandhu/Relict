---
name: relict-search
description: Check Relict, a local read-only index of this machine's existing projects, tools, scripts, skills, agents, and libraries, before writing a new tool, script, reusable module, or Claude Code skill/agent. Use whenever a task looks like it might duplicate something that already exists -- a capability, a utility, a wrapper around an API, a data-processing script -- not for every trivial request.
---

# Relict: check before building

This machine has **Relict**, a local, read-only index of projects, tools,
skills, agents, and libraries already built here, checked out at:

    <RELICT_REPO_PATH>

It never grants you any file access beyond what your existing tools already
have, and it can be stale (it only knows what the last `relict scan` saw) --
treat a match as a lead to verify by reading the real file, not as ground
truth.

## When to use this

Before writing a new tool, script, reusable module, or Claude Code
skill/agent, and the task looks like it could duplicate something that
already exists on this machine. Skip it for trivial, one-off requests where
nothing would plausibly already exist (a single inline edit, a one-line
fix). Search by the capability or intent involved, not necessarily the
user's exact wording.

## How

1. Search by capability, trying a couple of phrasings if the first comes up
   empty:
   ```bash
   cd <RELICT_REPO_PATH> && .venv/bin/relict search "<capability>"
   ```
   e.g. `relict search "resize image"` and, if that's thin, `relict search "image processing"`.
2. If a candidate turns up, open its real path (the `path` field in the
   result) and read the actual source before claiming it's reusable.
   `relict show <id>` prints the full record, its real path, and known
   relationships (what it depends on, what shares code with it).
3. Check its language, dependencies, and `scan_status` for fit. A
   `scan_status` of `missing` means the file was gone on the last scan --
   verify it still exists before relying on it.
4. If it fits, reuse or adapt it and tell the user where it came from (the
   real path). If it's close but not quite right, prefer extending it over
   duplicating it, when that doesn't conflict with what the user actually
   asked for.
5. If nothing fits, proceed normally -- this is expected, not a failure.
   If you end up building something reusable, you can mention to the user
   that it'll show up in Relict on their next `relict scan`; don't run a
   scan yourself unless asked.

## What this does not do

It does not give you any new filesystem permissions -- `relict search`/`relict
show` are plain read-only commands you run like any other shell command,
subject to your normal tool permissions. It does not run automatically; you
decide, per the guidance above, whether a given task warrants a check.
