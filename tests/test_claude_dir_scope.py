from globalindex import indexer
from globalindex.config import ScanScope


def test_claude_internal_dirs_never_scanned(tmp_path):
    """.claude holds Claude Code's own runtime/session data alongside
    developer-authored skills/config. Only the latter should be scanned --
    session-env and shell-snapshots in particular can contain exported
    secrets, and must never be opened."""
    home = tmp_path / "home"
    claude = home / ".claude"

    skills = claude / "skills" / "demo"
    skills.mkdir(parents=True)
    (skills / "SKILL.md").write_text("---\nname: demo\ndescription: A demo skill.\n---\n")

    (claude / "settings.json").write_text('{"theme": "dark"}')

    session_env = claude / "session-env" / "abc123"
    session_env.mkdir(parents=True)
    (session_env / "env.sh").write_text("export SUPER_SECRET_TOKEN=abc123xyz\n")

    snapshots = claude / "shell-snapshots"
    snapshots.mkdir(parents=True)
    (snapshots / "snapshot.sh").write_text("export AWS_SECRET_ACCESS_KEY=leaked\n")

    projects_transcripts = claude / "projects" / "some-project"
    projects_transcripts.mkdir(parents=True)
    (projects_transcripts / "abc.jsonl").write_text('{"role":"user","content":"my password is hunter2"}\n')

    (claude / "history.jsonl").write_text('{"display":"secret query"}\n')
    (claude / ".claude.json").write_text('{"oauthAccount": {"accessToken": "leaked-token"}}')

    scope = ScanScope(roots=[str(home)])
    summary = indexer.run_scan(scope, dry_run=True)

    all_warnings = " ".join(summary.sample_warnings)
    assert "session-env" not in all_warnings
    assert "shell-snapshots" not in all_warnings
    assert summary.by_type.get("skill", 0) == 1

    import globalindex.scanner as scanner_mod
    seen_paths = {
        e.path for e in scanner_mod.walk(scope)
        if hasattr(e, "path") and isinstance(e, scanner_mod.FileEntry)
    }
    assert not any("session-env" in p for p in seen_paths)
    assert not any("shell-snapshots" in p for p in seen_paths)
    assert not any("/projects/" in p and ".claude" in p for p in seen_paths)
    assert not any(p.endswith("history.jsonl") for p in seen_paths)
    assert not any(p.endswith(".claude.json") for p in seen_paths)
    assert any(p.endswith("SKILL.md") for p in seen_paths)
    assert any(p.endswith("settings.json") for p in seen_paths)
