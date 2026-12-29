import http.server
import json
import sys
import threading

import pytest

import check_release
import set_app_release

BACKEND = "ghcr.io/owner/project/backend@sha256:" + "a" * 64
FRONTEND = "ghcr.io/owner/project/frontend@sha256:" + "b" * 64
RELEASE = {"backend_image": BACKEND, "frontend_image": FRONTEND, "version": "c" * 40}


def record(monkeypatch, path, release):
    monkeypatch.setenv("APP_RELEASE", release if isinstance(release, str) else json.dumps(release))
    monkeypatch.setattr("sys.argv", ["set_app_release.py", "--state", str(path)])
    set_app_release.main()


def test_pinned_release_is_recorded(tmp_path, monkeypatch):
    path = tmp_path / "app-release.json"
    record(monkeypatch, path, RELEASE)
    assert json.loads(path.read_text()) == RELEASE


@pytest.mark.parametrize("release", [
    "", "[]", {**RELEASE, "backend_image": "ghcr.io/owner/project/backend:latest"},
    {**RELEASE, "backend_image": FRONTEND}, {**RELEASE, "version": "main"},
    {"version": "c" * 40}, {**RELEASE, "extra": "value"}])
def test_invalid_release_keeps_the_previous_one(tmp_path, monkeypatch, release):
    path = tmp_path / "app-release.json"
    path.write_text('{"version": "old"}')
    with pytest.raises(SystemExit):
        record(monkeypatch, path, release)
    assert json.loads(path.read_text()) == {"version": "old"}


@pytest.fixture
def site(tmp_path, monkeypatch):
    pages = {"/": "page", "/api/health": '{"status": "UP"}'}
    requested = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            requested.append(self.path)
            allowed = self.path != "/api/stats" or self.headers["X-Demo-Token"] == "token"
            self.send_response(200 if self.path in pages and allowed else 503)
            self.end_headers()
            self.wfile.write(pages.get(self.path, "").encode())

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(check_release, "load_cluster", lambda: {"network": {"vip": f"127.0.0.1:{server.server_port}"}})
    monkeypatch.setattr("sys.argv", ["check_release.py", "--state-directory", str(tmp_path), "--attempts", "2", "--delay", "0"])
    monkeypatch.delenv("APP_RELEASE", raising=False)
    (tmp_path / "meowcrud.json").write_text('{"demo_token": "token"}')
    yield pages, requested, tmp_path
    server.shutdown()


def serve_release(pages, version):
    version = json.dumps({"version": version})
    pages.update({"/version.json": version, "/api/version": version, "/api/db-health": '{"status": "UP"}', "/api/stats": '{"categories": 3}'})


def test_images_from_the_template_need_no_database(site):
    pages, requested, _ = site
    check_release.main()
    assert requested == ["/", "/api/health"]


def test_a_check_without_the_database_passes_while_the_database_is_down(site, monkeypatch):
    pages, requested, state = site
    (state / "app-release.json").write_text(json.dumps(RELEASE))
    (state / "meowcrud.json").unlink()
    serve_release(pages, RELEASE["version"])
    del pages["/api/db-health"], pages["/api/stats"]
    monkeypatch.setattr("sys.argv", [*sys.argv, "--without-database"])
    check_release.main()
    assert requested == ["/", "/api/health", "/version.json", "/api/version"]


def test_recorded_release_is_checked_unless_another_one_is_selected(site, monkeypatch):
    pages, _, state = site
    (state / "app-release.json").write_text(json.dumps(RELEASE))
    serve_release(pages, RELEASE["version"])
    check_release.main()
    monkeypatch.setenv("APP_RELEASE", json.dumps({**RELEASE, "version": "d" * 40}))
    with pytest.raises(SystemExit):
        check_release.main()


@pytest.mark.parametrize("path, page", [
    ("/", ""), ("/api/health", '{"status": "DOWN"}'), ("/version.json", '{"version": "old"}'), ("/api/version", "not json"),
    ("/api/db-health", '{"status": "DOWN"}'), ("/api/stats", '{"categories": 0}')])
def test_any_unhealthy_answer_fails_the_check(site, capsys, path, page):
    pages, requested, state = site
    (state / "app-release.json").write_text(json.dumps(RELEASE))
    serve_release(pages, RELEASE["version"])
    pages[path] = page
    with pytest.raises(SystemExit):
        check_release.main()
    assert f"::error::Failed: {path}\n" in capsys.readouterr().out
    assert requested.count(path) == 2
