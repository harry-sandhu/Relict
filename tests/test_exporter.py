import json

from relictindex import db as db_mod, indexer
from relictindex.exporter import export_graph


def test_export_graph_basic_structure(scope_for, test_db, tmp_path):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    out_path = tmp_path / "data.json"
    graph = export_graph(test_db, out_path)

    assert out_path.exists()
    on_disk = json.loads(out_path.read_text())
    assert on_disk["nodes"] == graph["nodes"]

    node_types = {n["type"] for n in graph["nodes"]}
    # Only architectural-layer types (+ readmes as documentation, + external deps) are drawn.
    assert node_types <= {"project", "tool", "component", "skill", "agent", "documentation", "external_dependency"}
    assert any(n["type"] == "project" for n in graph["nodes"])
    assert any(n["type"] == "skill" for n in graph["nodes"])

    assert "stats" in graph
    assert graph["stats"]["total_records"] > 0
    assert "top_languages" in graph["stats"]
    assert "relationship_types" in graph["stats"]
    assert "top_projects_by_files" in graph["stats"]


def test_export_graph_contains_edges_and_external_dependency(scope_for, test_db, tmp_path):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    graph = export_graph(test_db, tmp_path / "data.json")

    contains_edges = [e for e in graph["edges"] if e["type"] == "contains"]
    assert contains_edges, "expected at least one project->member contains edge"

    # numpy/scipy/sharp are not themselves locally-scanned projects, so they
    # should show up as external_dependency nodes with a depends_on edge.
    ext_nodes = {n["id"]: n for n in graph["nodes"] if n["type"] == "external_dependency"}
    assert ext_nodes, "expected at least one external dependency node"
    for node in ext_nodes.values():
        assert node["path"] is None
        assert node["scanStatus"] == "external"

    depends_on_edges = [e for e in graph["edges"] if e["type"] == "depends_on"]
    assert any(e["target"] in ext_nodes for e in depends_on_edges)


def test_export_graph_excludes_missing_records(scope_for, test_db, tmp_path):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    # Mark every record missing directly, then confirm the export drops them all.
    test_db.execute("UPDATE records SET scan_status = 'missing'")
    test_db.commit()
    graph = export_graph(test_db, tmp_path / "data.json")
    assert graph["nodes"] == []
    assert graph["edges"] == []


def test_export_graph_readme_included_as_documentation_node(scope_for, test_db, tmp_path):
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    graph = export_graph(test_db, tmp_path / "data.json")
    readme_nodes = [n for n in graph["nodes"] if n["type"] == "documentation"]
    assert any(n["label"].lower() == "readme.md" for n in readme_nodes)


def test_export_graph_contains_cap_per_project(scope_for, test_db, tmp_path, fake_home):
    # Add enough direct children to a project to exceed MAX_CONTAINS_PER_PROJECT (80).
    proj = fake_home / "projects" / "denoiser"
    for i in range(90):
        (proj / f"extra_{i}.py").write_text(f"# file {i}\n")
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    graph = export_graph(test_db, tmp_path / "data.json")

    proj_row = test_db.execute(
        "SELECT id FROM records WHERE record_type='project' AND path LIKE '%denoiser'"
    ).fetchone()
    assert proj_row is not None
    contains_from_proj = [e for e in graph["edges"] if e["type"] == "contains" and e["source"] == proj_row["id"]]
    from relictindex.exporter import MAX_CONTAINS_PER_PROJECT
    assert len(contains_from_proj) <= MAX_CONTAINS_PER_PROJECT


def test_export_graph_shares_component_with_rolled_up_to_project_level(scope_for, test_db, tmp_path, fake_home):
    # Create a duplicate file (same content) in a second project so a
    # shares_component_with relationship gets created at the file level,
    # then rolled up to project level by the exporter.
    proj_b = fake_home / "projects" / "img-tool"
    original = (fake_home / "projects" / "denoiser" / "denoise.py").read_text()
    (proj_b / "denoise_copy.py").write_text(original)

    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    graph = export_graph(test_db, tmp_path / "data.json")

    share_edges = [e for e in graph["edges"] if e["type"] == "shares_component_with"]
    assert share_edges, "expected a project-level shares_component_with edge"
    for e in share_edges:
        assert e["source"] != e["target"]


def test_export_graph_skips_contains_edge_whose_target_is_not_a_graph_type(scope_for, test_db, tmp_path):
    # README.md / denoise.py / cli.js are drawn (documentation/tool), but a
    # project also contains plain "configuration"/"component" files that
    # never become their own node -- their `contains` edge must be dropped
    # (exporter.py: "or dst not in by_id").
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    proj = test_db.execute(
        "SELECT id FROM records WHERE record_type='project' AND path LIKE '%denoiser'"
    ).fetchone()
    non_graph_member = test_db.execute(
        "SELECT id FROM records WHERE record_type NOT IN ('project','tool','component','skill','agent') "
        "AND path LIKE '%denoiser%' AND record_type != 'documentation'"
    ).fetchone()
    assert non_graph_member is not None
    graph = export_graph(test_db, tmp_path / "data.json")
    edge_targets = {e["target"] for e in graph["edges"] if e["type"] == "contains" and e["source"] == proj["id"]}
    assert non_graph_member["id"] not in edge_targets


def test_export_graph_skips_relationship_whose_source_is_not_a_graph_type(scope_for, test_db, fake_home, tmp_path):
    # A dependency declared by a manifest file that sits outside any
    # scanned project root, but whose dependency name happens to match a
    # real local project, has no project of its own to roll the edge up
    # to -- the SQL join still pulls the relationship in (its dst_id IS a
    # graph node), but the source (the loose file itself, a non-graph
    # "configuration" record) must still be dropped in Python
    # (exporter.py: "if src not in by_id: continue").
    loose_dir = fake_home.parent / "loose"
    loose_dir.mkdir()
    (loose_dir / "requirements.txt").write_text("img-tool==1.0\n")
    import relictindex.config as config_mod
    scope = config_mod.ScanScope(roots=[str(fake_home), str(loose_dir)])
    indexer.run_scan(scope, dry_run=False, conn=test_db)

    graph = export_graph(test_db, tmp_path / "data.json")
    loose_rec = test_db.execute("SELECT id FROM records WHERE path LIKE '%requirements.txt'").fetchone()
    assert loose_rec is not None
    endpoints = {e["source"] for e in graph["edges"]} | {e["target"] for e in graph["edges"]}
    assert loose_rec["id"] not in endpoints


def test_export_graph_caps_external_dependency_nodes(scope_for, test_db, tmp_path, fake_home):
    # Push well past MAX_EXTERNAL_DEP_NODES distinct dependency names so the
    # cap-enforcement branch (len(external_nodes) >= MAX_EXTERNAL_DEP_NODES)
    # actually triggers.
    from relictindex.exporter import MAX_EXTERNAL_DEP_NODES
    proj = fake_home / "projects" / "denoiser"
    deps = ", ".join(f'"dep-{i}"' for i in range(MAX_EXTERNAL_DEP_NODES + 20))
    (proj / "requirements.txt").write_text(
        "\n".join(f"dep-{i}==1.0" for i in range(MAX_EXTERNAL_DEP_NODES + 20)) + "\n"
    )
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    graph = export_graph(test_db, tmp_path / "data.json")
    ext_count = sum(1 for n in graph["nodes"] if n["type"] == "external_dependency")
    assert ext_count <= MAX_EXTERNAL_DEP_NODES


def test_export_graph_depends_on_edge_between_two_local_projects(scope_for, test_db, fake_home, tmp_path):
    # When a dependency name matches another locally-scanned project's
    # name, the depends_on edge's dst is a real graph node, not an
    # external_dependency placeholder (exporter.py: "if dst in by_id:
    # add_edge" generic branch).
    denoiser = fake_home / "projects" / "denoiser"
    (denoiser / "requirements.txt").write_text("img-tool==1.0\n")
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    graph = export_graph(test_db, tmp_path / "data.json")
    img_tool = next(n for n in graph["nodes"] if n["type"] == "project" and n["label"] == "img-tool")
    depends_on_to_project = [
        e for e in graph["edges"] if e["type"] == "depends_on" and e["target"] == img_tool["id"]
    ]
    assert depends_on_to_project, "expected a depends_on edge pointing at the real img-tool project node"


def test_export_graph_shares_component_skips_same_project_pair(scope_for, test_db, fake_home, tmp_path):
    # Two identical files *within the same project* must not produce a
    # shares_component_with edge (p1 == p2 guard).
    denoiser = fake_home / "projects" / "denoiser"
    original = (denoiser / "denoise.py").read_text()
    (denoiser / "denoise_dup.py").write_text(original)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)
    graph = export_graph(test_db, tmp_path / "data.json")
    share_edges = [e for e in graph["edges"] if e["type"] == "shares_component_with"]
    assert share_edges == []


def test_export_graph_shares_component_skips_pair_whose_project_record_is_excluded(
    scope_for, test_db, fake_home, tmp_path
):
    # Two different, non-null project roots both produced a
    # shares_component_with pair, but one project's own record has since
    # been marked missing -- project_id_by_root (built only from
    # non-missing graph_records) won't have an entry for it, so the
    # roll-up must be skipped (exporter.py: "if not id1 or not id2:
    # continue"), not crash on a missing id.
    proj_b = fake_home / "projects" / "img-tool"
    original = (fake_home / "projects" / "denoiser" / "denoise.py").read_text()
    (proj_b / "denoise_copy.py").write_text(original)
    indexer.run_scan(scope_for, dry_run=False, conn=test_db)

    test_db.execute(
        "UPDATE records SET scan_status='missing' WHERE record_type='project' AND path LIKE '%img-tool'"
    )
    test_db.commit()

    graph = export_graph(test_db, tmp_path / "data.json")
    share_edges = [e for e in graph["edges"] if e["type"] == "shares_component_with"]
    assert share_edges == []


def test_node_from_record_uses_path_basename_when_no_name():
    from relictindex.exporter import _node_from_record

    class FakeRow(dict):
        def __getitem__(self, key):
            return dict.get(self, key)

    row = FakeRow(
        id="abc", name=None, path="/some/dir/thing.py", record_type="component",
        project_root="/some/dir", language="Python", description=None,
        scan_status="ok", size_bytes=10, confidence="high",
    )
    node = _node_from_record(row)
    assert node["label"] == "thing.py"
    assert node["id"] == "abc"
