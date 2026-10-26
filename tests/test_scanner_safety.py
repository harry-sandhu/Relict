import builtins
import hashlib
import os
from pathlib import Path

from globalindex import indexer, scanner


def test_media_files_are_never_opened(scope_for, fake_home, monkeypatch):
    """Proves the scanner never calls open() on image/video files, and never
    modifies their bytes or mtimes."""
    media_dir = fake_home / "projects" / "denoiser" / "assets"
    png = media_dir / "waveform.png"
    mp4 = media_dir / "demo.mp4"

    before_png = png.read_bytes()
    before_mp4 = mp4.read_bytes()
    mtime_png_before = png.stat().st_mtime
    mtime_mp4_before = mp4.stat().st_mtime

    real_open = builtins.open

    def guarded_open(path, *a, **kw):
        p = str(path)
        if p.endswith((".png", ".mp4")):
            raise AssertionError(f"scanner must never open media file: {p}")
        return real_open(path, *a, **kw)

    monkeypatch.setattr(builtins, "open", guarded_open)

    summary = indexer.run_scan(scope_for, dry_run=True)

    assert png.read_bytes() == before_png
    assert mp4.read_bytes() == before_mp4
    assert png.stat().st_mtime == mtime_png_before
    assert mp4.stat().st_mtime == mtime_mp4_before
    assert summary.by_type.get("multimedia", 0) >= 2


def test_media_record_has_no_content_fields(scope_for, test_db):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    row = test_db.execute(
        "SELECT * FROM records WHERE extension = '.png'"
    ).fetchone()
    assert row is not None
    assert row["record_type"] == "multimedia"
    assert row["description"] is None
    assert row["content_hash"] is None


def test_sensitive_env_file_content_never_read(scope_for, test_db, fake_home):
    secret_value = "sk-super-secret-value-123"
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)

    row = test_db.execute("SELECT * FROM records WHERE path LIKE '%.env'").fetchone()
    assert row is not None
    assert row["scan_status"] == "skipped_sensitive"
    assert row["description"] is None or secret_value not in row["description"]

    all_text = " ".join(str(dict(r)) for r in test_db.execute("SELECT * FROM records").fetchall())
    assert secret_value not in all_text
    assert "hunter2" not in all_text


def test_symlinks_are_not_followed_outside_root(scope_for, fake_home, tmp_path):
    summary = indexer.run_scan(scope_for, dry_run=True)
    # the escaped file must never have been visited
    assert "do_not_index" not in " ".join(summary.sample_warnings)
    outside = tmp_path / "outside_secret" / "do_not_index.txt"
    assert outside.exists()  # untouched, just confirming test setup


def test_node_modules_excluded(scope_for, fake_home):
    summary = indexer.run_scan(scope_for, dry_run=True)
    assert summary.dirs_excluded >= 1


def test_no_source_files_modified_by_scan(scope_for, fake_home, test_db):
    hashes_before = {}
    for p in fake_home.rglob("*"):
        if p.is_file() and not p.is_symlink():
            try:
                hashes_before[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
            except OSError:
                pass

    indexer.run_scan(scope_for, dry_run=False, conn=test_db)

    for p, h in hashes_before.items():
        assert hashlib.sha256(Path(p).read_bytes()).hexdigest() == h, f"{p} was modified by scan"


def test_scan_never_executes_discovered_scripts(scope_for, fake_home, monkeypatch):
    import subprocess
    def boom(*a, **kw):
        raise AssertionError("scanner must never execute discovered files")
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(os, "system", boom)
    indexer.run_scan(scope_for, dry_run=True)
