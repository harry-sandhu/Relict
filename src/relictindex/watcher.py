"""Optional live filesystem watcher, on top of (never instead of) running
`relict scan` by hand. This is the "filesystem watcher for live updates"
gap the README's Status section used to list as not implemented.

Nothing here touches the network -- it only watches local paths and, when
something settles, calls the exact same indexer.run_scan path `relict scan`
already uses. It is opt-in: nothing starts watching anything unless the
user explicitly installs the `watch` extra and runs `relict watch`.
"""
from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass

from . import config, indexer
from .config import ScanScope

DEBOUNCE_SECONDS = 2.0


class WatcherUnavailable(RuntimeError):
    """Raised when watchdog isn't installed."""


def _get_watchdog():
    try:
        from watchdog.events import FileSystemEventHandler
        from watchdog.observers import Observer
    except ImportError as e:
        raise WatcherUnavailable(
            "Live watching needs the 'watch' extra, which isn't installed. "
            "Run: pip install 'relictindex[watch]'"
        ) from e
    return Observer, FileSystemEventHandler


@dataclass
class RescanEvent:
    """One debounced rescan trigger, for tests and for the CLI's per-rescan
    print line."""
    changed_paths: int
    summary: "indexer.ScanSummary"


def start_watching(
    scope: ScanScope | None = None,
    roots: list[str] | None = None,
    debounce_seconds: float = DEBOUNCE_SECONDS,
    on_rescan=None,
    stop_event: threading.Event | None = None,
) -> None:
    """Blocks, watching `roots` (default: scope.roots) for changes and
    triggering a real `indexer.run_scan` (dry_run=False) after each burst of
    activity settles for `debounce_seconds`. Runs until `stop_event` is set
    or a KeyboardInterrupt is received; either way the observer is stopped
    and joined before returning, so no thread is left dangling.

    `on_rescan`, if given, is called with a RescanEvent after each rescan --
    used by tests to observe rescans without depending on stdout, and could
    be used by a future caller that wants the summary without print output.

    Each debounced rescan calls `indexer.run_scan` with no explicit
    connection, so it opens (and closes) its own sqlite3 connection inside
    whatever thread the debounce timer fires on -- sqlite3 connections are
    thread-affine, so a connection created elsewhere (e.g. in the caller's
    thread) cannot safely be passed in and used here instead. Point
    `config.DB_PATH` at a test database instead, if you need to redirect it.
    """
    Observer, FileSystemEventHandler = _get_watchdog()

    scope = scope or config.load_scope()
    roots = roots or scope.roots
    # Relict's own index (data/relict.db, -wal, -shm) can sit inside a
    # watched root (e.g. watching the Relict checkout itself). Without this
    # guard, each rescan's writes to that file would be seen as a new
    # change and schedule another rescan, forever.
    data_dir_abs = os.path.abspath(str(config.DATA_DIR))

    lock = threading.Lock()
    timer: threading.Timer | None = None
    pending_paths: set[str] = set()

    def _run_rescan() -> None:
        with lock:
            changed = len(pending_paths)
            pending_paths.clear()
        summary = indexer.run_scan(scope, roots=roots, dry_run=False)
        if on_rescan is not None:
            on_rescan(RescanEvent(changed_paths=changed, summary=summary))
        else:
            print(
                f"[relict watch] {changed} change(s) settled -- rescanned "
                f"({summary.files_written} written, {summary.errors} errors)"
            )

    def _schedule_rescan(path: str) -> None:
        nonlocal timer
        with lock:
            pending_paths.add(path)
            if timer is not None:
                timer.cancel()
            timer = threading.Timer(debounce_seconds, _run_rescan)
            timer.daemon = True
            timer.start()

    # watchdog also emits "opened" and "closed_no_write" for plain reads --
    # the rescan itself reads every file, so reacting to those would make
    # each rescan schedule the next one forever. Only react to events that
    # actually indicate a change: a write finishing ("closed", i.e.
    # IN_CLOSE_WRITE), a create, a delete, a move, or a direct "modified".
    _CHANGE_EVENT_TYPES = {"created", "deleted", "modified", "moved", "closed"}

    class Handler(FileSystemEventHandler):
        def on_any_event(self, event) -> None:
            if event.event_type not in _CHANGE_EVENT_TYPES:
                return
            if event.is_directory and event.event_type != "deleted":
                return
            if os.path.abspath(event.src_path).startswith(data_dir_abs + os.sep) or \
                    os.path.abspath(event.src_path) == data_dir_abs:
                return
            _schedule_rescan(event.src_path)

    observer = Observer()
    handler = Handler()
    for root in roots:
        observer.schedule(handler, root, recursive=True)

    print(f"[relict watch] watching: {', '.join(roots)} (Ctrl+C to stop)")
    observer.start()
    try:
        while stop_event is None or not stop_event.is_set():
            time.sleep(0.2)
            if stop_event is None and not observer.is_alive():
                break
    except KeyboardInterrupt:
        pass
    finally:
        with lock:
            if timer is not None:
                timer.cancel()
        observer.stop()
        observer.join(timeout=5)
        print("\n[relict watch] stopped.")
