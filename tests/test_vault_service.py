"""Private service invariants. All entries use synthetic values in a temporary store."""
from contextlib import closing
import json
import os
from pathlib import Path
import socket
import sys
import uuid

import pytest

from nexsandglass import vault as cli
from nexsandglass.core import secret_vault as vault, vault_client as client, vault_custody as service
from nexsandglass.core import vault_model
from nexsandglass.core.store_context import StoreContext
from tests.test_hermes_provider import env  # noqa: F401
from tests.test_secret_filter import HF
from tests.test_secret_vault import _call, approval  # noqa: F401
from tests.test_vault_private_model import FakeModel, _request

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux peer credentials")
CLIENT, OPERATOR = 41001, 41002


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    pytest.importorskip("cryptography")
    for name in ("NYX_VAULT_SERVICE", "NYX_VAULT_KEY", "NYX_VAULT_BACKEND", "NYX_VAULT_MODEL_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NYX_VAULT", "on")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(os, "geteuid", lambda: 41000)
    root = tmp_path / "state"
    root.mkdir(mode=0o700)
    import base64
    key = base64.b64encode(os.urandom(32)).decode()
    store = StoreContext(str(root), credential_getter={"NYX_VAULT_KEY": key}.get)
    route = vault_model.ModelRoute("https://models.example/v1/chat/completions", "model", str(tmp_path / "profile"))
    monkeypatch.setenv("HERMES_HOME", route.profile)
    with store.bind():
        vid = vault.put("token", "test", HF)
        vault.set_model_policy(route.serialize())
        with closing(vault._open()) as c:
            ct = c.execute("SELECT nonce,ct FROM secrets WHERE id=?", (vid,)).fetchone()
        broker = service.Custody(CLIENT, OPERATOR, str(tmp_path / "client"), route, "test-bearer")
        with closing(vault._open()) as c:
            assert c.execute("SELECT nonce,ct FROM secrets WHERE id=?", (vid,)).fetchone() == ct
        yield broker


def call(b, op, **args):
    return b.dispatch(CLIENT, dict(op=op, store=b.store, profile=b.route.profile, **args))


def operator(b, op, **args):
    return b.dispatch(OPERATOR, dict(op=op, **args))


def begin(b):
    return call(b, "begin", vid=1, fmt="jwt", policy=b.policy)


@pytest.mark.parametrize("op", ["read", "show", "get", "delete", "approve", "hold", "destroy", "restore",
                                 "pending", "audit", "rekey", "held"])
def test_client_cannot_manage_or_reveal(isolated, op, monkeypatch):
    b = isolated
    monkeypatch.setattr(vault, "_decrypt_entry", lambda *a, **k: pytest.fail("unexpected decrypt"))
    with pytest.raises(service.Denied):
        call(b, op, vid=1, uid=OPERATOR)
    assert call(b, "list") == {"ids": [1]}


def test_wrong_profile_peer_route_and_setup(isolated, monkeypatch):
    b = isolated
    monkeypatch.setattr(vault, "_decrypt_entry", lambda *a, **k: pytest.fail("unexpected decrypt"))
    assert call(b, "doctor")["policy"] == b.policy
    for uid, store, profile in [(CLIENT, "/other", b.route.profile), (CLIENT, b.store, "/other"),
                                (0, b.store, b.route.profile), (41003, b.store, b.route.profile)]:
        with pytest.raises(service.Denied):
            b.dispatch(uid, dict(op="list", store=store, profile=profile))
    with pytest.raises(service.Denied):
        call(b, "begin", policy="changed", fmt="jwt", vid=1)
    for uid in (0, CLIENT, 41000, 65534):
        with pytest.raises(service.Denied):
            service.Custody(CLIENT, uid, b.store, b.route, "test")
    with pytest.raises(vault.VaultError):
        vault.set_model_policy(b.policy)
    with pytest.raises(vault.VaultError):
        vault.delete([1])


def test_quarantine_survives_restart_no_auto_delete(isolated, monkeypatch):
    b = isolated
    model = FakeModel(monkeypatch)
    pending = begin(b)
    operator(b, "approve", receipt=pending["receipt"])
    hold = operator(b, "hold", vid=1)
    with pytest.raises(service.Denied):
        call(b, "finish", capability=pending["capability"])
    assert call(b, "list") == {"ids": []}
    assert vault_model.check(1, "jwt", b.policy, b.api_key) == "unknown"
    assert not model.requests
    with pytest.raises(service.Denied):
        call(b, "put", kind="token", value=HF)
    with pytest.raises(service.Denied):
        begin(b)
    with pytest.raises(service.Denied):
        operator(b, "destroy", vid=1, receipt=hold["receipt"])
    b = service.Custody(CLIENT, OPERATOR, b.store, b.route, b.api_key)
    assert operator(b, "held")["held"] == [(1, hold["deadline"], hold["receipt"])]
    monkeypatch.setattr(service.time, "time", lambda: hold["deadline"] + 1)
    assert vault.entry(1) is not None
    operator(b, "restore", vid=1, receipt=hold["receipt"])
    assert call(b, "list") == {"ids": [1]}
    assert call(b, "put", kind="token", value=HF) == {"id": 1}
    again = operator(b, "hold", vid=1)
    monkeypatch.setattr(service.time, "time", lambda: again["deadline"] + 1)
    with pytest.raises(service.Denied):
        operator(b, "destroy", vid=1, receipt=hold["receipt"])
    assert operator(b, "destroy", vid=1, receipt=again["receipt"]) == {"deleted": True, "compacted": True}
    assert vault.entry(1) is None
    assert call(b, "put", kind="token", value=HF) == {"id": 2}


def test_cannot_replay_or_finish_without_both_approvals(isolated, monkeypatch):
    b = isolated
    model = FakeModel(monkeypatch)
    t = begin(b)
    assert call(b, "finish", capability=t["capability"])["status"] == "unknown"
    t = begin(b)
    assert t["capability"] not in json.dumps(operator(b, "pending"))
    with pytest.raises(service.Denied):
        operator(b, "approve", receipt="unrelated")
    operator(b, "approve", receipt=t["receipt"])
    with pytest.raises(service.Denied):
        call(b, "finish", capability="invalid")
    assert not model.requests
    assert call(b, "finish", capability=t["capability"]) == {"status": "pass"}
    with pytest.raises(service.Denied):
        call(b, "finish", capability=t["capability"])
    assert len(model.requests) == 1
    assert HF not in json.dumps(operator(b, "audit"))
    t = begin(b)
    operator(b, "approve", receipt=t["receipt"])
    monkeypatch.setattr(service.time, "monotonic", lambda: 10**12)
    with pytest.raises(service.Denied):
        call(b, "finish", capability=t["capability"])
    assert len(model.requests) == 1


def test_host_service_path(env, isolated, monkeypatch, capsys, approval):
    from nexsandglass.core.memory_provider import NexSandglassProvider
    from nexsandglass.core.store_context import current
    b = isolated
    daemon_store = current()
    model = FakeModel(monkeypatch, HF)
    p = NexSandglassProvider()
    p._session_id = "s"
    p._agent_context = "primary"
    p._hermes_home = b.route.profile
    p._owner_ids = {"owner"}
    p._store_context = StoreContext(b.store, profile_id=b.route.profile)
    monkeypatch.setenv("NYX_VAULT_SERVICE", "41000:test")
    def rpc(target, op, **fields):
        assert target == "41000:test"
        with monkeypatch.context() as m, daemon_store.bind():
            m.delenv("NYX_VAULT_SERVICE")
            return b.dispatch(CLIENT, dict(op=op, **fields))
    monkeypatch.setattr(client, "rpc", rpc)
    def grant(tool, reason):
        assert b.pending.receipt in reason and b.pending.capability not in reason
        with monkeypatch.context() as m, daemon_store.bind():
            m.delenv("NYX_VAULT_SERVICE")
            operator(b, "approve", receipt=b.pending.receipt)
        return True
    with p._store_context.bind():
        assert cli.main(["doctor"]) == 0
        assert cli.main(["delete", "v1", "--yes"]) == 1
        assert cli.main(["show", "v1"]) == 1
        assert _call(p, "nyx_secret_list") == {"items": [{"id": "v1"}]}
        assert _request(p, 1, 1, "visitor") == {"status": "unknown"}
        approval[1]["answer"] = False
        assert _request(p, 1, 2) == {"status": "unknown"}
        assert not model.requests and b.pending is None
        monkeypatch.setattr(p, "_vault_approval", grant)
        assert _request(p, 1, 3) == {"status": "unknown"}
        model.value = "PASS"
        assert _request(p, 1, 4) == {"status": "pass"}
        assert len(model.requests) == 2
        assert HF not in capsys.readouterr().out
        assert not Path(vault.db_path()).exists()


def test_no_local_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("NYX_VAULT_SERVICE", "")
    monkeypatch.setenv("NYX_VAULT", "on")
    with StoreContext(str(tmp_path), profile_id="/profile").bind():
        assert not vault.enabled()
        assert vault.put("token", "", HF) is None
        assert vault.model_policy() is not None
        assert cli.main(["doctor"]) == 1
        assert cli.main(["list"]) == 1
        assert not Path(vault.db_path()).exists()


def test_files_must_be_private_and_separate(tmp_path):
    root, keys = tmp_path / "state", tmp_path / "keys"
    for path in (root, keys):
        path.mkdir(mode=0o700)
    db = root / vault.DB_NAME
    key = keys / "key"
    key.write_text("A" * 43 + "=")
    db.touch(mode=0o600)
    key.chmod(0o644)
    with pytest.raises(service.Denied):
        service.service_store(root, key)
    key.chmod(0o600)
    service.service_store(root, key)
    (keys / "link").symlink_to(key)
    with pytest.raises(service.Denied):
        service.service_store(root, keys / "link")
    root.chmod(0o755)
    with pytest.raises(service.Denied):
        service.service_store(root, key)


def test_wrong_service_uid_receives_no_payload():
    name = uuid.uuid4().hex
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        listener.bind(client.address(name))
        listener.listen(1)
        with pytest.raises(client.Unavailable):
            client.rpc(f"{os.geteuid()+1}:{name}", "put", value=HF)
        conn, _ = listener.accept()
        with conn:
            assert client.peer(conn) == os.geteuid()
            assert conn.recv(100) == b""


def test_rate_limit_and_recovery(isolated, monkeypatch):
    b = isolated
    for _ in range(30):
        assert call(b, "put", kind="token", value=HF)["id"] == 1
    with pytest.raises(service.Denied):
        call(b, "put", kind="token", value=HF)
    assert HF not in json.dumps(operator(b, "audit"))
    monkeypatch.setattr(service.time, "monotonic", lambda: 10**12)
    assert call(b, "put", kind="token", value=HF)["id"] == 1


def test_audit_failure_rolls_back_destroy(isolated, monkeypatch):
    b = isolated
    hold = operator(b, "hold", vid=1)
    monkeypatch.setattr(service.time, "time", lambda: hold["deadline"] + 1)
    def unavailable(*args):
        raise OSError()
    monkeypatch.setattr(service, "record", unavailable)
    with pytest.raises(OSError):
        operator(b, "destroy", vid=1, receipt=hold["receipt"])
    assert operator(b, "held")["held"] == [(1, hold["deadline"], hold["receipt"])]
    assert vault.entry(1) is not None


def test_local_conflicting_key_or_database(monkeypatch, tmp_path):
    monkeypatch.setenv("NYX_VAULT_SERVICE", "3001:example")
    monkeypatch.setenv("NYX_VAULT", "on")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(client, "rpc", lambda *a, **k: pytest.fail("unsafe request"))
    with StoreContext(str(tmp_path), profile_id="/profile").bind():
        with monkeypatch.context() as m:
            m.setenv("NYX_VAULT_KEY", "synthetic")
            with pytest.raises(client.Unavailable):
                client.request("doctor")
        Path(vault.db_path()).touch()
        with pytest.raises(client.Unavailable):
            client.request("doctor")


def test_service_import_aborts_before_source_rewrite_and_retries(env, monkeypatch):
    from nexsandglass.core import secret_scrub, memid
    from tests.test_secret_filter import _seed_before_upgrade
    _seed_before_upgrade(env, monkeypatch)
    monkeypatch.setenv("NYX_VAULT", "on")
    monkeypatch.setenv("NYX_VAULT_SERVICE", "31001:test")
    journal = Path(memid._journal_path())
    before = journal.read_bytes()
    ids = {}
    def service_request(op, **fields):
        if op == "doctor":
            return {}
        assert op == "put"
        value = fields["value"]
        if len(ids) == 1 and value not in ids and fail:
            raise client.Unavailable()
        return {"id": ids.setdefault(value, len(ids) + 1)}
    monkeypatch.setattr(client, "request", service_request)
    fail = True
    with pytest.raises(RuntimeError, match="原始记录未改写"):
        secret_scrub.run(apply=True, to_vault=True)
    assert journal.read_bytes() == before and len(ids) == 1
    fail = False
    result = secret_scrub.run(apply=True, to_vault=True)
    assert result["to_vault"] >= 3 and memid.verify()["ok"]
    assert f"#v{ids[HF]}]" in journal.read_text()
    assert HF not in journal.read_text()


def test_service_keeps_filter_on_and_removes_suffix_even_offline(monkeypatch):
    from nexsandglass.core import secret_filter
    monkeypatch.setenv("NYX_VAULT_BACKEND", "service")
    monkeypatch.setenv("NYX_SECRET_FILTER", "off")
    assert secret_filter.level() == "on"
    masked = secret_filter.scrub(HF, vault=lambda *_: 3).text
    assert HF[-4:] not in masked and "#v3]" in masked
    assert HF[-4:] not in secret_filter.clean(HF)
