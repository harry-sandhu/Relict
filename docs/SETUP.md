# Setup

## Requirements

- Python 3.10+ (stdlib only for the scanner/CLI — no third-party runtime deps)
- Node.js 18+ and npm, only to build the dashboard once
- sqlite3 (bundled with Python; the `sqlite3` CLI is optional, for poking at the db)

## Install

```bash
cd /home/primordic/projects/Global

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

cd dashboard
npm install
npm run build          # produces dashboard/dist/ (static, no server needed)
cd ..
```

This gives you a `global` command inside the venv (`.venv/bin/global`, or
just `global` once the venv is activated).

## First run

```bash
source .venv/bin/activate

global scan --dry-run          # preview scope, writes nothing
global scan                    # commits the scan to data/global.db
global status
global search "audio denoising"
global map                     # opens the dashboard at http://127.0.0.1:8743
```

## Where things live

- `data/global.db` — the SQLite index. Delete it to start over; nothing
  outside this repo is ever touched.
- `dashboard/dist/` — the built dashboard + the exported `data.json`
  (refreshed each time you run `global map`).
- `~/.global/config.toml` (optional) — override scan roots/exclusions
  without editing this repo. See `global.toml.example`.

## Backup

The entire index is one file: `data/global.db`. Copy it to back it up, or
to move the index between machines. Deleting it does not affect anything
scanned — the next `global scan` rebuilds it from disk from scratch.

## Re-building the dashboard after a frontend change

```bash
cd dashboard && npm run build
```

`global map` only regenerates `data.json`; it does not rebuild the React
app, so a UI change needs this step.
