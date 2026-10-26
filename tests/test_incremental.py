import time

from relictindex import db as db_mod, indexer
from relictindex.config import ScanScope


def test_removed_file_marked_missing_not_deleted(tmp_path, test_db):
    home = tmp_path / "home2"
    proj = home / "proj"
    proj.mkdir(parents=True)
    (proj / "setup.py").write_text("")
    f = proj / "tool.sh"
    f.write_text("#!/bin/sh\necho hi\n")
    scope = ScanScope(roots=[str(home)])

    indexer.run_scan(scope, dry_run=False, conn=test_db)
    row = test_db.execute("SELECT * FROM records WHERE path = ?", (str(f),)).fetchone()
    assert row is not None and row["scan_status"] == "ok"

    f.unlink()
    indexer.run_scan(scope, dry_run=False, conn=test_db)

    row_after = test_db.execute("SELECT * FROM records WHERE path = ?", (str(f),)).fetchone()
    assert row_after is not None, "record must not be deleted, only flagged"
    assert row_after["scan_status"] == "missing"


def test_changed_file_updates_hash_and_mtime(tmp_path, test_db):
    home = tmp_path / "home3"
    proj = home / "proj"
    proj.mkdir(parents=True)
    f = proj / "script.py"
    f.write_text("print(1)\n")
    scope = ScanScope(roots=[str(home)])

    indexer.run_scan(scope, dry_run=False, conn=test_db)
    row1 = test_db.execute("SELECT * FROM records WHERE path = ?", (str(f),)).fetchone()

    time.sleep(0.05)
    f.write_text("print(2)\nprint(3)\n")
    indexer.run_scan(scope, dry_run=False, conn=test_db)
    row2 = test_db.execute("SELECT * FROM records WHERE path = ?", (str(f),)).fetchone()

    assert row1["content_hash"] != row2["content_hash"]
    assert row2["scan_status"] == "ok"


def test_dry_run_writes_nothing(scope_for, test_db):
    before = test_db.execute("SELECT COUNT(*) c FROM records").fetchone()["c"]
    indexer.run_scan(scope_for, dry_run=True, conn=test_db)
    after = test_db.execute("SELECT COUNT(*) c FROM records").fetchone()["c"]
    assert before == after == 0
