import sys
import threading
import time

import pytest

from relictindex import config, db as db_mod, watcher


def test_get_watchdog_raises_when_not_installed(monkeypatch):
    monkeypatch.setitem(sys.modules, "watchdog", None)
    monkeypatch.setitem(sys.modules, "watchdog.events", None)
    monkeypatch.setitem(sys.modules, "watchdog.observers", None)
    with pytest.raises(watcher.WatcherUnavailable, match="watch.*extra"):
        watcher.start_watching(roots=["/tmp"])


@pytest.fixture
def redirected_db(tmp_path, monkeypatch):
    """Points config.DATA_DIR/DB_PATH at a throwaway location outside any
    watched root, matching real usage (the index normally lives outside
    the directories it indexes) and avoiding the cross-thread sqlite3
    connection trap (each rescan opens its own connection in whatever
    thread the debounce timer fires on)."""
    db_dir = tmp_path / "relict_data"
    db_dir.mkdir()
    monkeypatch.setattr(config, "DATA_DIR", db_dir)
    monkeypatch.setattr(config, "DB_PATH", db_dir / "relict.db")
    return db_dir / "relict.db"


def _run_watcher_in_thread(**kwargs):
    stop_event = threading.Event()
    thread = threading.Thread(
        target=watcher.start_watching, kwargs={**kwargs, "stop_event": stop_event}, daemon=True,
    )
    thread.start()
    return thread, stop_event


def _wait_for(predicate, timeout=5.0, interval=0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def test_watch_root_change_triggers_a_real_rescan(tmp_path, redirected_db):
    watched = tmp_path / "watched"
    watched.mkdir()
    scope = config.ScanScope(roots=[str(watched)])

    events = []
    thread, stop_event = _run_watcher_in_thread(
        scope=scope, roots=[str(watched)], debounce_seconds=0.3, on_rescan=events.append,
    )
    try:
        assert _wait_for(lambda: thread.is_alive())
        time.sleep(0.2)  # let the observer actually start before writing
        (watched / "new_tool.py").write_text("#!/usr/bin/env python3\nprint('hi')\n")
        assert _wait_for(lambda: len(events) >= 1, timeout=5.0)
    finally:
        stop_event.set()
        thread.join(timeout=5)
        assert not thread.is_alive()

    assert len(events) == 1
    assert events[0].summary.files_written >= 1

    conn = db_mod.connect()
    rows = conn.execute("SELECT path FROM records WHERE record_type != 'project'").fetchall()
    assert str(watched / "new_tool.py") in {r["path"] for r in rows}


def test_watch_debounces_a_burst_of_changes_into_one_rescan(tmp_path, redirected_db):
    watched = tmp_path / "watched"
    watched.mkdir()
    scope = config.ScanScope(roots=[str(watched)])

    events = []
    thread, stop_event = _run_watcher_in_thread(
        scope=scope, roots=[str(watched)], debounce_seconds=0.5, on_rescan=events.append,
    )
    try:
        assert _wait_for(lambda: thread.is_alive())
        time.sleep(0.2)
        # A burst of several writes, all well within the debounce window --
        # must coalesce into exactly one rescan, not one per file.
        for i in range(5):
            (watched / f"file_{i}.py").write_text(f"print({i})")
            time.sleep(0.05)
        # Give it comfortably longer than the debounce window to settle and
        # confirm nothing else fires afterward (the regression this guards:
        # a rescan reading its own files must not re-trigger itself).
        time.sleep(1.5)
    finally:
        stop_event.set()
        thread.join(timeout=5)
        assert not thread.is_alive()

    assert len(events) == 1, f"expected exactly one coalesced rescan, got {len(events)}"
    assert events[0].summary.files_written == 5


def test_watch_rescan_never_retriggers_itself(tmp_path, redirected_db):
    """Regression test for the self-feedback loop this watcher is prone to:
    a rescan reads every file it indexes, and watchdog emits "opened"/
    "closed_no_write" events for plain reads -- reacting to those would
    make every rescan schedule another one, forever."""
    watched = tmp_path / "watched"
    watched.mkdir()
    (watched / "existing.py").write_text("print('already here')")
    scope = config.ScanScope(roots=[str(watched)])

    events = []
    thread, stop_event = _run_watcher_in_thread(
        scope=scope, roots=[str(watched)], debounce_seconds=0.3, on_rescan=events.append,
    )
    try:
        assert _wait_for(lambda: thread.is_alive())
        time.sleep(0.2)
        (watched / "trigger.py").write_text("print('new')")
        assert _wait_for(lambda: len(events) >= 1, timeout=5.0)
        # If the rescan's own reads were re-triggering itself, more events
        # would keep arriving roughly every debounce_seconds. Wait several
        # multiples of the debounce window and confirm nothing new shows up.
        time.sleep(1.2)
    finally:
        stop_event.set()
        thread.join(timeout=5)

    assert len(events) == 1, f"watcher re-triggered itself: {len(events)} rescans"


def test_watch_ignores_changes_under_data_dir(tmp_path, redirected_db):
    """The index database (config.DATA_DIR) can sit inside a watched root
    (e.g. watching the Relict checkout itself). Writes to it must never be
    treated as a change to rescan for -- same self-feedback-loop concern as
    above, triggered via a path instead of via reads."""
    watched = tmp_path / "watched"
    watched.mkdir()
    data_dir_inside = watched / "relict_data"
    data_dir_inside.mkdir()
    db_mod.connect(data_dir_inside / "relict.db").close()  # pre-create, like a real index

    import relictindex.config as config_mod
    import importlib
    # Re-point DATA_DIR/DB_PATH to live *inside* the watched root for this
    # one test, overriding the redirected_db fixture's own (outside) path.
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(config_mod, "DATA_DIR", data_dir_inside)
        mp.setattr(config_mod, "DB_PATH", data_dir_inside / "relict.db")

        scope = config.ScanScope(roots=[str(watched)])
        events = []
        thread, stop_event = _run_watcher_in_thread(
            scope=scope, roots=[str(watched)], debounce_seconds=0.3, on_rescan=events.append,
        )
        try:
            assert _wait_for(lambda: thread.is_alive())
            time.sleep(0.2)
            (watched / "real_change.py").write_text("print('x')")
            assert _wait_for(lambda: len(events) >= 1, timeout=5.0)
            time.sleep(1.0)
        finally:
            stop_event.set()
            thread.join(timeout=5)

        # Exactly one rescan from the real change; the index's own writes
        # to data_dir_inside during that rescan must not have scheduled more.
        assert len(events) == 1


def test_watch_stops_cleanly_on_stop_event(tmp_path, redirected_db):
    watched = tmp_path / "watched"
    watched.mkdir()
    scope = config.ScanScope(roots=[str(watched)])

    thread, stop_event = _run_watcher_in_thread(scope=scope, roots=[str(watched)], debounce_seconds=0.3)
    assert _wait_for(lambda: thread.is_alive())
    stop_event.set()
    thread.join(timeout=5)
    assert not thread.is_alive()


def test_watch_prints_startup_and_shutdown_lines(tmp_path, redirected_db, capsys):
    watched = tmp_path / "watched"
    watched.mkdir()
    scope = config.ScanScope(roots=[str(watched)])

    thread, stop_event = _run_watcher_in_thread(scope=scope, roots=[str(watched)], debounce_seconds=0.3)
    assert _wait_for(lambda: thread.is_alive())
    time.sleep(0.2)
    stop_event.set()
    thread.join(timeout=5)

    out = capsys.readouterr().out
    assert "watching" in out
    assert str(watched) in out
    assert "stopped" in out


def test_watch_default_print_line_when_no_on_rescan_callback(tmp_path, redirected_db, capsys):
    watched = tmp_path / "watched"
    watched.mkdir()
    scope = config.ScanScope(roots=[str(watched)])

    thread, stop_event = _run_watcher_in_thread(scope=scope, roots=[str(watched)], debounce_seconds=0.3)
    try:
        assert _wait_for(lambda: thread.is_alive())
        time.sleep(0.2)
        (watched / "f.py").write_text("print(1)")
        time.sleep(1.0)
    finally:
        stop_event.set()
        thread.join(timeout=5)

    out = capsys.readouterr().out
    assert "rescanned" in out


def test_watch_keyboard_interrupt_shuts_down_cleanly(tmp_path, redirected_db, monkeypatch, capsys):
    """With no stop_event (the real `relict watch` CLI path), the only way
    to stop is Ctrl+C -- a KeyboardInterrupt raised inside the wait loop.
    Must be caught, the observer stopped/joined, and start_watching return
    normally rather than letting the exception propagate as a traceback."""
    watched = tmp_path / "watched"
    watched.mkdir()
    scope = config.ScanScope(roots=[str(watched)])

    real_sleep = time.sleep
    call_count = {"n": 0}

    def interrupting_sleep(seconds):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise KeyboardInterrupt()
        real_sleep(seconds)

    monkeypatch.setattr(watcher.time, "sleep", interrupting_sleep)

    # No stop_event: this is exactly the CLI's call shape. Must return (not
    # raise) once the KeyboardInterrupt above fires on the first sleep.
    watcher.start_watching(scope=scope, roots=[str(watched)], debounce_seconds=0.3)

    out = capsys.readouterr().out
    assert "stopped" in out


def test_rescan_event_dataclass_fields():
    from relictindex.indexer import ScanSummary

    summary = ScanSummary(dry_run=False, roots=["/x"], files_written=3)
    ev = watcher.RescanEvent(changed_paths=2, summary=summary)
    assert ev.changed_paths == 2
    assert ev.summary is summary
