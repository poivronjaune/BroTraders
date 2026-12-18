"""M0-T6: the web server serves the client, and nothing else."""

import importlib.util
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "web"


def load_serve():
    spec = importlib.util.spec_from_file_location("bro_web_serve", WEB / "serve.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


serve = load_serve()


@pytest.fixture
def base():
    server = serve.make_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def get(url):
    return urllib.request.urlopen(url, timeout=5)


def test_listens_on_this_computer_only():
    server = serve.make_server(0)
    try:
        assert server.server_address[0] == "127.0.0.1"
    finally:
        server.server_close()


def test_the_page_is_served_at_the_root(base):
    response = get(base + "/")
    assert response.status == 200
    html = response.read()
    assert b"<title>Bro Traders</title>" in html
    assert b">Account</h2>" in html


@pytest.mark.parametrize(
    "path, kind",
    [
        ("/", "text/html"),
        ("/setup.html", "text/html"),
        ("/favicon.ico", "image/x-icon"),
        ("/css/style.css", "text/css"),
        ("/js/setup.js", "text/javascript"),
        ("/js/account.js", "text/javascript"),
        ("/js/api.js", "text/javascript"),
        ("/config.js", "text/javascript"),
        ("/js/fields.json", "application/json"),
    ],
)
def test_file_types_do_not_depend_on_the_registry(base, path, kind):
    assert get(base + path).headers["Content-Type"].startswith(kind)


def test_security_headers(base):
    headers = get(base + "/").headers
    assert headers["Cache-Control"] == "no-store"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert "default-src 'self'" in headers["Content-Security-Policy"]
    assert "ws://127.0.0.1:* ws://localhost:*" in headers["Content-Security-Policy"]


@pytest.mark.parametrize(
    "path", ["/serve.py", "/README.md", "/js/", "/css/", "/nothing.html", "/../README.md",
             "/%2e%2e/README.md", "/..%2fREADME.md"]
)
def test_other_files_are_not_served(base, path):
    with pytest.raises(urllib.error.HTTPError) as error:
        get(base + path)
    assert error.value.code == 404


def test_only_reading_is_allowed(base):
    request = urllib.request.Request(base + "/", data=b"x", method="POST")
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(request, timeout=5)
    assert error.value.code in (404, 501)


def test_address_reuse_is_off_on_windows():
    assert bool(serve.Server.allow_reuse_address) == (sys.platform != "win32")


def test_a_used_port_is_reported(capsys, monkeypatch):
    def started(self, *args, **kwargs):
        pytest.fail("a second server started on a port already in use")

    # Without this, a failure would wait for requests forever.
    monkeypatch.setattr(serve.Server, "serve_forever", started)
    server = serve.make_server(0)
    try:
        assert serve.main(["--port", str(server.server_port)]) == 1
        assert "Cannot start the web server" in capsys.readouterr().err
    finally:
        server.server_close()
