import io
import json
import os
import sqlite3
import sys
import time

import pytest

import types

from relictindex import (
    cli, config, db as db_mod, deploys as deploys_mod, embeddings as embeddings_mod, indexer,
    watcher as watcher_mod,
)


def _capture(func, *args, **kwargs):
    buf = io.StringIO()
    old = sys.stdout
    sys.stdout = buf
    try:
        rc = func(*args, **kwargs)
    finally:
        sys.stdout = old
    return rc, buf.getvalue()


# ---- _human_size ----

@pytest.mark.parametrize("n,expected", [
    (None, "-"),
    (0, "0B"),
    (512, "512B"),
    (1024, "1.0KB"),
    (1536, "1.5KB"),
    (1024 * 1024, "1.0MB"),
    (1024 ** 3, "1.0GB"),
    (1024 ** 4, "1.0TB"),
    (1024 ** 5, f"{1024.0:.1f}TB"),
])
def test_human_size(n, expected):
    assert cli._human_size(n) == expected


# ---- cmd_scan ----

def test_cmd_scan_dry_run_reports_and_writes_nothing(scope_for, fake_home, monkeypatch, tmp_path):
    db_path = tmp_path / "scan_dry.db"
    monkeypatch.setattr(config, "load_scope", lambda: scope_for)
    args = cli.build_parser().parse_args(["scan", "--dry-run", "--root", str(fake_home)])
    rc, out = _capture(cli.cmd_scan, args)
    assert rc == 0
    assert "[DRY RUN]" in out
    assert "Dry run only" in out
    assert not db_path.exists()


def test_cmd_scan_real_run_writes_index(scope_for, fake_home, monkeypatch, tmp_path):
    # cmd_scan opens and later closes its own connection (run_scan's
    # own_conn path), so verify the on-disk result via a fresh connect
    # afterward rather than reusing the (now-closed) connection object.
    db_path = tmp_path / "scan_real.db"
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: real_connect(db_path))
    monkeypatch.setattr(config, "load_scope", lambda: scope_for)
    args = cli.build_parser().parse_args(["scan", "--root", str(fake_home), "--exclude", "assets"])
    rc, out = _capture(cli.cmd_scan, args)
    assert rc == 0
    assert "Files written:" in out
    assert "By record type:" in out
    verify_conn = real_connect(db_path)
    total = verify_conn.execute("SELECT COUNT(*) c FROM records").fetchone()["c"]
    verify_conn.close()
    assert total > 0


def test_cmd_scan_prints_sample_warnings(scope_for, fake_home, monkeypatch, tmp_path):
    db_path = tmp_path / "scan_warn.db"
    conn = db_mod.connect(db_path)
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: conn)
    monkeypatch.setattr(config, "load_scope", lambda: scope_for)
    args = cli.build_parser().parse_args(["scan", "--root", str(fake_home)])
    rc, out = _capture(cli.cmd_scan, args)
    assert rc == 0
    # The fixture tree includes a .env (sensitive) and media files, both of
    # which attach warnings, so the sample-warnings block should show up.
    assert "Sample warnings" in out


# ---- cmd_search ----

def test_cmd_search_no_matches(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    args = cli.build_parser().parse_args(["search", "nonexistent-capability-xyz"])
    rc, out = _capture(cli.cmd_search, args)
    assert rc == 0
    assert "No matches." in out


def test_cmd_search_prints_description_and_language(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    args = cli.build_parser().parse_args(["search", "denoiser"])
    rc, out = _capture(cli.cmd_search, args)
    assert rc == 0
    assert "path:" in out


def test_cmd_search_warns_about_name_variants_with_different_content(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    test_db.execute(
        "INSERT INTO records (id, path, record_type, name, description, content_hash, mtime, scan_status) "
        "VALUES ('r1', '/a/util.py', 'component', 'util.py', 'first copy', 'hash_a', 100.0, 'ok')"
    )
    test_db.execute(
        "INSERT INTO records (id, path, record_type, name, description, content_hash, mtime, scan_status) "
        "VALUES ('r2', '/b/util.py', 'component', 'util.py', 'second copy', 'hash_b', 200.0, 'ok')"
    )
    test_db.commit()
    db_mod.rebuild_fts(test_db)
    args = cli.build_parser().parse_args(["search", "util.py"])
    rc, out = _capture(cli.cmd_search, args)
    assert rc == 0
    assert "other file(s) named 'util.py' with DIFFERENT content" in out


def test_cmd_search_no_variant_warning_for_unique_names(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    args = cli.build_parser().parse_args(["search", "denoiser"])
    rc, out = _capture(cli.cmd_search, args)
    assert rc == 0
    assert "other file(s) named" not in out


def _install_fake_sentence_transformers(monkeypatch):
    class FakeSentenceTransformer:
        def __init__(self, model_name):
            pass

        def encode(self, text):
            return [float(len(text))]

    monkeypatch.setitem(sys.modules, "sentence_transformers",
                         types.SimpleNamespace(SentenceTransformer=FakeSentenceTransformer))


def test_cmd_search_semantic_without_embeddings_errors(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    args = cli.build_parser().parse_args(["search", "--semantic", "anything"])
    rc, out = _capture(cli.cmd_search, args)
    assert rc == 1


def test_cmd_search_semantic_errors_when_extra_not_installed(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    embeddings_mod._model = None
    # Seed one embedding row directly so count_embeddings() > 0 and the
    # "no embeddings yet" short-circuit doesn't fire before the real check.
    test_db.execute(
        "INSERT INTO records (id, path, record_type, name, scan_status) VALUES ('r1', '/x/r1', 'tool', 't', 'ok')"
    )
    db_mod.upsert_embedding(test_db, "r1", embeddings_mod.MODEL_NAME, [1.0])
    test_db.commit()
    args = cli.build_parser().parse_args(["search", "--semantic", "anything"])
    rc, out = _capture(cli.cmd_search, args)
    assert rc == 1


def test_cmd_search_semantic_no_matches_when_all_embedded_records_missing(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    _install_fake_sentence_transformers(monkeypatch)
    embeddings_mod._model = None
    test_db.execute(
        "INSERT INTO records (id, path, record_type, name, scan_status) VALUES ('r1', '/x/r1', 'tool', 't', 'ok')"
    )
    db_mod.upsert_embedding(test_db, "r1", embeddings_mod.MODEL_NAME, [1.0])
    test_db.execute("UPDATE records SET scan_status='missing' WHERE id='r1'")
    test_db.commit()
    args = cli.build_parser().parse_args(["search", "--semantic", "anything"])
    rc, out = _capture(cli.cmd_search, args)
    assert rc == 0
    assert "No matches." in out


def test_cmd_search_semantic_prints_ranked_matches(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    _install_fake_sentence_transformers(monkeypatch)
    embeddings_mod._model = None
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    embed_args = cli.build_parser().parse_args(["embed"])
    rc, _ = _capture(cli.cmd_embed, embed_args)
    assert rc == 0

    search_args = cli.build_parser().parse_args(["search", "--semantic", "denoiser"])
    rc, out = _capture(cli.cmd_search, search_args)
    assert rc == 0
    assert "score=" in out


# ---- cmd_embed ----

def test_cmd_embed_reports_summary(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    _install_fake_sentence_transformers(monkeypatch)
    embeddings_mod._model = None
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    args = cli.build_parser().parse_args(["embed"])
    rc, out = _capture(cli.cmd_embed, args)
    assert rc == 0
    assert "Embedded:" in out


def test_cmd_embed_errors_when_extra_not_installed(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    test_db.execute(
        "INSERT INTO records (id, path, record_type, name, scan_status) VALUES ('r1', '/x/r1', 'tool', 't', 'ok')"
    )
    test_db.commit()
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    embeddings_mod._model = None
    args = cli.build_parser().parse_args(["embed"])
    rc, out = _capture(cli.cmd_embed, args)
    assert rc == 1


def test_cmd_embed_force_flag_reembeds(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    _install_fake_sentence_transformers(monkeypatch)
    embeddings_mod._model = None
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    cli.cmd_embed(cli.build_parser().parse_args(["embed"]))
    rc, out = _capture(cli.cmd_embed, cli.build_parser().parse_args(["embed", "--force"]))
    assert rc == 0
    assert "Already current: 0" in out


# ---- cmd_watch ----
# The real watcher behavior (debounce, actual rescans, the self-feedback-
# loop regression) is covered end-to-end in tests/test_watcher.py; these
# only check the CLI wiring -- that cmd_watch passes the right arguments
# through and surfaces WatcherUnavailable correctly.

def test_cmd_watch_calls_start_watching_with_parsed_args(monkeypatch):
    calls = []
    monkeypatch.setattr(
        watcher_mod, "start_watching",
        lambda **kwargs: calls.append(kwargs),
    )
    args = cli.build_parser().parse_args(["watch", "--root", "/some/root", "--debounce", "5"])
    rc = cli.cmd_watch(args)
    assert rc == 0
    assert len(calls) == 1
    assert calls[0]["roots"] == ["/some/root"]
    assert calls[0]["debounce_seconds"] == 5.0


def test_cmd_watch_defaults_to_scope_roots(monkeypatch):
    calls = []
    monkeypatch.setattr(
        watcher_mod, "start_watching",
        lambda **kwargs: calls.append(kwargs),
    )
    monkeypatch.setattr(config, "load_scope", lambda: config.ScanScope(roots=["/scope/root"]))
    args = cli.build_parser().parse_args(["watch"])
    rc = cli.cmd_watch(args)
    assert rc == 0
    assert calls[0]["roots"] == ["/scope/root"]


def test_cmd_watch_errors_when_extra_not_installed(monkeypatch):
    def raise_unavailable(**kwargs):
        raise watcher_mod.WatcherUnavailable("Live watching needs the 'watch' extra, which isn't installed.")
    monkeypatch.setattr(watcher_mod, "start_watching", raise_unavailable)
    args = cli.build_parser().parse_args(["watch"])
    rc, out = _capture(cli.cmd_watch, args)
    assert rc == 1


# ---- cmd_show ----

def test_cmd_show_prints_relationships(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    proj = test_db.execute("SELECT id FROM records WHERE record_type='project' LIMIT 1").fetchone()
    args = cli.build_parser().parse_args(["show", proj["id"]])
    rc, out = _capture(cli.cmd_show, args)
    assert rc == 0
    assert "Relationships:" in out
    assert "Inspect the real source at:" in out


def test_cmd_show_by_path(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    row = test_db.execute("SELECT path FROM records LIMIT 1").fetchone()
    args = cli.build_parser().parse_args(["show", row["path"]])
    rc, out = _capture(cli.cmd_show, args)
    assert rc == 0
    assert row["path"] in out


# ---- cmd_status ----

def test_cmd_status_with_scan_data(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    args = cli.build_parser().parse_args(["status"])
    rc, out = _capture(cli.cmd_status, args)
    assert rc == 0
    assert "Last scan:" in out
    assert "Total records:" in out


# ---- cmd_verify ----

def test_cmd_verify_all_ok_on_fresh_scan(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    args = cli.build_parser().parse_args(["verify"])
    rc, out = _capture(cli.cmd_verify, args)
    assert rc == 0
    assert "Verified" in out
    assert "ok:" in out


def test_cmd_verify_detects_missing_and_changed_files(scope_for, fake_home, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)

    changed_path = str(fake_home / "projects" / "denoiser" / "denoise.py")
    os.utime(changed_path, None)
    with open(changed_path, "a") as f:
        f.write("\n# appended to change size and mtime\n")

    removed_path = fake_home / "projects" / "img-tool" / "cli.js"
    removed_path.unlink()

    args = cli.build_parser().parse_args(["verify"])
    rc, out = _capture(cli.cmd_verify, args)
    assert rc == 0
    assert "changed on disk:  1" in out or "CHANGED" in out
    assert "missing now:" in out
    assert "MISSING" in out


def test_cmd_verify_counts_already_flagged_missing(scope_for, fake_home, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    (fake_home / "projects" / "img-tool" / "cli.js").unlink()
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)  # second scan marks it missing

    args = cli.build_parser().parse_args(["verify"])
    rc, out = _capture(cli.cmd_verify, args)
    assert rc == 0
    assert "already flagged missing:" in out


# ---- cmd_deploys ----

def test_cmd_deploys_aborts_without_confirmation(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    args = cli.build_parser().parse_args(["deploys"])
    rc, out = _capture(cli.cmd_deploys, args)
    assert rc == 0
    assert "Aborted" in out


def test_cmd_deploys_eof_on_input_treated_as_no(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)

    def raise_eof(prompt=""):
        raise EOFError()
    monkeypatch.setattr("builtins.input", raise_eof)
    args = cli.build_parser().parse_args(["deploys"])
    rc, out = _capture(cli.cmd_deploys, args)
    assert rc == 0
    assert "Aborted" in out


def test_cmd_deploys_yes_flag_skips_prompt_and_stores_results(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)

    def fake_fetch_github(limit=200):
        return deploys_mod.DeploySummary("github", True, rows=[
            {"name": "relict", "url": "https://github.com/x/relict", "is_private": 1, "remote_updated_at": "t"},
        ])

    def fake_fetch_vercel(timeout=30):
        return deploys_mod.DeploySummary("vercel", False, reason="`vercel` CLI not found on PATH")

    monkeypatch.setattr(deploys_mod, "fetch_github", fake_fetch_github)
    monkeypatch.setattr(deploys_mod, "fetch_vercel", fake_fetch_vercel)

    args = cli.build_parser().parse_args(["deploys", "--yes"])
    rc, out = _capture(cli.cmd_deploys, args)
    assert rc == 1  # vercel skipped -> any_failed True
    assert "github" in out
    assert "found, 0 matched" in out or "matched to a locally-scanned project" in out
    stored = test_db.execute("SELECT * FROM deployments WHERE source='github'").fetchall()
    assert len(stored) == 1


def test_cmd_deploys_matches_to_local_project(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)

    def fake_fetch_github(limit=200):
        return deploys_mod.DeploySummary("github", True, rows=[
            {"name": "denoiser", "url": "https://github.com/x/denoiser", "is_private": 0, "remote_updated_at": "t"},
        ])

    def fake_fetch_vercel(timeout=30):
        return deploys_mod.DeploySummary("vercel", True, rows=[])

    monkeypatch.setattr(deploys_mod, "fetch_github", fake_fetch_github)
    monkeypatch.setattr(deploys_mod, "fetch_vercel", fake_fetch_vercel)

    args = cli.build_parser().parse_args(["deploys", "--yes", "--source", "github", "--source", "vercel"])
    rc, out = _capture(cli.cmd_deploys, args)
    assert rc == 0
    assert "1 matched" in out


def test_cmd_deploys_single_source_only(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    called = {"github": False, "vercel": False}

    def fake_fetch_github(limit=200):
        called["github"] = True
        return deploys_mod.DeploySummary("github", True, rows=[])

    def fake_fetch_vercel(timeout=30):
        called["vercel"] = True
        return deploys_mod.DeploySummary("vercel", True, rows=[])

    monkeypatch.setattr(deploys_mod, "fetch_github", fake_fetch_github)
    monkeypatch.setattr(deploys_mod, "fetch_vercel", fake_fetch_vercel)

    args = cli.build_parser().parse_args(["deploys", "--yes", "--source", "github"])
    rc, _ = _capture(cli.cmd_deploys, args)
    assert rc == 0
    assert called["github"] is True
    assert called["vercel"] is False


def test_cmd_deploys_confirmed_with_y(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    monkeypatch.setattr("builtins.input", lambda prompt="": "y")
    monkeypatch.setattr(deploys_mod, "fetch_github", lambda limit=200: deploys_mod.DeploySummary("github", True, rows=[]))
    monkeypatch.setattr(deploys_mod, "fetch_vercel", lambda timeout=30: deploys_mod.DeploySummary("vercel", True, rows=[]))
    args = cli.build_parser().parse_args(["deploys"])
    rc, out = _capture(cli.cmd_deploys, args)
    assert rc == 0
    assert "Proceed?" not in out  # the prompt text itself goes to input(), not print()


# ---- cmd_map ----

def test_cmd_map_fails_when_dashboard_not_built(test_db, monkeypatch, tmp_path):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    monkeypatch.setattr(cli, "DASHBOARD_DIST", tmp_path / "no-dist-here")
    args = cli.build_parser().parse_args(["map"])
    rc, out = _capture(cli.cmd_map, args)
    assert rc == 1


def test_cmd_map_export_only(scope_for, test_db, monkeypatch, tmp_path):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("ok")
    monkeypatch.setattr(cli, "DASHBOARD_DIST", dist)
    monkeypatch.setattr(cli, "DASHBOARD_DATA", dist / "data.json")
    args = cli.build_parser().parse_args(["map", "--export-only"])
    rc, out = _capture(cli.cmd_map, args)
    assert rc == 0
    assert "Exported" in out
    assert (dist / "data.json").exists()


def test_cmd_map_serves_when_not_export_only(scope_for, test_db, monkeypatch, tmp_path):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("ok")
    monkeypatch.setattr(cli, "DASHBOARD_DIST", dist)
    monkeypatch.setattr(cli, "DASHBOARD_DATA", dist / "data.json")

    served = {}
    monkeypatch.setattr(cli, "serve_dashboard", lambda dist_dir, port, open_browser: served.update(
        dist_dir=dist_dir, port=port, open_browser=open_browser
    ))
    args = cli.build_parser().parse_args(["map", "--port", "9999", "--no-browser"])
    rc, out = _capture(cli.cmd_map, args)
    assert rc == 0
    assert served["port"] == 9999
    assert served["open_browser"] is False


# ---- cmd_doctor ----

def test_cmd_doctor_all_ok(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "version_info", (3, 12, 0, "final", 0))
    import platform as platform_mod
    monkeypatch.setattr(platform_mod, "system", lambda: "Linux")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    db_path = tmp_path / "data" / "relict.db"
    monkeypatch.setattr(config, "DB_PATH", db_path)
    real_connect = db_mod.connect
    conn = real_connect(db_path)
    conn.execute(
        "INSERT INTO records (id, path, record_type) VALUES ('x', '/x', 'project')"
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: real_connect(db_path))
    import shutil as shutil_module
    monkeypatch.setattr(shutil_module, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(cli, "DASHBOARD_DIST", tmp_path / "dist")
    (tmp_path / "dist").mkdir()
    (tmp_path / "dist" / "index.html").write_text("ok")

    args = cli.build_parser().parse_args(["doctor"])
    rc, out = _capture(cli.cmd_doctor, args)
    assert rc == 0
    assert "Everything looks ready." in out


def test_cmd_doctor_fails_on_old_python(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "MIN_PYTHON", (99, 0))
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "data" / "relict.db")
    args = cli.build_parser().parse_args(["doctor"])
    rc, out = _capture(cli.cmd_doctor, args)
    assert rc == 1
    assert "FAIL" in out
    assert "One or more checks failed" in out


def test_cmd_doctor_warns_on_windows(monkeypatch, tmp_path):
    import platform as platform_mod
    monkeypatch.setattr(platform_mod, "system", lambda: "Windows")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "data" / "relict.db")
    args = cli.build_parser().parse_args(["doctor"])
    rc, out = _capture(cli.cmd_doctor, args)
    assert rc == 0
    assert "WARN" in out
    assert "Windows runs but has not been tested" in out
    assert "Ready, with warnings above" in out


def test_cmd_doctor_warns_on_unknown_platform(monkeypatch, tmp_path):
    import platform as platform_mod
    monkeypatch.setattr(platform_mod, "system", lambda: "FreeBSD")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "data" / "relict.db")
    args = cli.build_parser().parse_args(["doctor"])
    rc, out = _capture(cli.cmd_doctor, args)
    assert rc == 0
    assert "FreeBSD is untested" in out


def test_cmd_doctor_data_dir_not_writable(monkeypatch, tmp_path):
    bad_dir = tmp_path / "readonly"
    bad_dir.mkdir()

    class FailingPath:
        def __init__(self, real):
            self._real = real

        def mkdir(self, *a, **kw):
            raise OSError("permission denied")

    monkeypatch.setattr(config, "DATA_DIR", FailingPath(bad_dir))
    monkeypatch.setattr(config, "DB_PATH", bad_dir / "relict.db")
    args = cli.build_parser().parse_args(["doctor"])
    rc, out = _capture(cli.cmd_doctor, args)
    assert rc == 1
    assert "cannot write to" in out


def test_cmd_doctor_empty_index_warns(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    db_path = tmp_path / "data" / "relict.db"
    monkeypatch.setattr(config, "DB_PATH", db_path)
    db_mod.connect(db_path).close()  # creates schema, zero records

    args = cli.build_parser().parse_args(["doctor"])
    rc, out = _capture(cli.cmd_doctor, args)
    assert rc == 0
    assert "exists but is empty" in out


def test_cmd_doctor_corrupted_index_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    (tmp_path / "data").mkdir()
    db_path = tmp_path / "data" / "relict.db"
    db_path.write_bytes(b"not a real sqlite file, just garbage bytes")
    monkeypatch.setattr(config, "DB_PATH", db_path)

    args = cli.build_parser().parse_args(["doctor"])
    rc, out = _capture(cli.cmd_doctor, args)
    assert rc == 1
    assert "could not be read" in out


def test_cmd_doctor_no_index_yet_warns(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "data" / "nonexistent.db")
    args = cli.build_parser().parse_args(["doctor"])
    rc, out = _capture(cli.cmd_doctor, args)
    assert rc == 0
    assert "no database yet" in out


def test_cmd_doctor_no_node_npm_warns(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "data" / "relict.db")
    import shutil as shutil_mod
    monkeypatch.setattr(shutil_mod, "which", lambda name: None)
    args = cli.build_parser().parse_args(["doctor"])
    rc, out = _capture(cli.cmd_doctor, args)
    assert rc == 0
    assert "not found on PATH" in out


def test_cmd_doctor_dashboard_not_built_warns(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "data" / "relict.db")
    monkeypatch.setattr(cli, "DASHBOARD_DIST", tmp_path / "dist-does-not-exist")
    monkeypatch.setattr(cli, "DASHBOARD_SRC", tmp_path / "dashboard-src")
    args = cli.build_parser().parse_args(["doctor"])
    rc, out = _capture(cli.cmd_doctor, args)
    assert rc == 0
    assert "not built -- run:" in out


# ---- main / build_parser ----

def test_main_dispatches_to_status(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    rc, out = _capture(cli.main, ["status"])
    assert rc == 0
    assert "Total records:" in out


def test_build_parser_requires_a_subcommand():
    parser = cli.build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args([])
