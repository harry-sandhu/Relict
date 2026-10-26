import io
import sys

from globalindex import cli, db as db_mod, indexer


def _capture(func, *args, **kwargs):
    buf = io.StringIO()
    old = sys.stdout
    sys.stdout = buf
    try:
        rc = func(*args, **kwargs)
    finally:
        sys.stdout = old
    return rc, buf.getvalue()


def test_cmd_search_and_show(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)

    args = cli.build_parser().parse_args(["search", "audio denoising"])
    rc, out = _capture(cli.cmd_search, args)
    assert rc == 0
    assert "skill" in out

    row = test_db.execute("SELECT id FROM records WHERE record_type='skill'").fetchone()
    args = cli.build_parser().parse_args(["show", row["id"]])
    rc, out = _capture(cli.cmd_show, args)
    assert rc == 0
    assert "audio-denoising" in out


def test_cmd_status_without_any_scan(tmp_path, monkeypatch):
    conn = db_mod.connect(tmp_path / "empty.db")
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: conn)
    args = cli.build_parser().parse_args(["status"])
    rc, out = _capture(cli.cmd_status, args)
    assert rc == 0
    assert "No scan has been run yet" in out


def test_cmd_show_missing_id_returns_error(tmp_path, monkeypatch):
    conn = db_mod.connect(tmp_path / "empty2.db")
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: conn)
    args = cli.build_parser().parse_args(["show", "does-not-exist"])
    rc, _ = _capture(cli.cmd_show, args)
    assert rc == 1
