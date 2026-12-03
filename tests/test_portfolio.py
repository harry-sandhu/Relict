import io
import json
import sys

import pytest

from relictindex import cli, db as db_mod, indexer
from relictindex.exporter import export_portfolio


def _capture(func, *args, **kwargs):
    buf = io.StringIO()
    old = sys.stdout
    sys.stdout = buf
    try:
        rc = func(*args, **kwargs)
    finally:
        sys.stdout = old
    return rc, buf.getvalue()


def _first_project_id(conn):
    return conn.execute("SELECT id FROM records WHERE record_type='project' LIMIT 1").fetchone()["id"]


def _first_file_id(conn):
    """A non project/tool record, to exercise the "wrong type" rejection."""
    return conn.execute(
        "SELECT id FROM records WHERE record_type NOT IN ('project', 'tool') LIMIT 1"
    ).fetchone()["id"]


# ---- db.py: add/remove/list round-trip ----

def test_portfolio_entry_round_trip(scope_for, test_db):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    record_id = _first_project_id(test_db)

    db_mod.upsert_portfolio_entry(test_db, record_id, display_name="Custom Name", tagline="A tagline",
                                   public_url="https://example.com/repo")
    entries = db_mod.list_portfolio_entries(test_db)
    assert len(entries) == 1
    assert entries[0]["record_id"] == record_id
    assert entries[0]["display_name"] == "Custom Name"
    assert entries[0]["tagline"] == "A tagline"
    assert entries[0]["public_url"] == "https://example.com/repo"

    # upsert again overwrites rather than duplicating
    db_mod.upsert_portfolio_entry(test_db, record_id, tagline="Updated tagline")
    entries = db_mod.list_portfolio_entries(test_db)
    assert len(entries) == 1
    assert entries[0]["tagline"] == "Updated tagline"

    removed = db_mod.remove_portfolio_entry(test_db, record_id)
    assert removed is True
    assert db_mod.list_portfolio_entries(test_db) == []


def test_remove_nonexistent_entry_returns_false(test_db):
    assert db_mod.remove_portfolio_entry(test_db, "no-such-id") is False


def test_list_portfolio_entries_empty_by_default(scope_for, test_db):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    assert db_mod.list_portfolio_entries(test_db) == []


# ---- exporter.py: privacy-scrubbed export ----

def test_export_portfolio_never_contains_local_paths(scope_for, test_db, tmp_path):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    record_id = _first_project_id(test_db)
    db_mod.upsert_portfolio_entry(test_db, record_id, tagline="A reusable denoiser.")

    out_path = tmp_path / "portfolio.json"
    portfolio = export_portfolio(test_db, out_path)

    raw = out_path.read_text()
    assert str(tmp_path) not in raw
    assert "/home/" not in raw
    assert len(portfolio["projects"]) == 1
    entry = portfolio["projects"][0]
    assert "path" not in entry
    assert "project_root" not in entry
    assert entry["tagline"] == "A reusable denoiser."


def test_export_portfolio_falls_back_to_record_fields(scope_for, test_db, tmp_path):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    record_id = _first_project_id(test_db)
    row = test_db.execute("SELECT name, description FROM records WHERE id = ?", (record_id,)).fetchone()
    db_mod.upsert_portfolio_entry(test_db, record_id)  # no overrides

    portfolio = export_portfolio(test_db, tmp_path / "portfolio.json")
    entry = portfolio["projects"][0]
    assert entry["name"] == row["name"]
    assert entry["tagline"] == row["description"]


def test_export_portfolio_tolerates_malformed_capabilities_json(scope_for, test_db, tmp_path):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    record_id = _first_project_id(test_db)
    test_db.execute("UPDATE records SET capabilities = ? WHERE id = ?", ("not-valid-json{", record_id))
    test_db.commit()
    db_mod.upsert_portfolio_entry(test_db, record_id)

    portfolio = export_portfolio(test_db, tmp_path / "portfolio.json")
    assert portfolio["projects"][0]["capabilities"] == []


def test_export_portfolio_empty_when_nothing_curated(scope_for, test_db, tmp_path):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    out_path = tmp_path / "portfolio.json"
    portfolio = export_portfolio(test_db, out_path)
    assert portfolio["projects"] == []
    on_disk = json.loads(out_path.read_text())
    assert on_disk["projects"] == []


def test_export_portfolio_skips_curated_record_no_longer_in_index(scope_for, test_db, tmp_path):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    record_id = _first_project_id(test_db)
    db_mod.upsert_portfolio_entry(test_db, record_id)
    test_db.execute("DELETE FROM records WHERE id = ?", (record_id,))
    test_db.commit()

    portfolio = export_portfolio(test_db, tmp_path / "portfolio.json")
    assert portfolio["projects"] == []


# ---- cli.py: relict portfolio add/remove/list/export ----

def test_cmd_portfolio_add_and_list(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    record_id = _first_project_id(test_db)

    args = cli.build_parser().parse_args(["portfolio", "add", record_id, "--tagline", "neat tool"])
    rc, out = _capture(cli.cmd_portfolio_add, args)
    assert rc == 0
    assert "Added to portfolio" in out

    args = cli.build_parser().parse_args(["portfolio", "list"])
    rc, out = _capture(cli.cmd_portfolio_list, args)
    assert rc == 0
    assert record_id in out


def test_cmd_portfolio_list_empty_message(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    args = cli.build_parser().parse_args(["portfolio", "list"])
    rc, out = _capture(cli.cmd_portfolio_list, args)
    assert rc == 0
    assert "Portfolio is empty" in out
    assert "relict portfolio add" in out


def test_cmd_portfolio_add_rejects_unknown_id(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    args = cli.build_parser().parse_args(["portfolio", "add", "nonexistent-id"])
    rc, _ = _capture(cli.cmd_portfolio_add, args)
    assert rc == 1


def test_cmd_portfolio_add_rejects_non_project_tool_record(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    file_id = _first_file_id(test_db)

    args = cli.build_parser().parse_args(["portfolio", "add", file_id])
    rc, out = _capture(cli.cmd_portfolio_add, args)
    assert rc == 1


def test_cmd_portfolio_remove(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    record_id = _first_project_id(test_db)
    db_mod.upsert_portfolio_entry(test_db, record_id)

    args = cli.build_parser().parse_args(["portfolio", "remove", record_id])
    rc, out = _capture(cli.cmd_portfolio_remove, args)
    assert rc == 0
    assert "Removed from portfolio" in out
    assert db_mod.list_portfolio_entries(test_db) == []


def test_cmd_portfolio_remove_not_present_errors(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    args = cli.build_parser().parse_args(["portfolio", "remove", "never-added"])
    rc, _ = _capture(cli.cmd_portfolio_remove, args)
    assert rc == 1


def test_cmd_portfolio_export_writes_file(scope_for, test_db, monkeypatch, tmp_path):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    record_id = _first_project_id(test_db)
    db_mod.upsert_portfolio_entry(test_db, record_id)

    out_path = tmp_path / "custom_portfolio.json"
    args = cli.build_parser().parse_args(["portfolio", "export", "--out", str(out_path)])
    rc, out = _capture(cli.cmd_portfolio_export, args)
    assert rc == 0
    assert "Exported 1 curated project" in out
    assert out_path.exists()
    assert record_id in out_path.read_text()
    assert str(tmp_path) not in out_path.read_text()


def test_cmd_portfolio_export_default_path(scope_for, test_db, monkeypatch, tmp_path):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    monkeypatch.setattr(cli, "DASHBOARD_PORTFOLIO", tmp_path / "dashboard" / "dist" / "portfolio.json")
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)

    args = cli.build_parser().parse_args(["portfolio", "export"])
    rc, out = _capture(cli.cmd_portfolio_export, args)
    assert rc == 0
    assert (tmp_path / "dashboard" / "dist" / "portfolio.json").exists()
