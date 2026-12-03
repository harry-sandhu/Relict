from relictindex import config


def test_load_scope_defaults_to_home(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "USER_CONFIG_PATHS", [tmp_path / "nonexistent.toml"])
    scope = config.load_scope()
    assert scope.roots == [str(config.HOME)]
    assert scope.excluded_dir_names == config.DEFAULT_EXCLUDED_DIR_NAMES
    assert scope.extra_excluded_paths == set()


def test_load_scope_reads_roots_exclude_dirs_and_exclude_paths(monkeypatch, tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        '[scan]\n'
        'roots = ["~/code", "/srv/data"]\n'
        'exclude_dirs = ["my_cache_dir"]\n'
        'exclude_paths = ["~/code/secret_project"]\n'
    )
    monkeypatch.setattr(config, "USER_CONFIG_PATHS", [cfg])
    monkeypatch.setattr(config.os.path, "expanduser", lambda p: p.replace("~", "/home/fakeuser"))
    scope = config.load_scope()
    assert scope.roots == ["/home/fakeuser/code", "/srv/data"]
    assert "my_cache_dir" in scope.excluded_dir_names
    # Defaults are still present -- exclude_dirs extends, not replaces.
    assert "node_modules" in scope.excluded_dir_names
    assert scope.extra_excluded_paths == {"/home/fakeuser/code/secret_project"}


def test_load_scope_skips_malformed_toml_and_falls_back_to_defaults(monkeypatch, tmp_path):
    cfg = tmp_path / "bad.toml"
    cfg.write_text("this is not [ valid toml at all ===")
    monkeypatch.setattr(config, "USER_CONFIG_PATHS", [cfg])
    scope = config.load_scope()
    assert scope.roots == [str(config.HOME)]


def test_load_scope_stops_at_first_existing_config_path(monkeypatch, tmp_path):
    first = tmp_path / "first.toml"
    first.write_text('[scan]\nroots = ["/first"]\n')
    second = tmp_path / "second.toml"
    second.write_text('[scan]\nroots = ["/second"]\n')
    monkeypatch.setattr(config, "USER_CONFIG_PATHS", [first, second])
    scope = config.load_scope()
    assert scope.roots == ["/first"]


def test_load_scope_falls_through_to_second_path_if_first_missing(tmp_path, monkeypatch):
    missing = tmp_path / "missing.toml"
    present = tmp_path / "present.toml"
    present.write_text('[scan]\nroots = ["/present"]\n')
    monkeypatch.setattr(config, "USER_CONFIG_PATHS", [missing, present])
    scope = config.load_scope()
    assert scope.roots == ["/present"]


def test_load_scope_scan_table_present_but_empty_keeps_defaults(monkeypatch, tmp_path):
    cfg = tmp_path / "empty_scan.toml"
    cfg.write_text("[scan]\n")
    monkeypatch.setattr(config, "USER_CONFIG_PATHS", [cfg])
    scope = config.load_scope()
    assert scope.roots == [str(config.HOME)]
    assert scope.excluded_dir_names == config.DEFAULT_EXCLUDED_DIR_NAMES


def test_scan_scope_defaults_are_independent_instances():
    from relictindex.config import ScanScope
    a = ScanScope()
    b = ScanScope()
    a.excluded_dir_names.add("only_in_a")
    assert "only_in_a" not in b.excluded_dir_names
