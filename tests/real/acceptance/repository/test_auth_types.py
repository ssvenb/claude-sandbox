"""Acceptance tests of REQUIREMENTS.md's Authentications › Authentication types (AUTH-16): the types the
sandbox provides, as its plugins and agents declare them in their manifests' `authTypes` (AUTH-12),
and the settings that name an entry of each (the manifests' settings of type `auth`, and the lists
of {kind, auth} entries declaring `kinds`)."""
import json

from support.harness import REPO

# AUTH-16's table: type → (required, optional, secrets).
TYPES = {
    "github-app": ({"appId", "privateKeyFile"}, {"host"}, set()),
    "gcp-service-account": (set(), {"serviceAccount", "project", "credentialFile"}, set()),
    "api-key": ({"key"}, set(), {"key"}),
    "oauth2-client": ({"tokenUrl", "clientId", "clientSecret"}, {"audience"}, {"clientSecret"}),
    "netbird-pat": ({"key"}, {"managementUrl"}, {"key"}),
    "netbird-setup-key": ({"key"}, {"managementUrl"}, {"key"}),
    "anyconnect-password": ({"username", "password"}, set(), {"password"}),
    "claude-token": ({"token"}, set(), {"token"}),
    "copilot-token": ({"token"}, set(), {"token"}),
}

# AUTH-16's "Named by": type → the settings (owner, top-level key) that name an entry of it.
NAMED_BY = {
    "github-app": {("token-auth", "tokens"), ("token-auth", "hostTokens")},
    "gcp-service-account": {("token-auth", "tokens"), ("token-auth", "hostTokens"), ("upstream-proxy", "routes"),
                            ("gcp-vm", "auth"), ("gcp-vm", "vmAuth")},
    "api-key": {("upstream-proxy", "routes"), ("deepseek", "auth")},
    "oauth2-client": {("upstream-proxy", "routes")},
    # A vpn service's auth (.plugins["vpn"].services): the list setting `services` takes them.
    "netbird-pat": {("vpn", "services")},
    "netbird-setup-key": {("vpn", "services")},
    "anyconnect-password": {("vpn", "services")},
    "claude-token": {("claude", "auth")},
    "copilot-token": {("copilot", "auth")},
}


def manifests():
    for path in [*sorted((REPO / "plugins").glob("*/plugin.json")), *sorted((REPO / "agents").glob("*/agent.json"))]:
        yield path.parent.name, json.loads(path.read_text())


def taken(setting) -> set:
    """The authentication types a setting, or anything within it, takes."""
    found = set()
    if isinstance(setting, dict):
        if setting.get("type") == "auth":
            kinds = setting.get("auth")
            found |= {kinds} if isinstance(kinds, str) else set(kinds or [])
        if isinstance(setting.get("kinds"), dict):
            found |= set(setting["kinds"])
        for v in setting.values():
            found |= taken(v)
    elif isinstance(setting, list):
        for v in setting:
            found |= taken(v)
    return found


def test_AUTH_16_each_type_is_declared_with_the_tables_fields_by_every_plugin_or_agent_declaring_it():
    """AUTH-16: each of them declares its own types so (AGT-97: claude; AGT-98: copilot; AGT-99: deepseek; TOK-75: token-auth; UPX-42: upstream-proxy; VM-128: gcp-vm; VPN-08: vpn), and one that two declare is the same with both."""
    declared = {}
    for owner, manifest in manifests():
        for kind, spec in (manifest.get("authTypes") or {}).items():
            got = (set(spec.get("required") or []), set(spec.get("optional") or []), set(spec.get("secrets") or []))
            declared.setdefault(kind, {})[owner] = got
    for kind, fields in TYPES.items():
        assert kind in declared, f"no plugin or agent declares {kind}"
        for owner, got in declared[kind].items():
            assert got == fields, f"{owner} declares {kind} as {got}, AUTH-16 says {fields}"


def test_AUTH_16_each_type_is_named_by_the_settings_the_table_says():
    """AUTH-16: each of them declares its own types so (AGT-97: claude; AGT-98: copilot; AGT-99: deepseek; TOK-75: token-auth; UPX-42: upstream-proxy; VM-128: gcp-vm; VPN-08: vpn), and the settings that name an entry of one are these alone."""
    named = {}
    for owner, manifest in manifests():
        for setting in manifest.get("settings") or []:
            for kind in taken(setting):
                named.setdefault(kind, set()).add((owner, setting.get("key")))
    for kind, settings in NAMED_BY.items():
        assert named.get(kind, set()) == settings, f"{kind} is named by {named.get(kind)}, AUTH-16 says {settings}"
