import json

from relictindex import classify, db as db_mod, indexer


def test_typescript_extension_not_misclassified_as_video():
    """.ts collides with MPEG transport-stream video; TypeScript must win
    on a developer machine (regression for a real misclassification bug)."""
    rt = classify.classify_file(
        name="index.ts", ext=".ts", parent_dirname="src", is_executable=False,
        has_shebang=False, is_manifest=False, is_skill_md=False, is_agent_md=False,
    )
    assert rt == "component"
    assert classify.detect_language(".ts") == "TypeScript"


def test_python_project_classified_and_described(scope_for, test_db):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    proj = test_db.execute(
        "SELECT * FROM records WHERE record_type='project' AND path LIKE '%denoiser'"
    ).fetchone()
    assert proj is not None
    assert "noise" in (proj["description"] or "").lower()


def test_node_manifest_parsed(scope_for, test_db):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    pkg = test_db.execute("SELECT * FROM records WHERE path LIKE '%package.json'").fetchone()
    assert pkg is not None
    assert pkg["name"] == "img-tool"
    deps = json.loads(pkg["dependencies"])
    assert "sharp" in deps
    entries = json.loads(pkg["entry_points"])
    assert any("cli.js" in e for e in entries)


def test_executable_script_classified_as_tool(scope_for, test_db):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    row = test_db.execute("SELECT * FROM records WHERE path LIKE '%denoise.py'").fetchone()
    assert row is not None
    assert row["record_type"] == "tool"
    assert row["invocation"]


def test_skill_md_parsed(scope_for, test_db):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    row = test_db.execute("SELECT * FROM records WHERE path LIKE '%SKILL.md'").fetchone()
    assert row is not None
    assert row["record_type"] == "skill"
    assert row["name"] == "audio-denoising"
    assert "noise" in (row["description"] or "").lower()


def test_search_finds_skill_by_capability(scope_for, test_db):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    rows = db_mod.search(test_db, "audio denoising", limit=10)
    assert any(r["record_type"] == "skill" for r in rows)


def test_search_finds_project_by_capability_not_exact_name(scope_for, test_db):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    rows = db_mod.search(test_db, "background noise", limit=10)
    assert len(rows) >= 1


def test_project_contains_relationships_recorded(scope_for, test_db):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    proj = test_db.execute(
        "SELECT * FROM records WHERE record_type='project' AND path LIKE '%img-tool'"
    ).fetchone()
    rels = db_mod.get_relationships(test_db, proj["id"])
    contains = [r for r in rels if r["rel_type"] == "contains"]
    assert len(contains) >= 1
