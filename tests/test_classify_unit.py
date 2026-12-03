from relictindex import classify


def test_classify_file_agent_markdown():
    rt = classify.classify_file(
        name="reviewer.md", ext=".md", parent_dirname="agents", is_executable=False,
        has_shebang=False, is_manifest=False, is_skill_md=False, is_agent_md=True,
    )
    assert rt == "agent"


def test_classify_file_multimedia_not_shadowed_by_doc_check():
    # ext in MULTIMEDIA_EXTENSIONS must win over the generic component/doc
    # fallthrough when it isn't a skill/agent/doc filename.
    rt = classify.classify_file(
        name="screenshot.png", ext=".png", parent_dirname="assets", is_executable=False,
        has_shebang=False, is_manifest=False, is_skill_md=False, is_agent_md=False,
    )
    assert rt == "multimedia"


def test_classify_file_empty_extension_is_configuration():
    rt = classify.classify_file(
        name="LICENSE", ext="", parent_dirname="repo-root", is_executable=False,
        has_shebang=False, is_manifest=False, is_skill_md=False, is_agent_md=False,
    )
    assert rt == "configuration"


def test_classify_file_unknown_extension_falls_back_to_component():
    rt = classify.classify_file(
        name="data.unknownext", ext=".unknownext", parent_dirname="repo-root", is_executable=False,
        has_shebang=False, is_manifest=False, is_skill_md=False, is_agent_md=False,
    )
    assert rt == "component"


def test_is_agent_markdown_requires_agents_in_path():
    assert classify.is_agent_markdown("reviewer.md", ("home", "agents", "reviewer.md")) is True
    assert classify.is_agent_markdown("reviewer.md", ("home", "docs", "reviewer.md")) is False
    assert classify.is_agent_markdown("reviewer.txt", ("home", "agents", "reviewer.txt")) is False


def test_is_skill_markdown_matches_exact_name_or_skills_dir():
    assert classify.is_skill_markdown("SKILL.md", ()) is True
    assert classify.is_skill_markdown("skill.md", ("skills", "x")) is True
    assert classify.is_skill_markdown("skill.md", ("docs", "x")) is False


def test_is_project_marker_present_via_git_dir():
    assert classify.is_project_marker_present([], had_git_dir=True) is True


def test_is_project_marker_present_via_marker_file():
    assert classify.is_project_marker_present(["package.json", "README.md"], had_git_dir=False) is True


def test_is_project_marker_present_false_when_neither():
    assert classify.is_project_marker_present(["README.md"], had_git_dir=False) is False


def test_detect_language_unknown_extension_returns_none():
    assert classify.detect_language(".zzz") is None
