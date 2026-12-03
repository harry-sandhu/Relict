import io
import sys

from relictindex import cli, db as db_mod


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
