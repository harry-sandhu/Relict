import asyncio
import os
import sys

import pytest

from relictindex import cli, config, db as db_mod, embeddings as embeddings_mod, indexer, mcp_server


# ---- search_impl ----

def test_search_impl_no_matches(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    result = mcp_server.search_impl("nonexistent-capability-xyz")
    assert result == {"results": []}


def test_search_impl_returns_matches(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    result = mcp_server.search_impl("denoiser")
    assert len(result["results"]) > 0
    assert "path" in result["results"][0]
    # capabilities/dependencies/etc. are decoded to real lists, not JSON strings
    assert isinstance(result["results"][0]["dependencies"], list)


def test_search_impl_semantic_without_embeddings_errors(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    result = mcp_server.search_impl("anything", semantic=True)
    assert result["results"] == []
    assert "error" in result


def test_record_to_dict_tolerates_malformed_json_field(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    test_db.execute(
        "INSERT INTO records (id, path, record_type, name, scan_status, dependencies) "
        "VALUES ('r1', '/x/r1', 'tool', 't', 'ok', 'not-valid-json{')"
    )
    test_db.commit()
    result = mcp_server.show_impl("r1")
    # Left as the raw (invalid) string rather than crashing the whole call.
    assert result["dependencies"] == "not-valid-json{"


def _install_fake_sentence_transformers(monkeypatch):
    import types

    class FakeSentenceTransformer:
        def __init__(self, model_name):
            pass

        def encode(self, text):
            return [float(len(text))]

    monkeypatch.setitem(sys.modules, "sentence_transformers",
                         types.SimpleNamespace(SentenceTransformer=FakeSentenceTransformer))


def test_search_impl_semantic_returns_ranked_matches(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    _install_fake_sentence_transformers(monkeypatch)
    embeddings_mod._model = None
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    embeddings_mod.generate_for_index(test_db)
    result = mcp_server.search_impl("denoiser", semantic=True)
    assert "error" not in result
    assert len(result["results"]) > 0
    assert "score" in result["results"][0]


def test_search_impl_semantic_errors_when_extra_not_installed(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    embeddings_mod._model = None
    test_db.execute(
        "INSERT INTO records (id, path, record_type, name, scan_status) VALUES ('r1', '/x/r1', 'tool', 't', 'ok')"
    )
    db_mod.upsert_embedding(test_db, "r1", embeddings_mod.MODEL_NAME, [1.0])
    test_db.commit()
    result = mcp_server.search_impl("anything", semantic=True)
    assert "error" in result
    assert result["results"] == []


# ---- show_impl ----

def test_show_impl_not_found(test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    result = mcp_server.show_impl("does-not-exist")
    assert "error" in result


def test_show_impl_found_with_relationships(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    row = test_db.execute("SELECT id FROM records WHERE record_type='project' LIMIT 1").fetchone()
    result = mcp_server.show_impl(row["id"])
    assert result["id"] == row["id"]
    assert "relationships" in result
    assert isinstance(result["relationships"], list)


# ---- status_impl ----

def test_status_impl_returns_stats(scope_for, test_db, monkeypatch):
    monkeypatch.setattr(db_mod, "connect", lambda *a, **kw: test_db)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    result = mcp_server.status_impl()
    assert result["total_records"] > 0
    assert "by_type" in result


# ---- read-only guarantee: row counts and db file mtime unchanged ----

def test_tools_never_write_to_the_database(scope_for, tmp_path, monkeypatch):
    db_path = tmp_path / "data" / "relict.db"
    monkeypatch.setattr(config, "DB_PATH", db_path)
    conn = db_mod.connect(db_path)
    indexer.run_scan(scope_for, dry_run=False, conn=conn)
    conn.close()

    before_count = db_mod.connect(db_path).execute("SELECT COUNT(*) c FROM records").fetchone()["c"]
    before_mtime = os.stat(db_path).st_mtime_ns

    mcp_server.search_impl("denoiser")
    mcp_server.status_impl()
    row = db_mod.connect(db_path).execute("SELECT id FROM records LIMIT 1").fetchone()
    mcp_server.show_impl(row["id"])

    after_count = db_mod.connect(db_path).execute("SELECT COUNT(*) c FROM records").fetchone()["c"]
    after_mtime = os.stat(db_path).st_mtime_ns
    assert after_count == before_count
    assert after_mtime == before_mtime


# ---- availability / build_server ----

def test_mcp_unavailable_when_not_installed(monkeypatch):
    monkeypatch.setitem(sys.modules, "mcp.server.mcpserver", None)
    monkeypatch.setitem(sys.modules, "mcp", None)
    with pytest.raises(mcp_server.MCPUnavailable):
        mcp_server.build_server()


def test_build_server_registers_three_tools():
    pytest.importorskip("mcp")
    server = mcp_server.build_server()
    tools = asyncio.run(server.list_tools())
    names = {t.name for t in tools}
    assert {"search", "show", "status"} <= names


def test_call_tool_end_to_end_real_mcp_roundtrip(scope_for, tmp_path, monkeypatch):
    # The MCP server runs tool functions in a worker thread (anyio.to_thread),
    # and sqlite3 connections are thread-bound -- so this points db_mod.connect
    # at a real file instead of sharing one connection object across threads,
    # letting status_impl's own connect() call create its own in whichever
    # thread actually runs it, same as production.
    pytest.importorskip("mcp")
    db_path = tmp_path / "data" / "relict.db"
    monkeypatch.setattr(config, "DB_PATH", db_path)
    conn = db_mod.connect(db_path)
    indexer.run_scan(scope_for, dry_run=False, conn=conn)
    conn.close()
    server = mcp_server.build_server()

    async def run():
        result = await server.call_tool("status", {})
        return result

    result = asyncio.run(run())
    assert result.is_error is False
    text = result.content[0].text
    assert "total_records" in text


def test_call_tool_search_and_show_end_to_end(scope_for, tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    db_path = tmp_path / "data" / "relict.db"
    monkeypatch.setattr(config, "DB_PATH", db_path)
    conn = db_mod.connect(db_path)
    indexer.run_scan(scope_for, dry_run=False, conn=conn)
    row = conn.execute("SELECT id FROM records WHERE record_type='project' LIMIT 1").fetchone()
    record_id = row["id"]
    conn.close()
    server = mcp_server.build_server()

    async def run():
        search_result = await server.call_tool("search", {"query": "denoiser"})
        show_result = await server.call_tool("show", {"id_or_path": record_id})
        return search_result, show_result

    search_result, show_result = asyncio.run(run())
    assert search_result.is_error is False
    assert show_result.is_error is False
    assert record_id in show_result.content[0].text


# ---- CLI wiring ----

def test_cmd_mcp_server_errors_when_extra_not_installed(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "mcp.server.mcpserver", None)
    monkeypatch.setitem(sys.modules, "mcp", None)
    args = cli.build_parser().parse_args(["mcp-server"])
    rc = cli.cmd_mcp_server(args)
    assert rc == 1
    err = capsys.readouterr().err
    assert "mcp" in err.lower()


def test_cli_parses_mcp_server_command():
    args = cli.build_parser().parse_args(["mcp-server"])
    assert args.func is cli.cmd_mcp_server


def test_main_runs_server_on_stdio_when_available(monkeypatch):
    calls = []

    class FakeServer:
        def run(self, transport="stdio"):
            calls.append(transport)

    monkeypatch.setattr(mcp_server, "build_server", lambda: FakeServer())
    rc = mcp_server.main()
    assert rc == 0
    assert calls == ["stdio"]
