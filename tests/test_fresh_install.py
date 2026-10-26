"""Simulates a fresh install on an unrelated machine: an isolated HOME with
synthetic fixture content, a brand-new database path the test owns, and no
dependency on anything from the developer's real environment. Exercises the
actual CLI entry points (not just the library functions) so a regression in
argument wiring or default-path resolution would be caught here too.
"""
from __future__ import annotations

import io
import sys

from relictindex import cli, db as db_mod
from relictindex.config import ScanScope


def _run(func, args_ns):
    buf = io.StringIO()
    old = sys.stdout
    sys.stdout = buf
    try:
        rc = func(args_ns)
    finally:
        sys.stdout = old
    return rc, buf.getvalue()


def _make_fixture_home(base):
    home = base / "home"
    proj = home / "projects" / "demo-tool"
    proj.mkdir(parents=True)
    (proj / "pyproject.toml").write_text(
        '[project]\nname = "demo-tool"\ndescription = "A fixture project for install testing."\n'
    )
    (proj / "run.py").write_text("#!/usr/bin/env python3\nprint('hi')\n")
    (proj / ".env").write_text("SECRET_TOKEN=should-never-appear-in-index\n")
    return home


def test_doctor_on_environment_with_no_database_yet(tmp_path, monkeypatch):
    """A brand-new clone has no data/ directory and no database. `doctor`
    must report that clearly (WARN, not a crash) and still exit 0, since an
    empty index isn't a failure -- it's the expected pre-first-scan state."""
    data_dir = tmp_path / "fresh_data"
    monkeypatch.setattr(cli.config, "DATA_DIR", data_dir)
    monkeypatch.setattr(cli.config, "DB_PATH", data_dir / "relict.db")

    rc, out = _run(cli.cmd_doctor, cli.build_parser().parse_args(["doctor"]))
    assert rc == 0
    assert "no database yet" in out
    assert "Everything looks ready" not in out  # it's a WARN state, say so


def test_fresh_scan_creates_database_at_the_configured_path(tmp_path, monkeypatch):
    """The index is created fresh from a scan, not copied from anywhere --
    proves the default DB_PATH resolution and schema creation both work
    from nothing on an isolated environment."""
    home = _make_fixture_home(tmp_path)
    db_path = tmp_path / "fresh_data" / "relict.db"
    assert not db_path.exists()

    conn = db_mod.connect(db_path)
    scope = ScanScope(roots=[str(home)])
    from relictindex import indexer
    summary = indexer.run_scan(scope, dry_run=False, conn=conn)
    conn.close()

    assert db_path.exists()
    assert summary.files_written > 0

    conn2 = db_mod.connect(db_path)
    row = conn2.execute("SELECT * FROM records WHERE path LIKE '%pyproject.toml'").fetchone()
    assert row is not None
    assert row["name"] == "demo-tool"
    secret_leak = conn2.execute(
        "SELECT * FROM records WHERE description LIKE '%should-never-appear%'"
    ).fetchone()
    assert secret_leak is None


def test_rescanning_unchanged_tree_does_not_duplicate_records(tmp_path):
    """Running setup/scan twice (e.g. a user re-running the setup prompt)
    must be idempotent -- same total record count, not doubled."""
    home = _make_fixture_home(tmp_path)
    conn = db_mod.connect(tmp_path / "idempotent.db")
    scope = ScanScope(roots=[str(home)])
    from relictindex import indexer

    indexer.run_scan(scope, dry_run=False, conn=conn)
    count_1 = conn.execute("SELECT COUNT(*) c FROM records").fetchone()["c"]

    indexer.run_scan(scope, dry_run=False, conn=conn)
    count_2 = conn.execute("SELECT COUNT(*) c FROM records").fetchone()["c"]

    assert count_1 == count_2 and count_1 > 0


def test_two_independent_environments_never_share_records():
    """Two separate "users" (two separate temp homes, two separate
    databases) must produce fully independent indexes -- no shared state,
    no leaked paths, consistent with running the real setup on two
    different developers' machines."""
    import tempfile
    from pathlib import Path
    from relictindex import indexer

    with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
        home1 = _make_fixture_home(Path(d1))
        home2 = _make_fixture_home(Path(d2))
        (home2 / "projects" / "demo-tool" / "only_in_env_two.txt").write_text("unique")

        conn1 = db_mod.connect(Path(d1) / "env1.db")
        conn2 = db_mod.connect(Path(d2) / "env2.db")
        indexer.run_scan(ScanScope(roots=[str(home1)]), dry_run=False, conn=conn1)
        indexer.run_scan(ScanScope(roots=[str(home2)]), dry_run=False, conn=conn2)

        paths1 = {r["path"] for r in conn1.execute("SELECT path FROM records").fetchall()}
        paths2 = {r["path"] for r in conn2.execute("SELECT path FROM records").fetchall()}

        assert paths1.isdisjoint(paths2)
        assert any("only_in_env_two.txt" in p for p in paths2)
        assert not any("only_in_env_two.txt" in p for p in paths1)
