# Troubleshooting

**`relict: command not found`**
Activate the venv from wherever you cloned the repo: `source /path/to/relict/.venv/bin/activate`.
Or call it directly: `/path/to/relict/.venv/bin/relict ...`. Run `relict doctor`
once activated to confirm the rest of the environment is in order too.

**`relict map` says the dashboard isn't built**
Run `cd dashboard && npm install && npm run build` once, then `relict map`
again.

**Dashboard loads but shows "Could not load data.json"**
You opened `dist/index.html` directly as a `file://` URL, or the server
isn't running. `data.json` is fetched over HTTP; use `relict map`, which
starts a localhost server, rather than opening the file directly.

**A scan is slow**
Most of the cost is directory traversal across a large home directory.
Narrow scope with `--root` while iterating, and check `relict status`
afterward for `dirs_excluded`. If it's low, your exclusion list probably
isn't catching a large noisy directory (large data dumps, model weight
caches, etc.); add it via `--exclude NAME` or `~/.relict/config.toml`.

**A tool/project you know exists doesn't show up in search**
Run `relict scan` (not just `--dry-run`) so it's actually written, then
`relict status` to confirm `total_records` grew. If it's in a directory
whose basename starts with `.` (other than `.claude`/`.github`), it's
excluded by default; add it to `ALLOWED_HIDDEN_DIR_NAMES` equivalent via
config, or move it, or ask for that exclusion rule to be relaxed.

**A record's description is empty or `[content not read: ...]`**
That's by design for `.env`, private keys, and other credential-shaped
files; their content is never read. For other files, an empty
description usually means no README/manifest `description` field was
found, or the file was too large/binary to analyze (`scan_status`).

**I want to undo a scan**
Delete `data/relict.db` (and the `-wal`/`-shm` files next to it if
present). Nothing outside this repo is touched by that deletion: your
original files are never modified by Relict in the first place.

**Permission errors during scan**
Expected for some system/app directories; they're recorded as
`scan_status = error` with a warning, and scanning continues. Check
`relict scan`'s "Sample warnings" output, or query
`SELECT path, warnings FROM records WHERE scan_status='error'` directly
against `data/relict.db` with the `sqlite3` CLI.

**`.ts` files show up as `component` (TypeScript), not video**
`.ts` is ambiguous between TypeScript source and MPEG transport-stream
video. Since this is a developer machine, TypeScript wins: `.ts` is
deliberately excluded from the video extension list (see
`config.VIDEO_EXTENSIONS`), so TypeScript files get analyzed normally. A
genuine `.ts` video file will instead go through the normal binary-sniff
path (read up to the 300KB cap to detect it's binary, never decoded as
video) and end up classified as a generic `component` with no
description. This is a known, accepted tradeoff, not a bug.

**Why doesn't Relict index my Claude Code session history / shell snapshots?**
On purpose. `~/.claude/` holds developer-authored content (skills, agents,
commands, hooks, plugins, settings) right alongside Claude Code's own
session/runtime data (conversation transcripts in `projects/`, env-var
dumps in `session-env/`, shell history in `shell-snapshots/`, per-file
edit backups in `file-history/`, telemetry, etc.). Only the former is
scanned (`config.CLAUDE_DIR_INCLUDE_SUBDIRS` / `CLAUDE_DIR_INCLUDE_FILES`
inside any directory named `.claude`); the latter is skipped entirely,
unopened, because `session-env`/`shell-snapshots` in particular can hold
exported secrets and conversation transcripts can hold anything you've
ever pasted into a session. This applies to every `.claude/` directory
found (home or per-project), not just `~/.claude`.

**`relict doctor` reports a FAIL**
The exit code is non-zero and setup should stop there. Each line names
the problem and the fix (e.g. an unwritable data directory, a Python
version below 3.11). WARN lines are informational and safe to proceed
past (no database yet before the first scan, Node/npm missing if you only
want the CLI, etc.).

**Running on Windows**
Runs, but hasn't been run on real Windows hardware or CI; see
[`SETUP.md`](SETUP.md#platform-support) for what's already handled
(executable detection) versus what's unverified (symlink/reparse-point
handling). WSL2 works like any other Linux environment if you'd rather
avoid the unverified native path entirely.

**I suspect a secret leaked into the index**
Search for it: `relict search "<suspected value>"`. If found, report
which file/parser let it through (open an issue in your own notes, or fix
`secrets.SENSITIVE_FILENAME_PATTERNS` / `secrets.redact` and re-scan).
Sensitive files (`.env*`, private keys, credential stores) are supposed
to never have their content read at all. If one shows a real description
instead of `[content not read: ...]`, that's a bug in
`secrets.is_sensitive_file` worth fixing before trusting the index further.
