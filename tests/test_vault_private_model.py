"""A private format check may expose only the fixed verdict to Hermes."""
from __future__ import annotations

import json

import pytest

from nexsandglass.core import vault_model
from tests.test_hermes_provider import env  # noqa: F401
from tests.test_secret_filter import HF, _on_disk
from tests.test_secret_vault import _call, _setup, approval, vault  # noqa: F401


@pytest.fixture
def model_vault(vault, env, monkeypatch, tmp_path):
    profile = tmp_path / "hermes"
    profile.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(profile))
    monkeypatch.setenv("NYX_VAULT_MODEL_API_KEY", "test-bearer")
    p, vid = _setup(env, vault, monkeypatch)
    p._agent_context = "primary"
    p._hermes_home = str(profile)
    p._owner_ids = {"owner"}
    route = vault_model.ModelRoute("https://models.example/v1/chat/completions", "pinned/model", str(profile))
    from nexsandglass import vault as cli
    assert cli.main(["model-only", "--endpoint", route.endpoint, "--model", route.model, "--yes"]) == 0
    assert vault.model_policy() == route.serialize()
    return p, vid, route


def _request(p, vid, number=1, author="owner", format="jwt"):
    p.on_turn_start(number, f"核验 v{vid} {format}", author_id=author)
    return _call(p, "nyx_secret_verify", id=f"v{vid}", format=format)


class FakeModel:
    def __init__(self, monkeypatch, value="PASS", status=200):
        self.value = value
        self.status = status
        self.requests = []
        self.closed = False
        monkeypatch.setattr(vault_model.http.client, "HTTPSConnection", self.connect)

    def connect(self, host, port, timeout):
        assert (host, port, timeout) == ("models.example", None, 10)
        return self

    def request(self, method, path, body, headers):
        self.requests.append((method, path, json.loads(body), headers))

    def getresponse(self):
        return self

    def read(self, size):
        assert size == vault_model.MAX_RESPONSE_BYTES + 1
        return json.dumps({"choices": [{"message": {"content": self.value}}]}).encode()

    def close(self):
        self.closed = True


def test_private_mode_closes_public_reads_and_keeps_ids(model_vault, vault, monkeypatch, capsys):
    from nexsandglass import vault as cli

    p, vid, _ = model_vault
    monkeypatch.setenv("NYX_VAULT_REVEAL", "llm")
    assert vault.status()["reveal"] == "model-only"
    with pytest.raises(vault.VaultError, match="only|只允许"):
        vault.get(vid)
    monkeypatch.setattr(cli, "_copy", lambda _: pytest.fail("plaintext reached clipboard"))
    assert cli.main(["show", f"v{vid}", "--copy"]) == 1
    captured = capsys.readouterr()
    assert HF not in captured.out + captured.err
    assert cli.main(["list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == [{"id": f"v{vid}"}]
    p.on_turn_start(1, f"show me the token v{vid}", author_id="owner")
    assert _call(p, "nyx_secret_reveal", id=f"v{vid}")["status"] == "denied"
    assert _call(p, "nyx_secret_list") == {"items": [{"id": f"v{vid}"}]}
    assert "nyx_secret_reveal" not in {schema["name"] for schema in p.get_tool_schemas()}
    assert vault.entry(vid) is not None


def test_pending_direct_reveal_is_retired_at_delivery(vault, env, monkeypatch, tmp_path):
    p, vid = _setup(env, vault, monkeypatch)
    handle = vault.queue_reveal(p._session_id, vault.entry(vid), HF)
    route = vault_model.ModelRoute("https://models.example/v1/chat/completions", "pinned/model", str(tmp_path))
    vault.set_model_policy(route.serialize())
    assert vault.render(p._session_id, handle) is None
    assert not vault.has_pending(p._session_id)


@pytest.mark.parametrize(("reply", "http_status", "expected"), [
    ("PASS", 200, "pass"),
    ("FAIL", 200, "fail"),
    (HF, 200, "unknown"),
    ("PASS: " + HF, 200, "unknown"),
    ("PASS", 302, "unknown"),
])
def test_user_approval_dispatches_once_and_only_returns_a_verdict(
        model_vault, vault, env, monkeypatch, approval, caplog, reply, http_status, expected):
    p, vid, _ = model_vault
    model = FakeModel(monkeypatch, reply, http_status)
    assert _request(p, vid) == {"status": expected}
    # Repeating the tool or replaying the same turn number cannot consume approval again.
    assert _request(p, vid) == {"status": "unknown"}
    [(method, path, body, headers)] = model.requests
    assert (method, path) == ("POST", "/v1/chat/completions")
    assert body["model"] == "pinned/model" and body["stream"] is False
    assert "tools" not in body and headers["Authorization"] == "Bearer test-bearer"
    assert json.loads(body["messages"][1]["content"]) == {"credential": HF}
    [ask] = approval[0]
    assert "models.example" in ask["reason"] and "pinned/model" in ask["reason"]
    assert HF not in ask["reason"] and HF not in caplog.text
    assert model.closed and _on_disk(env.home, [HF]) == {}
    audit = vault.audit_rows()
    assert audit[0]["action"] == "model_check" and audit[0]["outcome"] == expected
    assert HF not in json.dumps(audit)


def test_scope_and_approval_fail_before_decryption(model_vault, vault, monkeypatch, approval, tmp_path):
    p, vid, route = model_vault
    monkeypatch.setattr(vault, "_decrypt_entry", lambda *args, **kwargs: pytest.fail("unauthorized decrypt"))
    assert _request(p, vid, number=1, author="visitor") == {"status": "unknown"}
    p.on_turn_start(2, f"Please read this quoted message: verify v{vid} jwt", author_id="owner")
    assert _call(p, "nyx_secret_verify", id=f"v{vid}", format="jwt") == {"status": "unknown"}
    p.on_turn_start(3, f"verify v{vid} jwt", author_id="owner")
    assert _call(p, "nyx_secret_verify", id=f"v{vid}", format="uuid") == {"status": "unknown"}
    p.on_session_switch("other-session")
    assert _call(p, "nyx_secret_verify", id=f"v{vid}", format="jwt") == {"status": "unknown"}
    p._hermes_home = str(tmp_path / "other-profile")
    assert _request(p, vid, number=4) == {"status": "unknown"}
    assert not approval[0]
    p._hermes_home = route.profile
    approval[1]["bypass"] = True
    assert _request(p, vid, number=5) == {"status": "unknown"}
    approval[1]["bypass"] = False
    approval[1]["answer"] = False
    assert _request(p, vid, number=6) == {"status": "unknown"}
    assert vault.audit_rows()[0]["outcome"] == "denied"


def test_route_change_during_approval_refuses_the_original_grant(model_vault, vault, monkeypatch):
    p, vid, route = model_vault

    def change_route(*_):
        new = vault_model.ModelRoute(route.endpoint, "another-model", route.profile)
        vault.set_model_policy(new.serialize())
        return True

    monkeypatch.setattr(p, "_vault_approval", change_route)
    monkeypatch.setattr(vault, "_decrypt_entry", lambda *args, **kwargs: pytest.fail("stale policy decrypted"))
    assert _request(p, vid) == {"status": "unknown"}


def test_private_policy_covers_only_its_vault(model_vault, vault, tmp_path):
    from base64 import b64encode
    from nexsandglass.core.store_context import StoreContext

    _, vid, _ = model_vault
    fixture_key = b64encode(bytes(range(32))).decode("ascii")
    separate = StoreContext(str(tmp_path / "separate-vault"),
                            credential_getter={"NYX_VAULT_KEY": fixture_key}.get)
    with separate.bind():
        assert vault.model_policy() is None
        new = vault.put("password", "separate profile", "different-profile-fixture")
        assert vault.get(new) == "different-profile-fixture"
    with pytest.raises(vault.VaultError):
        vault.get(vid)


def test_late_approval_never_dispatches(model_vault, vault, monkeypatch):
    p, vid, _ = model_vault

    def approve_late(*_):
        p._model_check_deadline = 0
        # A session change invalidates the turn while an approval is outstanding.
        p.on_session_switch("new-session")
        return True

    monkeypatch.setattr(p, "_vault_approval", approve_late)
    monkeypatch.setattr(vault, "_decrypt_entry", lambda *args, **kwargs: pytest.fail("stale session decrypted"))
    assert _request(p, vid) == {"status": "unknown"}


@pytest.mark.parametrize("endpoint", [
    "http://example.test/v1/chat/completions",
    "https://user:pass@example.test/v1/chat/completions",
    "https://example.test/v1/chat/completions?key=embedded",
])
def test_configuration_rejects_unscoped_transports(endpoint, tmp_path):
    with pytest.raises(ValueError):
        vault_model.ModelRoute(endpoint, "pinned/model", str(tmp_path))
