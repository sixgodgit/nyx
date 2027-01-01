"""Issue #51: exercise the wire headers and backfill against a local API."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading
import urllib.error
import urllib.request

import pytest

from nexsandglass.core import memid, semantic, settings
from nexsandglass.core.embedding_provider import get_embedding_provider
from nexsandglass.core.memory_provider import NexSandglassProvider
from nexsandglass.core.sandglass_paths import __version__
from nexsandglass.runtime import StoreContext


DEFAULT = f"nyx-memory/{__version__}"


@pytest.fixture
def endpoint(monkeypatch):
    for name in ("NYX_EMBED_PROVIDER", "EMBEDDING_USER_AGENT", "EMBEDDING_API_URL",
                 "NYX_EMBED", "NYX_EMBED_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("EMBEDDING_API_KEY", "synthetic")
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.headers, body))
            if self.headers.get("User-Agent", "").startswith("Python-urllib/"):
                self.send_error(403)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            rows = [{"index": n, "embedding": [1.0, n]} for n in range(len(body["input"]))]
            self.wfile.write(json.dumps({"data": rows[::-1]}).encode())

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


def test_default_backfills_on_endpoint_rejecting_urllib(endpoint, tmp_path):
    url, requests = endpoint
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(url, data=b'{"input":["control"]}', timeout=3)
    assert err.value.code == 403
    err.value.close()
    credentials = {"EMBEDDING_API_KEY": "synthetic"}
    with StoreContext(str(tmp_path), settings={"NYX_EMBED": "api", "EMBEDDING_API_URL": url},
                      credential_getter=credentials.get).bind():
        memid.allocate("First synthetic note", sender="user")
        memid.allocate("Second synthetic note", sender="user")
        assert semantic.index_pending() == 2
        assert semantic.index_pending() == 0
        assert semantic.stats()["pending"] == 0
        assert semantic.provider().encode(["one", "two"]) == [[1.0, 0], [1.0, 1]]
    memid.close_store_connections()
    assert len(requests) == 3
    for headers, body in requests[1:]:
        assert headers.get_all("User-Agent") == [DEFAULT]
        assert headers["Authorization"] == "Bearer synthetic"
        assert headers["Content-Type"] == "application/json"
        assert body["model"] == "text-embedding-3-small"


@contextmanager
def _profile(root, url, label):
    host = NexSandglassProvider()
    host._hermes_home = str(root)
    host.save_config({"semantic": "api", "embedding_api_url": url, "embedding_user_agent": label}, str(root))
    with settings.scope(host._profile_env):
        yield


def test_profile_switch_and_environment_override(endpoint, monkeypatch, tmp_path):
    url, requests = endpoint
    with _profile(tmp_path / "a", url, "Agent-A/1"):
        first = semantic.provider()
        first.encode(["a"])
        with _profile(tmp_path / "b", url, "Agent-B/2"):
            semantic.provider().encode(["b"])
        semantic.provider().encode(["a2"])
        monkeypatch.setenv("EMBEDDING_USER_AGENT", " Deployment/3 ")
        semantic.provider().encode(["env"])
        assert semantic.provider().name == first.name
    assert [h["User-Agent"] for h, _ in requests] == ["Agent-A/1", "Agent-B/2", "Agent-A/1", "Deployment/3"]


@pytest.mark.parametrize("value", ["", "   ", "ABC\r\nX-Test: bad", "a\tbad", "中文", "a" * 257])
def test_invalid_header_falls_back_to_product_name(endpoint, value):
    url, requests = endpoint
    with settings.scope({"EMBEDDING_API_URL": url, "EMBEDDING_USER_AGENT": value}):
        semantic.provider().encode(["test"])
    headers, _ = requests[0]
    assert headers.get_all("User-Agent") == [DEFAULT]
    assert "X-Test" not in headers


def test_legacy_httpx_client_uses_current_profile(endpoint):
    pytest.importorskip("httpx")
    url, requests = endpoint
    for ua in ("Agent-A/1", "Agent-B/2"):
        with settings.scope({"EMBEDDING_API_URL": url, "EMBEDDING_USER_AGENT": ua}):
            assert get_embedding_provider().encode(["test"]) == [[1.0, 0]]
    assert [h["User-Agent"] for h, _ in requests] == ["Agent-A/1", "Agent-B/2"]
