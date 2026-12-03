# Relict setup prompt

Paste this whole file to Claude Code (or just say "follow SETUP_PROMPT.md")
right after cloning this repository. It walks Claude Code through getting
Relict running on **your** machine. Nothing in here depends on the
original developer's machine, home directory, or database.

**Why this is a prompt instead of a shell script**: Relict's whole job is
to build a database of things *you* already built, so you don't spend
time re-building them. Having Claude Code run the setup is the same
time-saving logic applied to the tool itself: if the thing already
exists and works, you shouldn't spend your own time typing out the install
steps by hand. It's a one-time, reviewable sequence (every step below is
plain shell commands you can read before they run), not an excuse to skip
understanding what got installed.

---

## Instructions for Claude Code

You are setting up Relict, a local-first, read-only index of the
developer's existing projects, tools, scripts, Claude Code skills/agents,
and libraries, in the repository you're currently in. Follow these steps
in order. Report honestly at each step: if something fails or can't be
verified, say so plainly rather than claiming success. Do not skip ahead
based on assumptions about what a typical setup looks like; check the
actual repository.

### 1. Read before acting

Read `README.md`, `docs/ARCHITECTURE.md`, and `docs/SETUP.md` in this repo
before running anything. They describe the real implementation: the
scanner, the SQLite index, the CLI commands, and the safety model. Do not
invent commands or flags that aren't documented or visible in
`src/relictindex/cli.py`; if you need to know exactly what a command
accepts, read that file rather than guessing.

### 2. Detect the environment

Without modifying anything, determine:

- Operating system (`uname -a` or equivalent). Relict is developed for
  Linux, expected to work on macOS, and **runs but is untested on native
  Windows** (see `docs/SETUP.md`'s Platform support section). If you're
  on Windows and not inside WSL, tell the user this before continuing so
  they know what's unverified there, then proceed unless they say
  otherwise.
- Python version (`python3 --version`), needs 3.11+.
- Whether Node.js and npm are available (`node --version`, `npm --version`),
  only needed if the user wants the visual dashboard.
- Whether this repo is already set up: does `.venv/` exist? Does
  `data/relict.db` exist? Is `dashboard/dist/` built? (Check, don't
  assume. A re-run of this prompt on an already-set-up machine should
  detect that and skip redundant work, not reinstall or rescan blindly.)
- Whether `~/.claude/CLAUDE.md` already exists, and whether
  `~/.claude/skills/` already has a `relict-search` entry from a previous
  install.

### 3. Propose the scan scope, and get approval before scanning broadly

Relict's default scan root is the user's home directory. Before running a
real scan:

- Run `relict scan --dry-run` (after install, see step 5) and show the
  user the real output: how many files, how many excluded, the breakdown
  by type, and the sample warnings. This is read-only and writes nothing.
- If the home directory is unusually large, or the user would rather scope
  it to specific project directories, offer `--root` to narrow it (see
  `docs/USAGE.md`) and re-run `--dry-run` with the narrower scope.
- **Do not run the real `relict scan` (without `--dry-run`) until the user
  has seen the dry-run output and approved the scope.** This mirrors how
  the project itself was built and tested: scope approval before any
  real write.

### 4. Check for an existing install

If `.venv/` already exists and `relict doctor` (once runnable) reports
Python/platform/data-directory checks as OK, skip reinstalling; just
verify with `relict doctor`. If `data/relict.db` already exists, tell the
user what's already indexed (`relict status`) and ask whether they want to
rescan, add more roots, or leave it as is, rather than assuming a fresh
scan is wanted.

### 5. Install

If not already set up:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Then confirm the CLI works: `relict --help` should list `scan`, `search`,
`show`, `status`, `verify`, `map`, and `doctor`. If it doesn't, stop and
report the actual error rather than proceeding.

Run `relict doctor` now. It's read-only and reports Python version,
platform, whether the data directory is writable, whether an index
already exists, and whether Node/npm and a dashboard build are present.
Resolve any `FAIL` lines before continuing; `WARN` lines (commonly: no
database yet, or Node/npm missing if the user doesn't want the dashboard)
are fine to proceed past.

Only build the dashboard if the user wants it. It's optional; the CLI is
fully usable without it:

```bash
cd dashboard && npm install && npm run build && cd ..
```

### 6. Initialize and run the scan

With the scope approved in step 3:

```bash
relict scan              # or: relict scan --root <path> [--root <path> ...]
```

The database is created fresh at `data/relict.db`. Nothing is copied from
anywhere; it's built entirely from this machine's own filesystem. Report
the summary output (files written, project roots found, errors) honestly.

### 7. Verify the index with real commands

Run, and show the actual output of, each of:

```bash
relict status
relict verify
relict search "<something you can see is actually on this machine>"
```

Pick a search term based on what the dry-run/scan output actually showed
exists (a real project name, a real language, a real tool), not a term
borrowed from this project's own documentation, since that wouldn't prove
anything about the user's machine.

### 8. Configure the Claude Code integration

Read `docs/CLAUDE_INTEGRATION.md` and follow **Option A (the skill)**
unless the user asks for the CLAUDE.md snippet instead. Concretely:

1. Check whether `~/.claude/skills/relict-search/` already exists. If it
   does, tell the user and ask before overwriting it.
2. Copy `integration/relict-search/` to `~/.claude/skills/relict-search/`.
3. Replace the `<RELICT_REPO_PATH>` placeholder in the copied
   `SKILL.md` with the absolute path to **this** checkout (not a
   placeholder, not the original developer's path; the real path on this
   machine, e.g. the output of `pwd` run from this repo's root).
4. If the user prefers the `CLAUDE.md` route instead: read their existing
   `~/.claude/CLAUDE.md` first if it exists. **Never overwrite it.** Append
   the snippet from `docs/CLAUDE_INTEGRATION.md` Option B as a new section,
   with `<RELICT_REPO_PATH>` replaced the same way. If the file doesn't
   exist, create it with just that content.

Either way, tell the user exactly what file you created or modified and
show the diff or the new content, rather than just asserting it's done.

### 9. Verify the integration actually works

Ask the user for a capability you can confirm is real on their machine
(or infer one from the scan results), then demonstrate: run
`relict search "<that capability>"` yourself and show that it returns a
real result with a real path on **this** machine. This is the same check
a future Claude Code session would do automatically once the skill/snippet
is installed; doing it now proves the integration is wired correctly
before relying on it later.

### 10. Ask before ever enabling live deployment lookup

Relict has one command, `relict deploys`, that is **not** part of the
local-only, read-only guarantee the rest of this tool makes: it shells out
to the user's own `gh`/`vercel` CLI logins to list their live GitHub repos
and Vercel projects. It never runs on its own, not as part of this setup,
not as part of `relict scan`, and it must never be run on the user's
behalf without being asked first, in those terms, in this step.

Ask the user directly: do they want to use `relict deploys` at all? Make
clear what it does (contacts GitHub/Vercel using CLIs they'd already need
to have installed and logged into themselves; stores the result locally;
nothing is sent anywhere Relict controls). If they say no, or don't
answer, do not run it; that's the default, not an edge case. If they say
yes, run `relict deploys` (it will print its own explanation and ask
`Proceed? [y/N]` again; let that prompt stand, don't pass `--yes` on
their behalf) and show the real output.

### 11. Explain ongoing use

Tell the user, concretely:

- To refresh the index after adding/removing projects: `relict scan`
  (incremental, safe to re-run, never duplicates records, flags removed
  files as `missing` rather than deleting them).
- To search: `relict search "<capability>"`.
- To inspect one result in depth: `relict show <id>`.
- To check index health without writing anything: `relict verify`.
- To check environment readiness at any time: `relict doctor`.
- To browse visually (if the dashboard was built): `relict map`.
- To cross-reference against live GitHub/Vercel deployments: `relict
  deploys`, opt-in only, per step 10; mention it exists, don't talk the
  user into enabling it.

### 12. Report completed, failed, skipped, and unverified work

End with a clear, honest summary structured as:

- **Done and verified**: steps you completed and confirmed with real
  command output (not just "should work").
- **Done but not independently verified**: e.g. you can't actually start
  a new Claude Code session to confirm the skill loads; say so rather than
  claiming it's confirmed.
- **Skipped**: e.g. the dashboard, if the user didn't want it, and why.
- **Failed**: anything that didn't work, with the actual error, not a
  guess at the cause.

Do not claim the Claude Code integration "works" in the sense of having
been exercised by a real separate Claude Code session unless you actually
observed that happen. Running `relict search` yourself in step 9 proves
the *commands* work; it does not by itself prove a *future* Claude Code
session will choose to invoke them. That depends on the skill/snippet
being installed correctly and Claude Code's own judgment at the time.
