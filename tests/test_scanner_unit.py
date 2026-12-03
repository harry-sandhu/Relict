import os

from relictindex import config, scanner
from relictindex.config import ScanScope


# ---- should_exclude_dir ----

def test_should_exclude_dir_abs_path_exact_match():
    scope = ScanScope(roots=["/x"])
    scope.excluded_abs_paths = {"/proc"}
    assert scanner.should_exclude_dir("/", "proc", scope) is True


def test_should_exclude_dir_abs_path_prefix_match():
    scope = ScanScope(roots=["/x"])
    scope.excluded_abs_paths = {"/mnt/external"}
    # "/mnt/external/sub" starts with "/mnt/external/" -- excluded even though
    # the dir being checked is a level below the excluded path itself.
    assert scanner.should_exclude_dir("/mnt/external", "sub", scope) is True


def test_should_exclude_dir_extra_excluded_paths():
    scope = ScanScope(roots=["/x"])
    scope.extra_excluded_paths = {"/home/user/private"}
    assert scanner.should_exclude_dir("/home/user", "private", scope) is True


def test_should_exclude_dir_default_dir_name():
    scope = ScanScope(roots=["/x"])
    assert scanner.should_exclude_dir("/home/user/project", "node_modules", scope) is True


def test_should_exclude_dir_hidden_dir_not_allowlisted():
    scope = ScanScope(roots=["/x"])
    assert scanner.should_exclude_dir("/home/user", ".config", scope) is True


def test_should_exclude_dir_allowed_hidden_dir():
    scope = ScanScope(roots=["/x"])
    assert scanner.should_exclude_dir("/home/user", ".claude", scope) is False


def test_should_exclude_dir_claude_subdir_not_in_allowlist():
    scope = ScanScope(roots=["/x"])
    # Direct child of a ".claude" dir that isn't one of the allowed subdirs
    # (skills/agents/commands/hooks/plugins/plans) must be excluded.
    assert scanner.should_exclude_dir("/home/user/.claude", "shell-snapshots", scope) is True


def test_should_exclude_dir_claude_subdir_in_allowlist():
    scope = ScanScope(roots=["/x"])
    assert scanner.should_exclude_dir("/home/user/.claude", "skills", scope) is False


def test_should_exclude_dir_ordinary_dir_not_excluded():
    scope = ScanScope(roots=["/x"])
    assert scanner.should_exclude_dir("/home/user/project", "src", scope) is False


# ---- walk / _walk_one ----

def test_walk_skips_nonexistent_root(tmp_path):
    scope = ScanScope(roots=[str(tmp_path / "does_not_exist"), str(tmp_path)])
    (tmp_path / "real_file.py").write_text("x = 1\n")
    entries = list(scanner.walk(scope))
    # Only the real root should have produced anything; no crash on the
    # missing one.
    assert any(isinstance(e, scanner.FileEntry) and e.path.endswith("real_file.py") for e in entries)


def test_walk_one_respects_max_walk_depth(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MAX_WALK_DEPTH", 1)
    deep = tmp_path / "a" / "b" / "c" / "d"
    deep.mkdir(parents=True)
    (tmp_path / "a" / "shallow.py").write_text("x = 1\n")
    (deep / "too_deep.py").write_text("y = 2\n")

    scope = ScanScope(roots=[str(tmp_path)])
    entries = list(scanner.walk(scope))
    paths = [e.path for e in entries if isinstance(e, scanner.FileEntry)]
    assert any("shallow.py" in p for p in paths)
    assert not any("too_deep.py" in p for p in paths)


def test_walk_one_skips_symlinked_subdirectory(tmp_path):
    target = tmp_path / "real_target"
    target.mkdir()
    (target / "inside.py").write_text("x = 1\n")
    linked = tmp_path / "project" / "linked_dir"
    linked.parent.mkdir()
    try:
        linked.symlink_to(target)
    except OSError:
        return  # platform without symlink support in this sandbox; skip quietly
    scope = ScanScope(roots=[str(tmp_path)])
    entries = list(scanner.walk(scope))
    paths = [e.path for e in entries if isinstance(e, scanner.FileEntry)]
    assert not any("linked_dir" in p for p in paths)


def test_walk_one_skips_subdir_when_islink_check_raises_oserror(tmp_path, monkeypatch):
    # A transient OSError from os.path.islink (e.g. a dir vanishing mid-walk,
    # or a permission error on stat) must exclude that subdirectory rather
    # than propagate and abort the whole scan.
    (tmp_path / "flaky").mkdir()
    (tmp_path / "flaky" / "inside.py").write_text("x = 1\n")
    (tmp_path / "fine").mkdir()
    (tmp_path / "fine" / "inside.py").write_text("y = 2\n")

    real_islink = os.path.islink

    def flaky_islink(path):
        if str(path).endswith("flaky"):
            raise OSError("transient stat failure")
        return real_islink(path)

    monkeypatch.setattr(os.path, "islink", flaky_islink)
    scope = ScanScope(roots=[str(tmp_path)])
    entries = list(scanner.walk(scope))
    paths = [e.path for e in entries if isinstance(e, scanner.FileEntry)]
    assert not any("flaky" in p for p in paths)
    assert any("fine" in p for p in paths)


def test_walk_one_claude_dir_only_includes_allowlisted_files(tmp_path):
    claude_dir = tmp_path / ".claude"
    claude_dir.mkdir()
    (claude_dir / "settings.json").write_text("{}")
    (claude_dir / "shell-snapshot.sh").write_text("# should never be yielded")
    scope = ScanScope(roots=[str(tmp_path)])
    entries = list(scanner.walk(scope))
    paths = [e.path for e in entries if isinstance(e, scanner.FileEntry)]
    assert any(p.endswith("settings.json") for p in paths)
    assert not any("shell-snapshot.sh" in p for p in paths)


# ---- inspect_file: direct unit coverage of each branch ----

def test_inspect_file_symlinked_file_is_skipped(tmp_path):
    target = tmp_path / "real.txt"
    target.write_text("hello")
    link = tmp_path / "link.txt"
    try:
        link.symlink_to(target)
    except OSError:
        return
    result = scanner.inspect_file(str(link), None)
    assert result.fields["scan_status"] == "skipped_symlink"
    assert result.fields["is_symlink"] == 1


def test_inspect_file_windows_executable_detection(tmp_path, monkeypatch):
    f = tmp_path / "tool.exe"
    f.write_bytes(b"not a real PE binary, just bytes for the test")
    monkeypatch.setattr(scanner, "_is_windows", lambda: True)
    result = scanner.inspect_file(str(f), None)
    assert result.fields["is_executable"] == 1


def test_inspect_file_windows_non_executable_extension(tmp_path, monkeypatch):
    f = tmp_path / "notes.txt"
    f.write_text("just notes")
    monkeypatch.setattr(scanner, "_is_windows", lambda: True)
    result = scanner.inspect_file(str(f), None)
    assert result.fields["is_executable"] == 0


def test_inspect_file_skips_large_file(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MAX_TEXT_READ_BYTES", 10)
    f = tmp_path / "big.py"
    f.write_text("x" * 100)
    result = scanner.inspect_file(str(f), None)
    assert result.fields["scan_status"] == "skipped_large"
    assert result.fields["size_bytes"] == 100
    assert "byte read cap" in result.warnings[0]


def test_inspect_file_permission_error_on_read(tmp_path, monkeypatch):
    f = tmp_path / "unreadable.py"
    f.write_text("x = 1\n")

    import builtins
    real_open = builtins.open

    def raising_open(path, *a, **kw):
        if str(path) == str(f):
            raise PermissionError("denied")
        return real_open(path, *a, **kw)

    monkeypatch.setattr(builtins, "open", raising_open)
    result = scanner.inspect_file(str(f), None)
    assert result.fields["scan_status"] == "skipped_permission"


def test_inspect_file_detects_binary_content(tmp_path):
    f = tmp_path / "weird.data"
    f.write_bytes(bytes(range(256)) * 4)  # plenty of non-text bytes -> _looks_binary True
    result = scanner.inspect_file(str(f), None)
    assert result.fields["scan_status"] == "skipped_binary"
    assert result.fields["content_hash"] is not None


def test_inspect_file_executable_without_shebang_gets_dot_slash_invocation(tmp_path):
    f = tmp_path / "runme"
    f.write_text("just a plain text body, no shebang line here\n")
    os.chmod(f, 0o755)
    result = scanner.inspect_file(str(f), None)
    assert result.fields["invocation"] == "./runme"


def test_looks_binary_empty_sample_is_not_binary():
    assert scanner._looks_binary(b"") is False


def test_looks_binary_null_byte_is_binary():
    assert scanner._looks_binary(b"abc\x00def") is True


def test_looks_binary_mostly_text_is_not_binary():
    assert scanner._looks_binary(b"def hello():\n    return 1\n") is False
