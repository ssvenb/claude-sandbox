"""Fixtures of these unit tests (tests/support/callers.py)."""
from support.callers import _here, _own_ports, _own_tokens, declared_ops, own_block, run_service, sandbox_home, services_home, stand_in  # noqa: F401
import json

import pytest

TOKEN_KINDS = {"app": {"env": "APP_AUTH", "fills": {"appId": "APP_ID", "privateKeyFile": "APP_KEY_FILE", "host": "APP_HOST"}},
               "cloud": {"env": "CLOUD_AUTH", "fills": {"serviceAccount": "CLOUD_ACCOUNT", "credentialFile": "CLOUD_CREDENTIAL_FILE"}}}
CLOUD = {"required": [], "optional": ["serviceAccount", "credentialFile"], "secrets": []}
SHIPPED = {  # what the tests of the settings' files and their precedence go by: a setting of each scope and each way to be filled
    "plugins/tokens": {"enabledBy": "settings", "authTypes": {"app": {"required": ["appId", "privateKeyFile"], "optional": ["host"], "secrets": []}, "cloud": CLOUD},
                       "settings": [{"key": "tokens", "scope": "role", "type": "list", "kinds": TOKEN_KINDS},
                                    {"key": "viewTokens", "scope": "group", "type": "list", "kinds": TOKEN_KINDS, "withoutRole": True}]},
    "plugins/checkout": {"settings": [{"key": "guard", "scope": "group", "type": "boolean"}, {"key": "author", "scope": "group", "type": "string"},
                                      {"key": "mail", "scope": "group", "type": "string"}, {"key": "base", "env": "BASE", "type": "string"}]},
    "plugins/forge": {"scope": "group", "settings": [{"key": "resolvesAs", "scope": "system", "type": "role"}]},
    "plugins/certs": {"scope": "system", "settings": [{"key": "dir", "env": "CERTS_DIR", "type": "path"}]},
    "plugins/hooks": {"settings": [{"key": "webhook", "type": "string"}]},
    "plugins/proxy": {"authTypes": {"api-key": {"required": ["key"], "optional": [], "secrets": ["key"]}}, "settings": [{"key": "routes", "type": "list"}]},
    "plugins/starts": {"scope": "role", "settings": [{"key": "roles", "type": "list", "items": {"type": "role"}}]},
    "plugins/tools": {"settings": [{"key": "sudo", "env": "TOOLS_SUDO", "type": "boolean"}]},
    "plugins/vm": {"authTypes": {"cloud": CLOUD}, "settings": [{"key": "auth", "env": "VM_AUTH", "type": "auth", "auth": "cloud", "fills": {"serviceAccount": "VM_ACCOUNT"}}]},
    "agents/one": {"takes": ["model", "effort"], "authTypes": {"one-token": {"required": ["token"], "optional": [], "secrets": ["token"]}},
                   "settings": [{"key": "env", "scope": "profile", "env": "ONE_ENV", "type": "map"}, {"key": "auth", "scope": "profile", "env": "ONE_AUTH", "type": "auth", "auth": "one-token"},
                                {"key": "mount", "scope": "system", "env": "ONE_MOUNT", "type": "boolean"}, {"key": "dir", "scope": "system", "env": "ONE_DIR", "type": "path"}]},
    "agents/two": {"settings": [{"key": "auth", "scope": "profile", "env": "TWO_AUTH", "type": "string"}]},
    "agents/three": {"takes": ["model"], "settings": [{"key": "url", "scope": "profile", "env": "THREE_URL", "type": "string"}]},
}


@pytest.fixture
def shipped(sb, monkeypatch):
    """The plugins and agents of SHIPPED in the checkout's place, the agent `one` that of a group that names none; `checkout` hands on its author (AUTHOR)."""
    from interfaces.driver.host import config
    for path, manifest in SHIPPED.items():
        (sb.tmp / "shipped" / path).mkdir(parents=True)
        (sb.tmp / "shipped" / path / f"{path.partition('/')[0][:-1]}.json").write_text(json.dumps(manifest))
    (sb.tmp / "shipped/plugins/checkout/plugin.py").write_text('def register(api):\n    api.on_start(lambda run: run.pass_value("AUTHOR", run.config(".author", "")))\n')
    sb.roots(sb.tmp / "shipped/plugins", sb.tmp / "shipped/agents")
    sb.env["AGENT"] = "one"
    monkeypatch.setattr(config, "default_agent", lambda: "one")
    return sb.tmp / "shipped"
