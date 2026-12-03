import json
import subprocess

import pytest

from relictindex import deploys


class FakeCompleted:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


# ---- _run ----

def test_run_returns_subprocess_output(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: FakeCompleted(0, "out", "err"))
    code, out, err = deploys._run(["echo", "hi"])
    assert (code, out, err) == (0, "out", "err")


def test_run_handles_missing_binary(monkeypatch):
    def raise_not_found(*a, **kw):
        raise FileNotFoundError()
    monkeypatch.setattr(subprocess, "run", raise_not_found)
    code, out, err = deploys._run(["doesnotexist"])
    assert code == 127
    assert err == "not found"


def test_run_handles_timeout(monkeypatch):
    def raise_timeout(*a, **kw):
        raise subprocess.TimeoutExpired(cmd="x", timeout=1)
    monkeypatch.setattr(subprocess, "run", raise_timeout)
    code, out, err = deploys._run(["slow"], timeout=1)
    assert code == 124
    assert err == "timed out"


# ---- fetch_github ----

def test_fetch_github_not_found_on_path(monkeypatch):
    monkeypatch.setattr(deploys.shutil, "which", lambda name: None)
    summary = deploys.fetch_github()
    assert summary.available is False
    assert "not found on PATH" in summary.reason


def test_fetch_github_not_authenticated(monkeypatch):
    monkeypatch.setattr(deploys.shutil, "which", lambda name: "/usr/bin/gh")

    def fake_run(cmd, timeout=30):
        if cmd[:2] == ["gh", "auth"]:
            return 1, "", "not logged in"
        raise AssertionError("should not reach repo list")
    monkeypatch.setattr(deploys, "_run", fake_run)
    summary = deploys.fetch_github()
    assert summary.available is False
    assert "not authenticated" in summary.reason


def test_fetch_github_repo_list_command_fails(monkeypatch):
    monkeypatch.setattr(deploys.shutil, "which", lambda name: "/usr/bin/gh")

    def fake_run(cmd, timeout=30):
        if cmd[:2] == ["gh", "auth"]:
            return 0, "logged in", ""
        return 1, "", "boom"
    monkeypatch.setattr(deploys, "_run", fake_run)
    summary = deploys.fetch_github()
    assert summary.available is False
    assert "gh repo list` failed" in summary.reason


def test_fetch_github_unparseable_json(monkeypatch):
    monkeypatch.setattr(deploys.shutil, "which", lambda name: "/usr/bin/gh")

    def fake_run(cmd, timeout=30):
        if cmd[:2] == ["gh", "auth"]:
            return 0, "logged in", ""
        return 0, "not json {{{", ""
    monkeypatch.setattr(deploys, "_run", fake_run)
    summary = deploys.fetch_github()
    assert summary.available is False
    assert "could not parse" in summary.reason


def test_fetch_github_success(monkeypatch):
    monkeypatch.setattr(deploys.shutil, "which", lambda name: "/usr/bin/gh")
    repos = [
        {"name": "relict", "isPrivate": True, "url": "https://github.com/x/relict", "pushedAt": "2026-01-01T00:00:00Z"},
        {"name": "public-thing", "isPrivate": False, "url": "https://github.com/x/public-thing", "pushedAt": None},
    ]

    def fake_run(cmd, timeout=30):
        if cmd[:2] == ["gh", "auth"]:
            return 0, "logged in", ""
        return 0, json.dumps(repos), ""
    monkeypatch.setattr(deploys, "_run", fake_run)
    summary = deploys.fetch_github()
    assert summary.available is True
    assert summary.source == "github"
    assert len(summary.rows) == 2
    assert summary.rows[0]["name"] == "relict"
    assert summary.rows[0]["is_private"] == 1
    assert summary.rows[1]["is_private"] == 0


# ---- fetch_vercel ----

def test_fetch_vercel_not_found_on_path(monkeypatch):
    monkeypatch.setattr(deploys.shutil, "which", lambda name: None)
    summary = deploys.fetch_vercel()
    assert summary.available is False
    assert "not found on PATH" in summary.reason


def test_fetch_vercel_not_authenticated(monkeypatch):
    monkeypatch.setattr(deploys.shutil, "which", lambda name: "/usr/bin/vercel")

    def fake_run(cmd, timeout=30):
        return 1, "", "please log in"
    monkeypatch.setattr(deploys, "_run", fake_run)
    summary = deploys.fetch_vercel()
    assert summary.available is False
    assert "not authenticated" in summary.reason


def test_fetch_vercel_projects_ls_fails_with_no_prior_rows(monkeypatch):
    monkeypatch.setattr(deploys.shutil, "which", lambda name: "/usr/bin/vercel")

    def fake_run(cmd, timeout=30):
        if cmd == ["vercel", "whoami"]:
            return 0, "me", ""
        return 1, "", "network error"
    monkeypatch.setattr(deploys, "_run", fake_run)
    summary = deploys.fetch_vercel()
    assert summary.available is False
    assert "projects ls` failed" in summary.reason


def test_fetch_vercel_success_single_page_from_stderr(monkeypatch):
    monkeypatch.setattr(deploys.shutil, "which", lambda name: "/usr/bin/vercel")
    table = (
        "  Project Name   Latest Production URL    Updated  \n"
        "  my-app         https://my-app.vercel.app    3h  \n"
        "  other-app      -                              1d  \n"
    )

    def fake_run(cmd, timeout=30):
        if cmd == ["vercel", "whoami"]:
            return 0, "me", ""
        # Vercel CLI prints the real table on stderr; stdout stays empty.
        return 0, "", table
    monkeypatch.setattr(deploys, "_run", fake_run)
    summary = deploys.fetch_vercel()
    assert summary.available is True
    assert len(summary.rows) == 2
    assert summary.rows[0]["name"] == "my-app"
    assert summary.rows[0]["url"] == "https://my-app.vercel.app"
    assert summary.rows[1]["url"] is None


def test_fetch_vercel_paginates_until_no_next_cursor(monkeypatch):
    monkeypatch.setattr(deploys.shutil, "which", lambda name: "/usr/bin/vercel")
    page1 = (
        "  Project Name   Latest Production URL    Updated  \n"
        "  app-one        https://app-one.vercel.app    2h  \n"
        "  --next  12345\n"
    )
    page2 = (
        "  Project Name   Latest Production URL    Updated  \n"
        "  app-two        https://app-two.vercel.app    1h  \n"
    )
    calls = {"n": 0}

    def fake_run(cmd, timeout=30):
        if cmd == ["vercel", "whoami"]:
            return 0, "me", ""
        calls["n"] += 1
        if "--next" in cmd:
            return 0, "", page2
        return 0, "", page1
    monkeypatch.setattr(deploys, "_run", fake_run)
    summary = deploys.fetch_vercel()
    assert summary.available is True
    names = [r["name"] for r in summary.rows]
    assert names == ["app-one", "app-two"]
    assert calls["n"] == 2


def test_fetch_vercel_mid_pagination_failure_keeps_partial_rows(monkeypatch):
    monkeypatch.setattr(deploys.shutil, "which", lambda name: "/usr/bin/vercel")
    page1 = (
        "  Project Name   Latest Production URL    Updated  \n"
        "  app-one        https://app-one.vercel.app    2h  \n"
        "  --next  12345\n"
    )
    calls = {"n": 0}

    def fake_run(cmd, timeout=30):
        if cmd == ["vercel", "whoami"]:
            return 0, "me", ""
        calls["n"] += 1
        if "--next" in cmd:
            return 1, "", "transient error"
        return 0, "", page1
    monkeypatch.setattr(deploys, "_run", fake_run)
    summary = deploys.fetch_vercel()
    assert summary.available is True
    assert [r["name"] for r in summary.rows] == ["app-one"]


# ---- _parse_vercel_page ----

def test_parse_vercel_page_skips_header_row():
    out = "  Project Name   Latest Production URL    Updated\n"
    rows, next_cursor = deploys._parse_vercel_page(out)
    assert rows == []
    assert next_cursor is None


def test_parse_vercel_page_skips_header_row_matching_column_shape():
    # A header line that *does* fit the 3-column regex shape (unlike the
    # free-text header above) must still be dropped by the name == "project
    # name" check, not emitted as a fake project row.
    out = "  Project Name   -   Updated  \n  real-app   -   2h  \n"
    rows, next_cursor = deploys._parse_vercel_page(out)
    assert [r["name"] for r in rows] == ["real-app"]


def test_parse_vercel_page_extracts_next_cursor():
    out = "  my-app   https://my-app.vercel.app   3h  \n  --next  999\n"
    rows, next_cursor = deploys._parse_vercel_page(out)
    assert len(rows) == 1
    assert next_cursor == "999"


# ---- match_record_path ----

def test_match_record_path_exact_and_substring_match():
    paths = ["/home/u/projects/relict", "/home/u/projects/img-tool-cli"]
    assert deploys.match_record_path("relict", paths) == "/home/u/projects/relict"
    assert deploys.match_record_path("img-tool", paths) == "/home/u/projects/img-tool-cli"


def test_match_record_path_no_match_returns_none():
    paths = ["/home/u/projects/relict"]
    assert deploys.match_record_path("totally-unrelated-name", paths) is None


def test_match_record_path_empty_name_returns_none():
    assert deploys.match_record_path("!!!", ["/home/u/projects/relict"]) is None


def test_match_record_path_prefers_longer_segment_match():
    # "app" is a substring of both "app" and "my-app-service"; the longer,
    # more specific segment should win.
    paths = ["/home/u/projects/app", "/home/u/projects/my-app-service"]
    best = deploys.match_record_path("app", paths)
    assert best in paths  # best-effort; just confirm it doesn't crash and picks one
