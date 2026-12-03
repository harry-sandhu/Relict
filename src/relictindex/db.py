"""SQLite storage layer for Relict. Local-first, single file, no network."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    id TEXT PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    project_root TEXT,
    record_type TEXT NOT NULL,
    name TEXT,
    language TEXT,
    extension TEXT,
    size_bytes INTEGER,
    mtime REAL,
    first_indexed_at REAL,
    last_indexed_at REAL,
    content_hash TEXT,
    description TEXT,
    capabilities TEXT,      -- JSON array
    dependencies TEXT,      -- JSON array
    entry_points TEXT,      -- JSON array
    invocation TEXT,
    confidence TEXT,
    scan_status TEXT,
    warnings TEXT,          -- JSON array
    is_executable INTEGER DEFAULT 0,
    is_symlink INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_records_project_root ON records(project_root);
CREATE INDEX IF NOT EXISTS idx_records_type ON records(record_type);
CREATE INDEX IF NOT EXISTS idx_records_hash ON records(content_hash);
CREATE INDEX IF NOT EXISTS idx_records_name ON records(name);

CREATE TABLE IF NOT EXISTS relationships (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    src_id TEXT NOT NULL,
    dst_id TEXT,
    dst_label TEXT,
    rel_type TEXT NOT NULL,
    confidence TEXT NOT NULL,
    evidence TEXT,
    UNIQUE(src_id, dst_id, dst_label, rel_type)
);
CREATE INDEX IF NOT EXISTS idx_rel_src ON relationships(src_id);
CREATE INDEX IF NOT EXISTS idx_rel_dst ON relationships(dst_id);

CREATE TABLE IF NOT EXISTS scan_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    root TEXT,
    dry_run INTEGER,
    started_at REAL,
    finished_at REAL,
    files_seen INTEGER,
    files_written INTEGER,
    files_skipped INTEGER,
    dirs_excluded INTEGER,
    errors INTEGER,
    notes TEXT
);

CREATE VIRTUAL TABLE IF NOT EXISTS records_fts USING fts5(
    id UNINDEXED, name, description, capabilities, dependencies, path, tokenize='porter'
);

-- Populated only by `relict deploys`, which is opt-in and never runs as
-- part of `relict scan`. Unlike `records`, these rows come from a network
-- call (the user's own already-authenticated `gh`/`vercel` CLI), not the
-- filesystem -- kept in a separate table so that fact is never ambiguous.
CREATE TABLE IF NOT EXISTS deployments (
    id TEXT PRIMARY KEY,         -- "<source>:<name>"
    source TEXT NOT NULL,        -- 'github' | 'vercel'
    name TEXT NOT NULL,
    url TEXT,
    is_private INTEGER DEFAULT 0,
    remote_updated_at TEXT,      -- ISO timestamp as reported by the remote API
    matched_record_path TEXT,    -- best-effort link to a records.path, or NULL
    fetched_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_deployments_source ON deployments(source);

-- Populated only by `relict embed`, which is opt-in and requires the
-- `embeddings` extra. Vectors are stored as packed floats (see
-- embeddings.pack_vector), not JSON, to keep this cheap at scale.
CREATE TABLE IF NOT EXISTS embeddings (
    record_id TEXT PRIMARY KEY,
    model_name TEXT NOT NULL,
    vector BLOB NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_embeddings_model ON embeddings(model_name);

-- Populated only by `relict portfolio add`, one record at a time, explicit
-- and curated: nothing appears here just because the scanner found it.
-- This is the only data in Relict meant to ever be exported somewhere
-- public (see exporter.export_portfolio / `relict portfolio export`) --
-- deliberately a separate, opt-in table from the full private index, which
-- stays local-only (`relict map`'s data.json is never this).
CREATE TABLE IF NOT EXISTS portfolio_entries (
    record_id TEXT PRIMARY KEY,
    added_at REAL NOT NULL,
    display_name TEXT,
    tagline TEXT,
    public_url TEXT
);
"""


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    db_path = db_path or config.DB_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


def upsert_record(conn: sqlite3.Connection, rec: dict) -> None:
    now = time.time()
    existing = conn.execute("SELECT first_indexed_at FROM records WHERE id = ?", (rec["id"],)).fetchone()
    first_indexed_at = existing["first_indexed_at"] if existing else now
    conn.execute(
        """
        INSERT INTO records (
            id, path, project_root, record_type, name, language, extension,
            size_bytes, mtime, first_indexed_at, last_indexed_at, content_hash,
            description, capabilities, dependencies, entry_points, invocation,
            confidence, scan_status, warnings, is_executable, is_symlink
        ) VALUES (
            :id, :path, :project_root, :record_type, :name, :language, :extension,
            :size_bytes, :mtime, :first_indexed_at, :last_indexed_at, :content_hash,
            :description, :capabilities, :dependencies, :entry_points, :invocation,
            :confidence, :scan_status, :warnings, :is_executable, :is_symlink
        )
        ON CONFLICT(path) DO UPDATE SET
            project_root=excluded.project_root, record_type=excluded.record_type,
            name=excluded.name, language=excluded.language, extension=excluded.extension,
            size_bytes=excluded.size_bytes, mtime=excluded.mtime,
            last_indexed_at=excluded.last_indexed_at, content_hash=excluded.content_hash,
            description=excluded.description, capabilities=excluded.capabilities,
            dependencies=excluded.dependencies, entry_points=excluded.entry_points,
            invocation=excluded.invocation, confidence=excluded.confidence,
            scan_status=excluded.scan_status, warnings=excluded.warnings,
            is_executable=excluded.is_executable, is_symlink=excluded.is_symlink
        """,
        {
            **rec,
            "first_indexed_at": first_indexed_at,
            "last_indexed_at": now,
            "capabilities": json.dumps(rec.get("capabilities") or []),
            "dependencies": json.dumps(rec.get("dependencies") or []),
            "entry_points": json.dumps(rec.get("entry_points") or []),
            "warnings": json.dumps(rec.get("warnings") or []),
        },
    )


def upsert_relationship(conn: sqlite3.Connection, src_id: str, dst_id: str | None,
                         dst_label: str | None, rel_type: str, confidence: str,
                         evidence: str = "") -> None:
    conn.execute(
        """
        INSERT INTO relationships (src_id, dst_id, dst_label, rel_type, confidence, evidence)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(src_id, dst_id, dst_label, rel_type) DO UPDATE SET
            confidence=excluded.confidence, evidence=excluded.evidence
        """,
        (src_id, dst_id, dst_label, rel_type, confidence, evidence),
    )


def mark_missing(conn: sqlite3.Connection, root: str, seen_paths: set[str]) -> int:
    """Mark records under `root` whose path was not observed in this scan as missing.
    Never deletes rows or touches files -- purely a status flag update."""
    cur = conn.execute(
        "SELECT path FROM records WHERE path LIKE ? AND scan_status != 'missing'",
        (root.rstrip("/") + "/%",),
    )
    rows = [r["path"] for r in cur.fetchall()]
    missing = [p for p in rows if p not in seen_paths]
    for p in missing:
        conn.execute("UPDATE records SET scan_status='missing', last_indexed_at=? WHERE path=?",
                     (time.time(), p))
    return len(missing)


def rebuild_fts(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM records_fts")
    conn.execute(
        "INSERT INTO records_fts (id, name, description, capabilities, dependencies, path) "
        "SELECT id, COALESCE(name,''), COALESCE(description,''), COALESCE(capabilities,''), "
        "COALESCE(dependencies,''), path FROM records WHERE scan_status != 'missing'"
    )


def search(conn: sqlite3.Connection, query: str, limit: int = 25) -> list[sqlite3.Row]:
    fts_query = " OR ".join(f'"{tok}"*' for tok in query.split() if tok) or '""'
    try:
        rows = conn.execute(
            """
            SELECT r.* FROM records_fts
            JOIN records r ON r.id = records_fts.id
            WHERE records_fts MATCH ? AND r.scan_status != 'missing'
            ORDER BY rank, r.mtime DESC LIMIT ?
            """,
            (fts_query, limit),
        ).fetchall()
        if rows:
            return rows
    except sqlite3.OperationalError:
        pass
    like = f"%{query}%"
    return conn.execute(
        """
        SELECT * FROM records
        WHERE scan_status != 'missing' AND (
            name LIKE ? OR description LIKE ? OR path LIKE ? OR
            dependencies LIKE ? OR capabilities LIKE ? OR language LIKE ?
        ) ORDER BY mtime DESC LIMIT ?
        """,
        (like, like, like, like, like, like, limit),
    ).fetchall()


def find_name_variants(conn: sqlite3.Connection, name: str, exclude_id: str | None = None) -> list[sqlite3.Row]:
    """Other non-missing records sharing this exact name, newest first.

    Catches the "two or three copies of the same script, one of them stale"
    case: content_hash-based duplicate detection (indexer.py) only links
    byte-identical files, so a script that drifted even slightly from its
    other copies shows up here by name instead, with no claim about which
    copy is "correct" -- just which one was touched most recently."""
    if not name:
        return []
    rows = conn.execute(
        "SELECT id, path, mtime, content_hash FROM records "
        "WHERE name = ? AND scan_status != 'missing' ORDER BY mtime DESC LIMIT 20",
        (name,),
    ).fetchall()
    # A name shared by many unrelated projects (__init__.py, index.js, README.md,
    # ...) is a generic/boilerplate filename, not "the same script, drifted" --
    # the signal this function exists for is a *handful* of copies, not hundreds.
    if len(rows) > 8:
        return []
    distinct_hashes = {r["content_hash"] for r in rows if r["content_hash"]}
    if len(distinct_hashes) <= 1:
        return []  # same name, but identical content (or no hash) -- not a "versions" situation
    if exclude_id:
        rows = [r for r in rows if r["id"] != exclude_id]
    return rows


def get_record(conn: sqlite3.Connection, id_or_path: str) -> sqlite3.Row | None:
    row = conn.execute("SELECT * FROM records WHERE id = ?", (id_or_path,)).fetchone()
    if row:
        return row
    return conn.execute("SELECT * FROM records WHERE path = ?", (id_or_path,)).fetchone()


def get_relationships(conn: sqlite3.Connection, record_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM relationships WHERE src_id = ? OR dst_id = ?", (record_id, record_id)
    ).fetchall()


def stats(conn: sqlite3.Connection) -> dict:
    total = conn.execute("SELECT COUNT(*) c FROM records").fetchone()["c"]
    missing = conn.execute("SELECT COUNT(*) c FROM records WHERE scan_status='missing'").fetchone()["c"]
    by_type = conn.execute("SELECT record_type, COUNT(*) c FROM records GROUP BY record_type").fetchall()
    last_scan = conn.execute("SELECT * FROM scan_runs ORDER BY id DESC LIMIT 1").fetchone()
    rel_count = conn.execute("SELECT COUNT(*) c FROM relationships").fetchone()["c"]
    return {
        "total_records": total,
        "missing_records": missing,
        "by_type": {r["record_type"]: r["c"] for r in by_type},
        "relationships": rel_count,
        "last_scan": dict(last_scan) if last_scan else None,
    }


def replace_deployments(conn: sqlite3.Connection, source: str, rows: list[dict]) -> None:
    """Replace all stored deployments for one source (github/vercel) with a fresh set.
    Full replace, not upsert -- a repo/project removed on the remote should
    disappear here too, rather than accumulating stale entries forever."""
    now = time.time()
    conn.execute("DELETE FROM deployments WHERE source = ?", (source,))
    for r in rows:
        conn.execute(
            """
            INSERT INTO deployments (id, source, name, url, is_private, remote_updated_at,
                                      matched_record_path, fetched_at)
            VALUES (:id, :source, :name, :url, :is_private, :remote_updated_at,
                    :matched_record_path, :fetched_at)
            """,
            {**r, "id": f"{source}:{r['name']}", "source": source, "fetched_at": now},
        )
    conn.commit()


def list_deployments(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM deployments ORDER BY source, name").fetchall()


def upsert_embedding(conn: sqlite3.Connection, record_id: str, model_name: str, vector: list[float]) -> None:
    from .embeddings import pack_vector

    conn.execute(
        """
        INSERT INTO embeddings (record_id, model_name, vector, created_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(record_id) DO UPDATE SET
            model_name=excluded.model_name, vector=excluded.vector, created_at=excluded.created_at
        """,
        (record_id, model_name, pack_vector(vector), time.time()),
    )


def has_embedding(conn: sqlite3.Connection, record_id: str, model_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM embeddings WHERE record_id = ? AND model_name = ?", (record_id, model_name)
    ).fetchone()
    return row is not None


def count_embeddings(conn: sqlite3.Connection, model_name: str | None = None) -> int:
    if model_name is None:
        return conn.execute("SELECT COUNT(*) c FROM embeddings").fetchone()["c"]
    return conn.execute(
        "SELECT COUNT(*) c FROM embeddings WHERE model_name = ?", (model_name,)
    ).fetchone()["c"]


def iter_embeddings(conn: sqlite3.Connection, model_name: str):
    """Yields (record_id, vector) for every stored embedding of `model_name`
    whose record is not flagged missing."""
    from .embeddings import unpack_vector

    rows = conn.execute(
        """
        SELECT e.record_id, e.vector FROM embeddings e
        JOIN records r ON r.id = e.record_id
        WHERE e.model_name = ? AND r.scan_status != 'missing'
        """,
        (model_name,),
    ).fetchall()
    for row in rows:
        yield row["record_id"], unpack_vector(row["vector"])


def start_scan_run(conn: sqlite3.Connection, root: str, dry_run: bool) -> int:
    cur = conn.execute(
        "INSERT INTO scan_runs (root, dry_run, started_at) VALUES (?, ?, ?)",
        (root, int(dry_run), time.time()),
    )
    conn.commit()
    return cur.lastrowid


def finish_scan_run(conn: sqlite3.Connection, run_id: int, **kwargs) -> None:
    kwargs["finished_at"] = time.time()
    fields = ", ".join(f"{k}=:{k}" for k in kwargs)
    conn.execute(f"UPDATE scan_runs SET {fields} WHERE id=:id", {**kwargs, "id": run_id})
    conn.commit()


def upsert_portfolio_entry(conn: sqlite3.Connection, record_id: str, display_name: str | None = None,
                            tagline: str | None = None, public_url: str | None = None) -> None:
    conn.execute(
        """
        INSERT INTO portfolio_entries (record_id, added_at, display_name, tagline, public_url)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(record_id) DO UPDATE SET
            display_name=excluded.display_name, tagline=excluded.tagline, public_url=excluded.public_url
        """,
        (record_id, time.time(), display_name, tagline, public_url),
    )
    conn.commit()


def remove_portfolio_entry(conn: sqlite3.Connection, record_id: str) -> bool:
    cur = conn.execute("DELETE FROM portfolio_entries WHERE record_id = ?", (record_id,))
    conn.commit()
    return cur.rowcount > 0


def list_portfolio_entries(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM portfolio_entries ORDER BY added_at").fetchall()
