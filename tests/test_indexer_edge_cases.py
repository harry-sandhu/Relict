from relictindex import db as db_mod, indexer, scanner
from relictindex.config import ScanScope


def test_run_scan_counts_stat_errors(monkeypatch, test_db, tmp_path):
    """A file entry whose path vanishes before inspection (os.lstat raising
    OSError) must be counted in summary.errors, not silently dropped."""
    scope = ScanScope(roots=[str(tmp_path)])

    def fake_walk(scope, roots=None, stats=None):
        yield scanner.FileEntry(path=str(tmp_path / "ghost_file_that_never_existed.py"), project_root=None)

    monkeypatch.setattr(scanner, "walk", fake_walk)
    summary = indexer.run_scan(scope, dry_run=False, conn=test_db)
    assert summary.errors == 1
    assert summary.by_status.get("error") == 1


def test_run_scan_skips_self_referential_dependency(test_db, tmp_path):
    """A project whose own package/module name matches one of its declared
    dependencies (e.g. a namesake path) must not get a depends_on edge
    pointing at itself."""
    proj_dir = tmp_path / "home" / "projects" / "selfdep"
    proj_dir.mkdir(parents=True)
    (proj_dir / "package.json").write_text(
        '{"name": "selfdep", "dependencies": {"selfdep": "^1.0.0"}}'
    )
    scope = ScanScope(roots=[str(tmp_path / "home")])
    indexer.run_scan(scope, dry_run=False, conn=test_db)

    proj = test_db.execute(
        "SELECT id FROM records WHERE record_type='project' AND path LIKE '%selfdep'"
    ).fetchone()
    assert proj is not None
    self_edges = test_db.execute(
        "SELECT * FROM relationships WHERE src_id=? AND dst_id=? AND rel_type='depends_on'",
        (proj["id"], proj["id"]),
    ).fetchall()
    assert self_edges == []
