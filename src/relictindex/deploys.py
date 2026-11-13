"""Opt-in live deployment lookup via the user's own `gh`/`vercel` CLIs.

This is the one place in Relict that makes a network call. Everything else
in this project is local-filesystem-only by design (see README.md). That
guarantee still holds for every other command -- this module only runs when
explicitly invoked via `relict deploys`, and only after the CLI has shown
the user what it's about to do and gotten a yes (`--yes` to skip the
prompt in non-interactive use).

It never stores or requests credentials itself: it shells out to `gh` and
`vercel`, which must already be installed and logged in under the user's
own account. If either isn't available or isn't authenticated, that source
is skipped and reported, not treated as an error.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field


@dataclass
class DeploySummary:
    source: str
    available: bool
    reason: str = ""
    rows: list[dict] = field(default_factory=list)


def _run(cmd: list[str], timeout: int = 30) -> tuple[int, str, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", "not found"
    except subprocess.TimeoutExpired:
        return 124, "", "timed out"


def fetch_github(limit: int = 200) -> DeploySummary:
    if not shutil.which("gh"):
        return DeploySummary("github", False, "`gh` CLI not found on PATH")
    code, out, err = _run(["gh", "auth", "status"], timeout=15)
    if code != 0:
        return DeploySummary("github", False, f"`gh` not authenticated: {err.strip() or out.strip()}")
    code, out, err = _run([
        "gh", "repo", "list", "--limit", str(limit), "--no-archived",
        "--json", "name,isPrivate,url,pushedAt,description",
    ], timeout=30)
    if code != 0:
        return DeploySummary("github", False, f"`gh repo list` failed: {err.strip()}")
    try:
        data = json.loads(out)
    except json.JSONDecodeError as e:
        return DeploySummary("github", False, f"could not parse `gh` output: {e}")
    rows = [
        {
            "name": r["name"],
            "url": r.get("url"),
            "is_private": int(bool(r.get("isPrivate"))),
            "remote_updated_at": r.get("pushedAt"),
        }
        for r in data
    ]
    return DeploySummary("github", True, rows=rows)


_VERCEL_ROW_RE = re.compile(
    r"^\s{2}(\S.*?)\s{2,}(https://\S+|-)\s{2,}(\S+)\s{2,}"
)


def fetch_vercel(timeout: int = 30) -> DeploySummary:
    if not shutil.which("vercel"):
        return DeploySummary("vercel", False, "`vercel` CLI not found on PATH")
    code, out, err = _run(["vercel", "whoami"], timeout=15)
    if code != 0:
        return DeploySummary("vercel", False, f"`vercel` not authenticated: {err.strip() or out.strip()}")

    rows: list[dict] = []
    next_cursor: str | None = None
    for _ in range(10):  # hard cap on pagination to bound the number of network calls
        cmd = ["vercel", "projects", "ls"]
        if next_cursor:
            cmd += ["--next", next_cursor]
        code, out, err = _run(cmd, timeout=timeout)
        if code != 0:
            if rows:
                break  # keep what we already fetched rather than discarding it
            return DeploySummary("vercel", False, f"`vercel projects ls` failed: {err.strip()}")
        # The Vercel CLI prints the actual table on stderr (stdout is empty for this
        # subcommand as of CLI 65.x) -- parse whichever stream actually has the rows.
        page_rows, next_cursor = _parse_vercel_page(out if "Project Name" in out else err)
        rows.extend(page_rows)
        if not next_cursor:
            break
    return DeploySummary("vercel", True, rows=rows)


def _parse_vercel_page(out: str) -> tuple[list[dict], str | None]:
    rows: list[dict] = []
    for line in out.splitlines():
        m = _VERCEL_ROW_RE.match(line)
        if not m:
            continue
        name, url, updated = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
        if name.lower() == "project name":  # header row
            continue
        rows.append({
            "name": name,
            "url": url if url != "-" else None,
            "is_private": 0,  # Vercel CLI doesn't expose this in the list view
            "remote_updated_at": updated,
        })
    next_match = re.search(r"--next\s+(\d+)", out)
    return rows, next_match.group(1) if next_match else None


def match_record_path(name: str, record_paths: list[str]) -> str | None:
    """Best-effort link from a repo/project name to a locally-scanned project
    path, by loose substring matching on path segments. Not authoritative --
    `relict show` on the matched path is how you confirm it's the right one."""
    norm = re.sub(r"[^a-z0-9]", "", name.lower())
    if not norm:
        return None
    best: str | None = None
    for path in record_paths:
        segment = path.rstrip("/").rsplit("/", 1)[-1]
        seg_norm = re.sub(r"[^a-z0-9]", "", segment.lower())
        if seg_norm and (seg_norm == norm or seg_norm in norm or norm in seg_norm):
            if best is None or len(seg_norm) > len(re.sub(r"[^a-z0-9]", "", best.rsplit("/", 1)[-1].lower())):
                best = path
    return best
