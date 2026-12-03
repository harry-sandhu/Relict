import io
import sys

from relictindex import cli, db as db_mod


def _insert_basic_record(conn, record_id):
    conn.execute(
        "INSERT INTO records (id, path, record_type, name, scan_status) VALUES (?, ?, 'tool', 'thing', 'ok')",
        (record_id, f"/x/{record_id}"),
    )
    conn.commit()


def test_search_falls_back_to_like_on_fts_syntax_error(test_db):
    test_db.execute(
        "INSERT INTO records (id, path, record_type, name, description, scan_status) "
        "VALUES ('r1', '/x/odd-name.py', 'tool', 'odd-name', 'has an odd name', 'ok')"
    )
    test_db.commit()
    db_mod.rebuild_fts(test_db)
    # An unterminated quote is invalid FTS5 MATCH syntax -- triggers the
    # sqlite3.OperationalError branch, which must fall back to LIKE instead
    # of propagating the error.
    rows = db_mod.search(test_db, '"unterminated', limit=10)
    assert isinstance(rows, list)


def _insert_named(conn, record_id, path, name, content_hash, mtime):
    conn.execute(
        "INSERT INTO records (id, path, record_type, name, content_hash, mtime, scan_status) "
        "VALUES (?, ?, 'component', ?, ?, ?, 'ok')",
        (record_id, path, name, content_hash, mtime),
    )
    conn.commit()


def test_find_name_variants_flags_same_name_different_content(test_db):
    _insert_named(test_db, "r1", "/a/util.py", "util.py", "hash_old", 100.0)
    _insert_named(test_db, "r2", "/b/util.py", "util.py", "hash_new", 200.0)
    variants = db_mod.find_name_variants(test_db, "util.py", exclude_id="r2")
    assert [v["id"] for v in variants] == ["r1"]


def test_find_name_variants_newest_first(test_db):
    _insert_named(test_db, "r1", "/a/x.py", "x.py", "h1", 100.0)
    _insert_named(test_db, "r2", "/b/x.py", "x.py", "h2", 300.0)
    _insert_named(test_db, "r3", "/c/x.py", "x.py", "h3", 200.0)
    variants = db_mod.find_name_variants(test_db, "x.py")
    assert [v["mtime"] for v in variants] == [300.0, 200.0, 100.0]


def test_find_name_variants_ignores_identical_content(test_db):
    # Same name, same hash everywhere -- this is indexer.py's exact-duplicate
    # case, already surfaced via shares_component_with; not this function's job.
    _insert_named(test_db, "r1", "/a/x.py", "x.py", "same_hash", 100.0)
    _insert_named(test_db, "r2", "/b/x.py", "x.py", "same_hash", 200.0)
    assert db_mod.find_name_variants(test_db, "x.py") == []


def test_find_name_variants_ignores_generic_names_with_too_many_matches(test_db):
    # A name shared by many unrelated projects (__init__.py-style boilerplate)
    # isn't "the same script, drifted" -- it's just a common filename.
    for i in range(10):
        _insert_named(test_db, f"r{i}", f"/p{i}/__init__.py", "__init__.py", f"hash{i}", float(i))
    assert db_mod.find_name_variants(test_db, "__init__.py") == []


def test_find_name_variants_empty_name_returns_empty(test_db):
    assert db_mod.find_name_variants(test_db, "") == []
    assert db_mod.find_name_variants(test_db, None) == []


def test_search_orders_by_mtime_as_tiebreak(test_db):
    # LIKE fallback path has no rank at all -- mtime DESC is the only ordering.
    _insert_named(test_db, "r1", "/a/thing.py", "thing", "h1", 100.0)
    _insert_named(test_db, "r2", "/b/thing.py", "thing", "h2", 300.0)
    rows = db_mod.search(test_db, "thing", limit=10)
    assert [r["id"] for r in rows] == ["r2", "r1"]


def test_list_deployments_orders_by_source_then_name(test_db):
    db_mod.replace_deployments(test_db, "github", [
        {"name": "zeta", "url": None, "is_private": 0, "remote_updated_at": None, "matched_record_path": None},
        {"name": "alpha", "url": None, "is_private": 0, "remote_updated_at": None, "matched_record_path": None},
    ])
    db_mod.replace_deployments(test_db, "vercel", [
        {"name": "beta", "url": None, "is_private": 0, "remote_updated_at": None, "matched_record_path": None},
    ])
    rows = db_mod.list_deployments(test_db)
    assert [(r["source"], r["name"]) for r in rows] == [
        ("github", "alpha"), ("github", "zeta"), ("vercel", "beta"),
    ]


def test_cmd_show_handles_malformed_json_field_gracefully(test_db, monkeypatch):
    # capabilities holds a value that isn't valid JSON -- cmd_show must catch
    # the decode error and leave the raw (non-JSON) string in place rather
    # than crashing the whole command.
    test_db.execute(
        "INSERT INTO records (id, path, record_type, name, capabilities, scan_status) "
        "VALUES ('r2', '/x/thing.py', 'tool', 'thing', 'not-valid-json[[[', 'ok')"
    )
    test_db.commit()
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    args = cli.build_parser().parse_args(["show", "r2"])

    buf = io.StringIO()
    old = sys.stdout
    sys.stdout = buf
    try:
        rc = cli.cmd_show(args)
    finally:
        sys.stdout = old
    assert rc == 0
    assert "not-valid-json[[[" in buf.getvalue()


def test_upsert_embedding_round_trips_via_has_and_iter(test_db):
    _insert_basic_record(test_db, "r1")
    db_mod.upsert_embedding(test_db, "r1", "model-a", [0.5, -1.0, 2.0])
    assert db_mod.has_embedding(test_db, "r1", "model-a") is True
    assert db_mod.has_embedding(test_db, "r1", "model-b") is False
    assert db_mod.count_embeddings(test_db) == 1
    assert db_mod.count_embeddings(test_db, "model-a") == 1
    assert db_mod.count_embeddings(test_db, "model-b") == 0

    pairs = list(db_mod.iter_embeddings(test_db, "model-a"))
    assert len(pairs) == 1
    record_id, vector = pairs[0]
    assert record_id == "r1"
    assert vector == [0.5, -1.0, 2.0]


def test_upsert_embedding_overwrites_on_conflict(test_db):
    _insert_basic_record(test_db, "r1")
    db_mod.upsert_embedding(test_db, "r1", "model-a", [1.0])
    db_mod.upsert_embedding(test_db, "r1", "model-b", [2.0, 3.0])
    assert db_mod.has_embedding(test_db, "r1", "model-a") is False
    assert db_mod.has_embedding(test_db, "r1", "model-b") is True
    assert db_mod.count_embeddings(test_db) == 1


def test_iter_embeddings_excludes_missing_records(test_db):
    _insert_basic_record(test_db, "r1")
    db_mod.upsert_embedding(test_db, "r1", "model-a", [1.0])
    test_db.execute("UPDATE records SET scan_status='missing' WHERE id='r1'")
    test_db.commit()
    assert list(db_mod.iter_embeddings(test_db, "model-a")) == []
