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

This gives you a `relict` command inside the venv (`.venv/bin/relict`, or
just `relict` once the venv is activated).

## First run

```bash
source .venv/bin/activate

relict scan --dry-run          # preview scope, writes nothing
relict scan                    # commits the scan to data/relict.db
relict status
relict search "audio denoising"
relict map                     # opens the dashboard at http://127.0.0.1:8743
```

## Where things live

- `data/relict.db` — the SQLite index. Delete it to start over; nothing
  outside this repo is ever touched.
- `dashboard/dist/` — the built dashboard + the exported `data.json`
  (refreshed each time you run `relict map`).
- `~/.relict/config.toml` (optional) — override scan roots/exclusions
  without editing this repo. See `relict.toml.example`.

## Backup

The entire index is one file: `data/relict.db`. Copy it to back it up, or
to move the index between machines. Deleting it does not affect anything
scanned — the next `relict scan` rebuilds it from disk from scratch.

## Re-building the dashboard after a frontend change

```bash
cd dashboard && npm run build
```

`relict map` only regenerates `data.json`; it does not rebuild the React
app, so a UI change needs this step.
