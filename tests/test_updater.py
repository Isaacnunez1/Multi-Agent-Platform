"""In-app updates, offline: a fake GitHub release served locally."""

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from desktop import updater as up

INSTALLER = b"MZ" + b"fake installer" * 1000


@pytest.fixture
def release(monkeypatch, tmp_path):
    files = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = files.get(self.path)
            self.send_response(200 if body is not None else 404)
            self.end_headers()
            self.wfile.write(body or b"")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def publish(tag, data=INSTALLER, digest=None):
        files["/setup.exe"] = data
        files["/latest"] = json.dumps({"tag_name": tag, "html_url": base, "body": "notes", "assets": [
            {"name": f"QoreBit-Setup-{tag[1:]}.exe", "size": len(data), "browser_download_url": base + "/setup.exe",
             "digest": "sha256:" + (digest or hashlib.sha256(data).hexdigest())}]}).encode()

    monkeypatch.setenv("QOREBIT_UPDATE_URL", base + "/latest")
    (tmp_path / "VERSION").write_text("0.1.4\n")
    monkeypatch.setattr(up, "ROOT", tmp_path)
    yield publish
    server.shutdown()


def test_versions_compare_as_numbers():
    assert up.parse("v0.1.10") > up.parse("0.1.9") > up.parse("0.1")


def test_finds_and_downloads_a_newer_version(release):
    release("v0.1.12")
    got = []
    u = up.Updater(got.append)
    info = u.check()
    assert info["current"] == "0.1.4" and info["latest"] == "0.1.12" and info["available"]
    u._install()                                     # the download + checks (running it is Windows-only)
    assert u.snapshot()["state"] == "installing" and got[0].read_bytes() == INSTALLER


def test_same_version_is_not_an_update(release):
    release("v0.1.4")
    assert not up.Updater().check()["available"]


def test_tampered_download_is_refused(release):
    release("v0.2.0", digest="0" * 64)
    got = []
    u = up.Updater(got.append)
    u.check()
    u._install()
    assert u.snapshot()["state"] == "error" and "checksum" in u.snapshot()["error"] and not got


def test_running_from_source_never_updates(monkeypatch, tmp_path):
    monkeypatch.setattr(up, "ROOT", tmp_path)        # no VERSION file
    info = up.Updater().check()
    assert not info["available"] and "source" in info["error"]
