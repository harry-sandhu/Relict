import http.client
import threading
import time

from relictindex.server import serve_dashboard


def test_serve_dashboard_serves_real_file_over_http(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html><body>hello relict</body></html>")

    import relictindex.server as server_mod

    opened = {}
    monkeypatch.setattr(server_mod.webbrowser, "open", lambda url: opened.setdefault("url", url))

    real_cls = server_mod.http.server.ThreadingHTTPServer
    created = {}

    class CapturingServer(real_cls):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            created["instance"] = self

    monkeypatch.setattr(server_mod.http.server, "ThreadingHTTPServer", CapturingServer)

    # serve_dashboard blocks on serve_forever(), so run the real thing in a
    # background thread -- this exercises the actual bind/serve/shutdown path,
    # not a stubbed-out loop.
    thread = threading.Thread(
        target=serve_dashboard, args=(dist,), kwargs={"port": 0, "open_browser": True}, daemon=True,
    )
    thread.start()
    for _ in range(50):
        if "instance" in created:
            break
        time.sleep(0.05)
    else:
        raise AssertionError("server never started")

    assert opened["url"].startswith("http://127.0.0.1:")

    httpd = created["instance"]
    port = httpd.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", "/index.html")
        resp = conn.getresponse()
        body = resp.read()
        assert resp.status == 200
        assert b"hello relict" in body
    finally:
        conn.close()
        httpd.shutdown()
        thread.join(timeout=5)
        httpd.server_close()


def test_serve_dashboard_browser_open_failure_is_swallowed(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("ok")

    import relictindex.server as server_mod

    def raise_err(url):
        raise RuntimeError("no display")
    monkeypatch.setattr(server_mod.webbrowser, "open", raise_err)

    real_cls = server_mod.http.server.ThreadingHTTPServer
    created = {}

    class CapturingServer(real_cls):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            created["instance"] = self

    monkeypatch.setattr(server_mod.http.server, "ThreadingHTTPServer", CapturingServer)

    thread = threading.Thread(
        target=serve_dashboard, args=(dist,), kwargs={"port": 0, "open_browser": True}, daemon=True,
    )
    thread.start()
    for _ in range(50):
        if "instance" in created:
            break
        time.sleep(0.05)
    else:
        raise AssertionError("server never started")

    # webbrowser.open raised, but serve_dashboard must have swallowed it and
    # gone on to serve_forever() regardless.
    httpd = created["instance"]
    httpd.shutdown()
    thread.join(timeout=5)
    httpd.server_close()


def test_serve_dashboard_skips_browser_when_disabled(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("ok")

    import relictindex.server as server_mod

    called = {"n": 0}
    monkeypatch.setattr(server_mod.webbrowser, "open", lambda url: called.__setitem__("n", called["n"] + 1))

    real_cls = server_mod.http.server.ThreadingHTTPServer
    created = {}

    class CapturingServer(real_cls):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            created["instance"] = self

    monkeypatch.setattr(server_mod.http.server, "ThreadingHTTPServer", CapturingServer)

    thread = threading.Thread(
        target=serve_dashboard, args=(dist,), kwargs={"port": 0, "open_browser": False}, daemon=True,
    )
    thread.start()
    for _ in range(50):
        if "instance" in created:
            break
        time.sleep(0.05)
    else:
        raise AssertionError("server never started")

    assert called["n"] == 0
    httpd = created["instance"]
    httpd.shutdown()
    thread.join(timeout=5)
    httpd.server_close()


def test_serve_dashboard_keyboard_interrupt_is_handled_gracefully(tmp_path, monkeypatch, capsys):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("ok")

    import relictindex.server as server_mod
    monkeypatch.setattr(server_mod.webbrowser, "open", lambda url: None)

    real_cls = server_mod.http.server.ThreadingHTTPServer

    class InterruptingServer(real_cls):
        def serve_forever(self, *a, **kw):
            raise KeyboardInterrupt()

    monkeypatch.setattr(server_mod.http.server, "ThreadingHTTPServer", InterruptingServer)

    # Here serve_forever raises synchronously -- no background thread needed.
    serve_dashboard(dist, port=0, open_browser=False)
    captured = capsys.readouterr()
    assert "Stopped." in captured.out
