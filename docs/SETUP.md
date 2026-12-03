# Setup

## Requirements

- Python 3.11+ (stdlib only for the scanner/CLI, no third-party runtime deps)
- Node.js 18+ and npm, only to build the dashboard once (skip if you only want the CLI)
- sqlite3 (bundled with Python; the `sqlite3` CLI is optional, for poking at the db)

## Platform support

Developed and tested on **Linux**. Expected to work on **macOS** (same POSIX
filesystem semantics: symlinks, permission bits, hidden-file conventions).
**Windows runs but hasn't been run on real Windows hardware or CI.**
Executability is already handled there (inferred from file extension
instead of the POSIX permission bits Windows doesn't have), but symlink
(reparse-point) handling is unverified; `relict doctor` will tell you this
on a Windows machine, and you should verify the safety guarantees yourself
before trusting the index there. Running inside WSL2 works like any other
Linux environment.

## Install

```bash
git clone <this-repo-url> relict
cd relict

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

cd dashboard
npm install
npm run build          # produces dashboard/dist/ (static, no server needed) -- skip if you don't want the dashboard
cd ..
```

This gives you a `relict` command inside the venv (`.venv/bin/relict`, or
just `relict` once the venv is activated).

Run `relict doctor` any time to check your environment is ready. It
verifies the Python version, platform, that the data directory is writable,
whether an index already exists, and whether Node/npm and the dashboard
build are present. It's read-only and safe to run repeatedly.

## First run

```bash
source .venv/bin/activate

relict doctor                  # confirm the environment is ready
relict scan --dry-run          # preview scope, writes nothing
relict scan                    # commits the scan to data/relict.db
relict status
relict search "audio denoising"
relict map                     # opens the dashboard at http://127.0.0.1:8743
```

The first `relict scan` scans your home directory by default. Review the
`--dry-run` output (what's included, what's excluded) before committing to
the real scan; see [`USAGE.md`](USAGE.md) for narrowing the scope.

## Where things live, and what stays private

- `data/relict.db`: the SQLite index, **created fresh on your own machine
  by your own scan**. It is never bundled with this repo, never shipped as
  a sample, and `.gitignore`d so it can't be committed by accident. Delete
  it to start over; nothing outside this repo is ever touched.
- `dashboard/dist/`: the built dashboard plus the exported `data.json`
  (refreshed each time you run `relict map`). Also gitignored; it's a
  build artifact plus your own exported data, not something to commit.
- `~/.relict/config.toml` (optional): override scan roots/exclusions
  without editing this repo. See `relict.toml.example`.

Nothing this project does ever leaves your machine: no network calls, no
telemetry, no external services, with one opt-in exception: `relict
deploys` (see `docs/USAGE.md`), which never runs unless you explicitly
invoke it and always asks for confirmation first. Every other command,
including the default setup flow above, is unaffected by this exception.
See the safety table in the top-level [`README.md`](../README.md) for
exactly what's enforced and how it's tested.

## Backup

The entire index is one file: `data/relict.db`. Copy it to back it up, or
to move the index between machines. Deleting it does not affect anything
scanned; the next `relict scan` rebuilds it from disk from scratch.

## Re-building the dashboard after a frontend change

```bash
cd dashboard && npm run build
```

`relict map` only regenerates `data.json`; it does not rebuild the React
app, so a UI change needs this step.

## Development and testing

```bash
source .venv/bin/activate
python -m pytest tests/ -v      # backend test suite
cd dashboard && npm run build   # type-checks and builds the frontend
```

See [`ARCHITECTURE.md`](ARCHITECTURE.md) for how the pieces fit together
before making changes.
