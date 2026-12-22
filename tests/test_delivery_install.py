"""The Hermes loader must find and register one provider across the hook upgrade."""
import ast
from hashlib import sha256
import os
from pathlib import Path
import runpy
from types import SimpleNamespace

import pytest

from nexsandglass.core import memory_provider
from nexsandglass_hermes import deploy, install, recovery
from tests.test_agent_recovery import previous
from tests.test_agent_setup import ROOT, host  # noqa: F401


@pytest.mark.parametrize("entry", ["hermes-plugin", "hermes-plugin-vector", "nexsandglass_hermes", "shim"])
@pytest.mark.parametrize("supports_hooks", [True, False])
def test_register_uses_same_provider_for_optional_hooks(tmp_path, monkeypatch, entry, supports_hooks):
    directory = Path(install.write_shim(str(tmp_path))[0]) if entry == "shim" else ROOT / entry
    file = directory / "__init__.py"
    # Hermes detects providers from a direct call in each entry's syntax tree.
    assert any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr == "register_memory_provider" for n in ast.walk(ast.parse(file.read_text())))
    events = []
    ctx = SimpleNamespace(register_memory_provider=lambda p: events.append(("provider", p)))
    provider = SimpleNamespace()
    if supports_hooks:
        provider.register_delivery_hooks = lambda c: events.append(("hooks", c))
    monkeypatch.setattr(memory_provider, "NexSandglassProvider", lambda: provider)
    runpy.run_path(str(file))["register"](ctx)
    assert events == ([("provider", provider), ("hooks", ctx)] if supports_hooks else [("provider", provider)])


def test_previous_shim_still_recognized_but_local_edits_are_protected(tmp_path):
    plugin = Path(install.write_shim(str(tmp_path))[0])
    entry = plugin / "__init__.py"
    old = install._LEGACY_SHIM.format(mark=install._SHIM_MARK, version="7.35.0")
    assert sha256(old.encode()).hexdigest() == "f38dca4b0dd4fb8e320db0a77f32b68e87272f15c6b51a2286803055ce72bd15"
    entry.write_text(old)
    (plugin / "plugin.yaml").write_text(install.PLUGIN_YAML.format(name="nyx", version="7.35.0"))
    assert deploy._plugin(plugin) == ("shim", "7.35.0")
    entry.write_text(old + "# local edits\n")
    with pytest.raises(deploy.Blocked, match="custom_plugin"):
        deploy._plugin(plugin)


@pytest.mark.skipif(os.name != "posix", reason="profile locking requires POSIX")
@pytest.mark.parametrize("variant", ["hermes-plugin", "hermes-plugin-vector"])
def test_upgrade_and_rollback_preserve_the_exact_pre_hook_entry(host, variant):
    home, _ = host
    plugin = previous(host, variant, version="7.34.0")
    entry = plugin / "__init__.py"
    old = entry.read_text().split("    provider = NexSandglassProvider()", 1)[0]
    entry.write_text(old + "    ctx.register_memory_provider(NexSandglassProvider())\n")
    before = recovery.fingerprint(home)
    upgrade = deploy.deploy(apply=True)
    assert upgrade["verified"] and "register_delivery_hooks" in entry.read_text()
    rollback = recovery.recover(rollback=upgrade["backup"], apply=True)
    assert rollback["verified"] and recovery.fingerprint(home) == before
