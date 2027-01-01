"""Optional embedding API relay headers (HTTP-Referer and X-Title)."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading

import pytest

from nexsandglass.core import semantic, settings
from nexsandglass.core.embedding_provider import get_embedding_provider
from nexsandglass.core.memory_provider import NexSandglassProvider


@pytest.fixture
def endpoint(monkeypatch):
    for name in ("NYX_EMBED_PROVIDER", "EMBEDDING_USER_AGENT", "EMBEDDING_API_HEADERS",
                 "EMBEDDING_API_URL", "NYX_EMBED", "NYX_EMBED_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("EMBEDDING_API_KEY", "synthetic")
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.headers, body))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            rows = [{"index": n, "embedding": [1.0, n]} for n in range(len(body["input"]))]
            self.wfile.write(json.dumps({"data": rows}).encode())

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/embeddings", requests
        finally:
            server.shutdown()
            worker.join()
            semantic.set_provider(None)


def test_relay_headers_sent_and_restricted_to_allowlist(endpoint):
    url, requests = endpoint
    raw = json.dumps({
        "http-referer": "https://app.example.com",
        "x-title": "Nyx Relay",
        "X-Custom": "ignored",
        "Authorization": "Bearer evil",
        "User-Agent": "EvilAgent/1",
    })
    with settings.scope({"NYX_EMBED": "api", "EMBEDDING_API_URL": url, "EMBEDDING_API_HEADERS": raw}):
        assert semantic.provider().encode(["hello"]) == [[1.0, 0]]

    headers, _ = requests[0]
    assert headers["HTTP-Referer"] == "https://app.example.com"
    assert headers["X-Title"] == "Nyx Relay"
    assert "X-Custom" not in headers
    assert headers["Authorization"] == "Bearer synthetic"
    assert headers["User-Agent"] != "EvilAgent/1"


def test_invalid_relay_header_value_is_skipped_without_failing_request(endpoint):
    url, requests = endpoint
    raw = json.dumps({
        "HTTP-Referer": "https://app.example.com",
        "X-Title": "夜神",
    }, ensure_ascii=False)
    with settings.scope({"NYX_EMBED": "api", "EMBEDDING_API_URL": url, "EMBEDDING_API_HEADERS": raw}):
        assert semantic.provider().encode(["hello"]) == [[1.0, 0]]

    headers, _ = requests[0]
    assert headers["HTTP-Referer"] == "https://app.example.com"
    assert "X-Title" not in headers


@pytest.mark.parametrize("bad", ["", "not-json", "[]", json.dumps({"X-Title": "a\r\nX-Inject: 1"}), json.dumps({"X-Title": "a" * 257})])
def test_malformed_or_unsafe_relay_headers_ignored(endpoint, bad):
    url, requests = endpoint
    with settings.scope({"NYX_EMBED": "api", "EMBEDDING_API_URL": url, "EMBEDDING_API_HEADERS": bad}):
        assert semantic.provider().encode(["hello"]) == [[1.0, 0]]

    headers, _ = requests[0]
    assert "HTTP-Referer" not in headers
    assert "X-Title" not in headers
    assert "X-Inject" not in headers


def test_save_and_reload_persists_embedding_api_headers(endpoint, tmp_path):
    url, requests = endpoint
    home = tmp_path / "hermes-home"
    raw = json.dumps({"HTTP-Referer": "https://saved.example.com", "X-Title": "SavedRelay"})

    writer = NexSandglassProvider()
    writer._hermes_home = str(home)
    writer.save_config({
        "semantic": "api",
        "embedding_api_url": url,
        "embedding_api_headers": raw,
    }, str(home))

    reloaded = NexSandglassProvider()
    reloaded._hermes_home = str(home)
    reloaded._load_settings()

    with settings.scope(reloaded._profile_env):
        assert semantic.provider().encode(["hello"]) == [[1.0, 0]]

    headers, _ = requests[0]
    assert headers["HTTP-Referer"] == "https://saved.example.com"
    assert headers["X-Title"] == "SavedRelay"


def test_legacy_httpx_client_sends_relay_headers(endpoint):
    pytest.importorskip("httpx")
    url, requests = endpoint
    raw = json.dumps({"HTTP-Referer": "https://httpx.example.com", "X-Title": "夜神"}, ensure_ascii=False)
    with settings.scope({"EMBEDDING_API_URL": url, "EMBEDDING_API_HEADERS": raw}):
        assert get_embedding_provider().encode(["hello"]) == [[1.0, 0]]

    headers, _ = requests[0]
    assert headers["HTTP-Referer"] == "https://httpx.example.com"
    assert "X-Title" not in headers
