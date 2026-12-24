"""Acceptance tests of REQUIREMENTS.md's Authentications › The authentication file, › Authentication
types and › Authentication settings, and SECURITY.md's Authentications (AUTH-05): a run, as a
session starts it (the driver interface's run of a checkout), and the project's view, as the polling
service composes it.

Each test runs a copy of this checkout with plugins of its own beside the shipped ones (the sandbox
runs plugin code only from the checkout it runs from: SEC-28). The settings directory is the test's
own (`SANDBOX_SETTINGS_DIR`, where the run's other files are too); `~/.config/claude-sandbox`, the
default one, is a link to it, so that only the tests of where the file is read from (AUTH-01,
AUTH-02, AUTH-24) depend on the variable. A plugin of the test's records the environment of its host
stage (`.seen`), so what an authentication setting filled is read there, with what the files it names hold (HELD) and the entries of the
authentication file it is handed (ENTRIES): both are at paths of the run's plan (USR-03), which is gone once the run is over."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from support.harness import REPO, FakeDocker
from support.plugins import view_env, view_of

from acceptance.services import ENVIRONMENT
from interfaces.driver.host import views

BASE = {"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}}
TOK = {"tok": {"type": "claude-token", "token": "t"}}

# What a run reads of its checkout; the copy's .venv is this one's.
PARTS = ("src", "plugins", "agents", "drivers/cli", "Dockerfile", ".dockerignore", "pyproject.toml", "uv.lock")
IGNORE = shutil.ignore_patterns("__pycache__", "tests", "node_modules", ".venv", "dist")

# A plugin's host stage writing its environment to $LOG (a JSON line per stage), and its view's
# source saying the same as a note.
RECORDER = '''
import json, os

def register(api):
    api.on_start(start)
    api.source("seen", 60, seen)

def held(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None

def start(run):
    env = dict(run.env)
    env["HELD"] = {n: held(v) for n, v in env.items() if n.startswith("WIDGET_") and n.endswith("_FILE")}  # what the entry's files hold
    env["ENTRIES"] = json.loads(held(os.path.join(env.get("SANDBOX_SETTINGS_DIR", ""), "auth.json")) or "null")
    with open(run.env["LOG"], "a") as f:
        f.write(json.dumps({"plugin": os.path.basename(run.env.get("PLUGIN_DIR", "")), "env": env}) + "\\n")

def seen(view):
    return {"notes": ["seen " + json.dumps({k: v for k, v in view.env.items() if k.startswith("LIST_")})]}
'''

# The type the test's plugin "widget" takes: two required fields (one a file), three optional (one a
# file), a secret.
WIDGET_KEY = {"required": ["key", "keyFile"], "optional": ["host", "port", "certFile"], "secrets": ["key"]}
FILLS = {"key": "WIDGET_KEY", "host": "WIDGET_HOST", "port": "WIDGET_PORT", "keyFile": "WIDGET_KEY_FILE",
         "certFile": "WIDGET_CERT_FILE"}


def widget_setting(**more):
    return {"key": "auth", "env": "WIDGET_AUTH", "type": "auth", "auth": "widget-key", "label": "Widget",
            "fills": FILLS, **more}


class Done:
    """A run, done: its exit status, what it said (`said`), the environment of each of the test's
    plugins' host stages (`seen`: plugin → env) and whether a sandbox was created (`created`)."""

    def __init__(self, proc, calls, log: Path):
        self.returncode, self.said = proc.returncode, proc.stdout + proc.stderr
        lines = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        self.seen = {line["plugin"]: line["env"] for line in lines}
        self.created = any(c[0] == "create" for c in calls)

    def ok(self) -> "Done":
        assert self.returncode == 0, f"exit {self.returncode}:\n{self.said}"
        return self

    def stopped(self, *named) -> "Done":
        """Stopped before its host stages ran, saying each of `named`."""
        assert self.returncode != 0, f"the run went on:\n{self.said}"
        assert not self.seen, f"a host stage ran: {sorted(self.seen)}"
        assert not self.created, "a sandbox was created"
        for text in named:
            assert text in self.said, f"{text!r} is not in what the run said:\n{self.said}"
        return self


@pytest.fixture
def authed(sb, short_tmp, monkeypatch, credentials_service):  # noqa: F811  the fixture, by name
    """A checkout of the test's own and its settings directory (sb.tmp): `.plugin(name, manifest)`
    adds a recording plugin to it, `.auth(entries)` writes auth.json (the agent's "tok" in it too),
    `.file(entry, field, data)` an entry's file at its place, `.run(config, *args, **env)` a run and
    `.view(config, **env)` the project's view. HOME's services and the user's job executor are that checkout's."""
    root = sb.tmp / "checkout"
    credentials_service.root = root
    for part in PARTS:
        source = REPO / part
        if source.is_dir():
            shutil.copytree(source, root / part, symlinks=True, ignore=IGNORE)
        else:
            (root / part).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, root / part)
    (root / ".venv").symlink_to(REPO / ".venv")
    monkeypatch.setattr(views, "JOB", [sys.executable, "-I", str(root / "src/interfaces/driver/host/views.py"), "job"])
    sb.docker()
    sb.env["TMPDIR"] = str(short_tmp)
    settings = sb.tmp
    (sb.home / ".config").mkdir()
    (sb.home / ".config/claude-sandbox").symlink_to(settings)
    sb.env["SANDBOX_SETTINGS_DIR"] = str(settings)
    log = sb.tmp / "seen.jsonl"

    class Authed:
        dir = settings
        checkout = root

        @staticmethod
        def plugin(name, settings=(), auth_types=None, **manifest):
            d = root / "plugins" / name
            d.mkdir()
            declared = {"title": name, "priority": 50, "scope": "project", "settings": list(settings), **manifest}
            if auth_types is not None:
                declared["authTypes"] = auth_types
            (d / "plugin.json").write_text(json.dumps(declared))
            (d / "plugin.py").write_text(RECORDER)
            return d

        @staticmethod
        def widget(**setting):
            """The plugin "widget", declaring widget-key, with the auth setting WIDGET_AUTH."""
            return Authed.plugin("widget", [widget_setting(**setting)], {"widget-key": WIDGET_KEY})

        @staticmethod
        def auth(entries, mode=0o600, at=None):
            path = Path(at or settings / "auth.json")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(entries if isinstance(entries, str) else json.dumps({**TOK, **entries}))
            path.chmod(mode)
            return path

        @staticmethod
        def file(entry, field, data="-----BEGIN PRIVATE KEY-----\nk\n"):
            path = settings / "auth-files" / entry / field
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data)
            path.chmod(0o600)
            return path

        @staticmethod
        def run(config, *args, **env):
            log.unlink(missing_ok=True)
            sb.config({**BASE, **config})
            (sb.tmp / "fake-docker/calls.jsonl").unlink(missing_ok=True)
            done = subprocess.run([sys.executable, str(root / "src/interfaces/driver/host/__main__.py"), *args],
                                  cwd=sb.cwd, env=sb._env({"LOG": str(log), **env}), capture_output=True, text=True,
                                  timeout=120, check=False)
            return Done(done, FakeDocker(sb.tmp / "fake-docker").calls(), log)

        @staticmethod
        def view(config, **env):
            sb.config({**BASE, **config})
            said = view_of(view_env(sb, {"LOG": str(log), **env}))
            notes = [n.removeprefix("seen ") for n in said["notes"] if n.startswith("seen ")]
            assert notes, f"the recording plugin's source said nothing: {said['notes']}"
            return json.loads(notes[0])
    return Authed


def on(name, **settings):
    return {"plugins": {name: {"enabled": True, **settings}}}


def same(a, b) -> bool:
    return a is not None and Path(a).resolve() == Path(b).resolve()


# --- the authentication file (AUTH-01, AUTH-02, AUTH-03, AUTH-04, AUTH-25, AUTH-28, AUTH-05) ---------

def test_AUTH_01_a_run_takes_its_authentication_from_auth_json_in_the_settings_directory(sb, authed):
    """AUTH-01: the entry a setting names is read from `auth.json` in the settings directory
    (SANDBOX_SETTINGS_DIR), not from the default one's."""
    authed.widget()
    authed.auth({"w1": {"type": "widget-key", "key": "from-the-settings-dir"}})
    (sb.home / ".config/claude-sandbox").unlink()
    authed.auth({"w1": {"type": "widget-key", "key": "from-home"}}, at=sb.home / ".config/claude-sandbox/auth.json")
    done = authed.run(on("widget", auth="w1"), SANDBOX_AUTH_FILE=None).ok()
    assert done.seen["widget"].get("WIDGET_KEY") == "from-the-settings-dir"


def test_AUTH_02_without_SANDBOX_SETTINGS_DIR_the_file_is_in_the_default_directory(sb, authed):
    """AUTH-02: SANDBOX_SETTINGS_DIR unset, the settings directory is ~/.config/claude-sandbox."""
    authed.widget()
    authed.auth({"w1": {"type": "widget-key", "key": "from-the-default-dir"}})
    done = authed.run(on("widget", auth="w1"), SANDBOX_SETTINGS_DIR=None, SANDBOX_AUTH_FILE=None).ok()
    assert done.seen["widget"].get("WIDGET_KEY") == "from-the-default-dir"


def test_AUTH_02_SANDBOX_AUTH_FILE_names_no_authentication_file(sb, authed):
    """AUTH-02: the authentication file's path comes from no other variable: SANDBOX_AUTH_FILE
    naming another file is not honoured."""
    authed.widget()
    authed.auth({"w1": {"type": "widget-key", "key": "from-the-settings-dir"}})
    authed.file("w1", "key", "of-the-settings-dir")
    decoy = authed.auth({"w1": {"type": "widget-key", "key": "from-SANDBOX_AUTH_FILE"}}, at=sb.tmp / "elsewhere/auth.json")
    done = authed.run(on("widget", auth="w1"), SANDBOX_AUTH_FILE=str(decoy)).ok()
    assert done.seen["widget"].get("WIDGET_KEY") == "from-the-settings-dir"
    assert done.seen["widget"]["HELD"]["WIDGET_KEY_FILE"] == "of-the-settings-dir"


def test_AUTH_02_XDG_CONFIG_HOME_names_no_authentication_file(sb, authed):
    """AUTH-02: nor XDG_CONFIG_HOME: the default settings directory is ~/.config/claude-sandbox
    whatever it says."""
    authed.widget()
    authed.auth({"w1": {"type": "widget-key", "key": "from-the-default-dir"}})
    xdg = sb.tmp / "xdg"
    authed.auth({"w1": {"type": "widget-key", "key": "from-XDG_CONFIG_HOME"}}, at=xdg / "claude-sandbox/auth.json")
    done = authed.run(on("widget", auth="w1"), SANDBOX_SETTINGS_DIR=None, SANDBOX_AUTH_FILE=None,
                      XDG_CONFIG_HOME=str(xdg)).ok()
    assert done.seen["widget"].get("WIDGET_KEY") == "from-the-default-dir"


def test_AUTH_03_a_File_field_is_its_own_file_beside_the_authentication_file_never_a_value_of_the_entry(authed):
    """AUTH-03: keyFile of the entry w1 is auth-files/w1/key beside auth.json, whatever the entry
    holds under keyFile."""
    authed.widget()
    authed.auth({"w1": {"type": "widget-key", "key": "k", "keyFile": "/etc/elsewhere", "certFile": "/etc/cert"}})
    authed.file("w1", "key", "the key")
    authed.file("w1", "cert", "the cert")
    env = authed.run(on("widget", auth="w1")).ok().seen["widget"]
    assert env["HELD"] == {"WIDGET_KEY_FILE": "the key", "WIDGET_CERT_FILE": "the cert"}, (env["HELD"], env.get("WIDGET_KEY_FILE"))


def test_AUTH_04_an_optional_File_field_fills_its_variable_where_its_file_is_in_place(authed):
    """AUTH-04: certFile (optional) in place: WIDGET_CERT_FILE is the path of a file that holds it."""
    authed.widget()
    authed.auth({"w1": {"type": "widget-key", "key": "k"}})
    authed.file("w1", "cert", "the cert")
    env = authed.run(on("widget", auth="w1")).ok().seen["widget"]
    assert env["HELD"].get("WIDGET_CERT_FILE") == "the cert", env.get("WIDGET_CERT_FILE")


def test_AUTH_04_an_optional_File_field_leaves_its_variable_unset_where_its_file_is_not(authed):
    """AUTH-04: certFile (optional) not in place: WIDGET_CERT_FILE is unset, even where the
    environment the run started in had it."""
    authed.widget()
    authed.auth({"w1": {"type": "widget-key", "key": "k"}})
    env = authed.run(on("widget", auth="w1"), WIDGET_CERT_FILE="/stale/cert").ok().seen["widget"]
    assert "WIDGET_CERT_FILE" not in env, env.get("WIDGET_CERT_FILE")


def test_AUTH_25_a_required_File_field_fills_its_variable_whether_its_file_is_in_place_or_not(authed):
    """AUTH-25: keyFile (required) not in place: the run goes on, WIDGET_KEY_FILE is where it belongs."""
    authed.widget()
    authed.auth({"w1": {"type": "widget-key", "key": "k"}})
    env = authed.run(on("widget", auth="w1")).ok().seen["widget"]
    assert (env.get("WIDGET_KEY_FILE") or "").endswith("auth-files/w1/key"), env.get("WIDGET_KEY_FILE")
    assert not (authed.dir / "auth-files/w1/key").exists()


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o620, 0o602, 0o601, 0o610], ids=oct)
def test_AUTH_05_a_run_refuses_an_authentication_file_its_group_or_others_have_any_permission_on(authed, mode):
    """AUTH-05: any permission of the group or others: the run stops before its host stages,
    naming the file and saying to chmod 600 it."""
    authed.widget()
    authed.auth({"w1": {"type": "widget-key", "key": "k"}}, mode=mode)
    authed.run(on("widget", auth="w1")).stopped("auth.json", "chmod 600")


@pytest.mark.parametrize("content", ["[]", '"entries"', '{"w1": "widget-key"}', '{"w1": ["widget-key"]}', "{not json"])
def test_AUTH_28_a_run_refuses_an_authentication_file_that_is_not_an_object_of_entries(authed, content):
    """AUTH-28: not a JSON object of entries keyed by name, each an object: the run stops before its
    host stages, naming the file."""
    authed.widget()
    authed.auth(content)
    authed.run(on("widget", auth="w1")).stopped("auth.json")


# --- an authentication setting's entry (AUTH-27) ----------------------------------------------------

def test_AUTH_27_an_entry_the_file_lacks_stops_the_run_naming_the_variable_and_the_entry(authed):
    authed.widget()
    authed.auth({"w2": {"type": "widget-key", "key": "k"}})
    authed.run(on("widget", auth="w1")).stopped("WIDGET_AUTH", "w1")


def test_AUTH_27_a_missing_authentication_file_lacks_every_entry(authed):
    """AUTH-27: no auth.json at all: the run stops, naming a setting's variable and its entry."""
    authed.widget()
    done = authed.run(on("widget", auth="w1"))
    done.stopped()
    assert ("WIDGET_AUTH" in done.said and "w1" in done.said) or ("CLAUDE_AUTH" in done.said and "tok" in done.said), \
        done.said


def test_AUTH_27_an_entry_of_another_type_stops_the_run(authed):
    authed.widget()
    authed.auth({"w1": {"type": "claude-token", "token": "t"}})
    authed.run(on("widget", auth="w1")).stopped("WIDGET_AUTH", "w1")


def test_AUTH_27_an_entry_without_a_required_field_stops_the_run(authed):
    """AUTH-27: the entry lacks key, a required field other than a File field."""
    authed.widget()
    authed.auth({"w1": {"type": "widget-key", "host": "h"}})
    authed.file("w1", "key")
    authed.run(on("widget", auth="w1")).stopped("WIDGET_AUTH", "w1")


def test_AUTH_27_a_type_no_plugin_or_agent_declares_stops_the_run(authed):
    """AUTH-27: the setting takes gadget-key, which no plugin or agent declares."""
    authed.plugin("gadget", [{"key": "auth", "env": "GADGET_AUTH", "type": "auth", "auth": "gadget-key",
                              "fills": {"key": "GADGET_KEY"}}])
    authed.auth({"g1": {"type": "gadget-key", "key": "k"}})
    authed.run(on("gadget", auth="g1")).stopped("GADGET_AUTH", "g1")


# --- authentication types (AUTH-12, AUTH-14, AUTH-15, AUTH-29) ---------------------------------------

def test_AUTH_12_a_type_declared_by_a_plugin_the_run_does_not_enable_is_taken(authed):
    """AUTH-12: the types come from every plugin of the checkout, enabled or not: "widget" takes
    widget-key without declaring it; "keeper", not enabled, declares it."""
    authed.plugin("widget", [widget_setting()])
    authed.plugin("keeper", auth_types={"widget-key": WIDGET_KEY})
    authed.auth({"w1": {"type": "widget-key", "key": "k1"}})
    done = authed.run(on("widget", auth="w1")).ok()
    assert done.seen["widget"].get("WIDGET_KEY") == "k1"
    assert "keeper" not in done.seen


def test_AUTH_14_one_type_declared_identically_by_two_plugins_is_one_type(authed):
    authed.widget()
    authed.plugin("keeper", auth_types={"widget-key": dict(WIDGET_KEY)})
    authed.auth({"w1": {"type": "widget-key", "key": "k1", "port": 8080}})
    env = authed.run(on("widget", auth="w1")).ok().seen["widget"]
    assert env.get("WIDGET_KEY") == "k1" and env.get("WIDGET_PORT") == "8080"


def test_AUTH_15_one_type_declared_differently_by_two_plugins_stops_the_run_naming_both(authed):
    authed.widget()
    authed.plugin("keeper", auth_types={"widget-key": {**WIDGET_KEY, "optional": ["host", "certFile"]}})
    authed.auth({"w1": {"type": "widget-key", "key": "k1"}})
    authed.run(on("widget", auth="w1")).stopped("widget-key", "widget", "keeper")


MALFORMED = {
    "a name not in lowercase letters, digits and -": ("Gizmo_Key", {"required": ["key"]}),
    "a part other than required, optional and secrets": ("gizmo-key", {"required": ["key"], "fields": ["x"]}),
    "a part that is not a list": ("gizmo-key", {"required": "key"}),
    "a part that is not a list of field names": ("gizmo-key", {"required": ["key", 7]}),
    "a field both required and optional": ("gizmo-key", {"required": ["key"], "optional": ["key"]}),
    "a field listed twice": ("gizmo-key", {"required": ["key", "key"]}),
    "a field named type": ("gizmo-key", {"required": ["key"], "optional": ["type"]}),
    "a secret that is not one of its fields": ("gizmo-key", {"required": ["key"], "secrets": ["token"]}),
    "a secret that is a File field": ("gizmo-key", {"required": ["key", "keyFile"], "secrets": ["keyFile"]}),
}


@pytest.mark.parametrize("kind, declared", MALFORMED.values(), ids=MALFORMED.keys())
def test_AUTH_29_a_malformed_type_stops_a_run_naming_the_plugin_and_the_type(authed, kind, declared):
    """AUTH-29: "broken", not enabled, declares a malformed type; a run whose settings name an
    authentication stops before its host stages, naming "broken" and the type."""
    authed.widget()
    authed.plugin("broken", auth_types={kind: declared})
    authed.auth({"w1": {"type": "widget-key", "key": "k1"}})
    authed.run(on("widget", auth="w1")).stopped("broken", kind)


# --- authentication settings (AUTH-23, AUTH-18, AUTH-19) ---------------------------------------------

def test_AUTH_23_each_field_fills_its_variable_as_its_text(authed):
    """AUTH-23: key and host as they are, port (a JSON number) as its text."""
    authed.widget()
    authed.auth({"w1": {"type": "widget-key", "key": "k 1 \"quoted\"", "host": "h.example", "port": 8080}})
    env = authed.run(on("widget", auth="w1")).ok().seen["widget"]
    assert (env.get("WIDGET_KEY"), env.get("WIDGET_HOST"), env.get("WIDGET_PORT")) == ('k 1 "quoted"', "h.example", "8080")


def test_AUTH_23_a_field_the_entry_has_no_value_for_leaves_its_variable_unset_whatever_else_sets_it(authed):
    """AUTH-23: the entry has no host nor port: WIDGET_HOST and WIDGET_PORT are unset, though the
    environment the run started in set them."""
    authed.widget()
    authed.auth({"w1": {"type": "widget-key", "key": "k1"}})
    env = authed.run(on("widget", auth="w1"), WIDGET_HOST="stale.example", WIDGET_PORT="1").ok().seen["widget"]
    assert "WIDGET_HOST" not in env and "WIDGET_PORT" not in env, (env.get("WIDGET_HOST"), env.get("WIDGET_PORT"))
    assert env.get("WIDGET_KEY") == "k1"


def test_AUTH_23_nothing_but_the_entry_sets_a_fills_variable(authed):
    """AUTH-23: the environment the run started in does not set WIDGET_KEY over the entry's key."""
    authed.widget()
    authed.auth({"w1": {"type": "widget-key", "key": "k1"}})
    env = authed.run(on("widget", auth="w1"), WIDGET_KEY="forged").ok().seen["widget"]
    assert env.get("WIDGET_KEY") == "k1"


LISTER = [
    {"key": "tokens", "type": "list", "label": "Tokens",
     "kinds": {"widget-key": {"env": "LIST_WIDGET", "fills": {"key": "LIST_KEY", "host": "LIST_HOST"}}}},
    {"key": "hostTokens", "type": "list", "label": "Host tokens", "withoutRole": True,
     "kinds": {"widget-key": {"env": "LIST_WIDGET", "fills": {"key": "LIST_KEY", "host": "LIST_HOST"}}}},
]
LISTED = {"w-run": {"type": "widget-key", "key": "k-run", "host": "h-run"},
          "w-view": {"type": "widget-key", "key": "k-view"}}
LISTS = on("lister", tokens=[{"kind": "widget-key", "auth": "w-run"}], hostTokens=[{"kind": "widget-key", "auth": "w-view"}])


def test_AUTH_18_in_a_run_a_kinds_list_not_marked_withoutRole_sets_its_kinds_variables(authed):
    """AUTH-18: in a run, `tokens` (not marked withoutRole) sets LIST_WIDGET to the name its entry
    gives and fills its kind's variables; `hostTokens` (withoutRole) does not."""
    authed.plugin("lister", LISTER, {"widget-key": WIDGET_KEY})
    authed.auth(LISTED)
    env = authed.run(LISTS).ok().seen["lister"]
    assert (env.get("LIST_WIDGET"), env.get("LIST_KEY"), env.get("LIST_HOST")) == ("w-run", "k-run", "h-run")


def test_AUTH_18_in_the_configuration_without_a_role_only_the_withoutRole_list_counts(authed):
    """AUTH-18: the project's view (its configuration without a role): `hostTokens` sets LIST_WIDGET
    and fills; `tokens` does not, and leaves nothing of its entry (LIST_HOST unset)."""
    authed.plugin("lister", LISTER, {"widget-key": WIDGET_KEY})
    authed.auth(LISTED)
    seen = authed.view(LISTS)
    assert seen == {"LIST_WIDGET": "w-view", "LIST_KEY": "k-view"}, seen


def test_AUTH_19_a_setting_without_fills_sets_only_its_own_variable_to_the_entrys_name(authed):
    """AUTH-19: an auth setting with no fills: WIDGET_AUTH holds the entry's name, and no variable
    holds anything of the entry."""
    authed.plugin("widget", [{k: v for k, v in widget_setting().items() if k != "fills"}], {"widget-key": WIDGET_KEY})
    authed.auth({"w1": {"type": "widget-key", "key": "k-7d1f0c", "host": "h-7d1f0c.example"}})
    env = authed.run(on("widget", auth="w1")).ok().seen["widget"]
    assert env.get("WIDGET_AUTH") == "w1"
    holding = sorted(k for k, v in env.items() if "7d1f0c" in v)
    assert not holding, f"variables hold the entry's values: {holding}"


def test_AUTH_19_AUTH_02_the_vpn_plugin_reads_its_entry_from_the_authentication_file_in_the_settings_directory(sb, authed):
    """AUTH-19: a vpn service's auth has no fills, so the vpn plugin reads the entry itself, from the
    authentication file in the settings directory (AUTH-02), not from SANDBOX_AUTH_FILE's nor the
    default one's: the netbird-pat there is the one asked to mint the run's setup key (NB-03), which
    reaches the container as a file in /run/credentials, never a variable (NB-14)."""
    from support.harness import load
    fake = load("plugins/vpn/tests/acceptance/fake_netbird.py")
    here, home, elsewhere = fake.NetBird(), fake.NetBird(), fake.NetBird()
    try:
        def pat(server):
            return {"nb": {"type": "netbird-pat", "key": fake.PAT, "managementUrl": server.url}}
        authed.auth(pat(here))
        (sb.home / ".config/claude-sandbox").unlink()
        authed.auth(pat(home), at=sb.home / ".config/claude-sandbox/auth.json")
        decoy = authed.auth(pat(elsewhere), at=sb.tmp / "elsewhere/auth.json")
        # This host may have no tun device: the copy's vpn plugin is pointed at a stand-in for it.
        (sb.tmp / "tun").write_text("")
        for code in (authed.checkout / "plugins/vpn").rglob("*.py"):
            code.write_text(code.read_text().replace('"/dev/net/tun"', f'"{sb.tmp / "tun"}"'))
        sb.config({**BASE, "plugins": {"vpn": {"services": [{"type": "netbird", "auth": "nb", "groups": ["sandboxes"]}]}}})
        done = subprocess.run([sys.executable, str(authed.checkout / "src/interfaces/driver/host/__main__.py")], cwd=sb.cwd,
                              env=sb._env({"SANDBOX_AUTH_FILE": str(decoy)}), capture_output=True, text=True, timeout=120)
        said = f"exit {done.returncode}:\n{done.stdout}{done.stderr}"
        creates = [c[2] for c in FakeDocker(sb.tmp / "fake-docker").calls() if c[0] == "create"]
        assert creates, said
        assert not home.requests and not elsewhere.requests, "the vpn plugin read another authentication file"
        # The run's setup key, minted with the settings directory's PAT (and deleted at its end, NB-05).
        assert here.calls().count("POST /api/setup-keys") == 1, (here.calls(), said)
        minted = ["MINTED-KEY-k1"]
        env = dict(e.split("=", 1) for e in creates[-1]["Env"])
        assert "NB_SETUP_KEY" not in env, "NB-14: the setup key is handed over as NB_SETUP_KEY"
        assert not [k for k, v in env.items() if minted[0] in v], "NB-14: a variable holds the setup key"
        assert "/run/credentials" in json.dumps(creates[-1]), "NB-14: /run/credentials is not mounted"
    finally:
        for server in (here, home, elsewhere):
            server.shutdown()


# --- what the host stages are handed (AUTH-24) --------------------------------------------------------

def test_AUTH_24_USR_03_every_host_stage_is_handed_a_settings_directory_with_the_runs_entries(authed):
    """AUTH-24, USR-03: a run a session starts hands each plugin's host stage SANDBOX_SETTINGS_DIR, the absolute path of a settings directory whose
    auth.json holds the entries its configuration names, as they are, and no other; it is the plan's, not the user's own."""
    authed.widget()
    authed.plugin("other")
    entries = {"w1": {"type": "widget-key", "key": "k1", "host": "h1"}}
    authed.auth({**entries, "w2": {"type": "widget-key", "key": "k2"}})
    done = authed.run({"plugins": {"widget": {"enabled": True, "auth": "w1"}, "other": {"enabled": True}}}).ok()
    for plugin in ("widget", "other"):
        handed = done.seen[plugin].get("SANDBOX_SETTINGS_DIR") or ""
        assert os.path.isabs(handed), (plugin, handed)
        assert done.seen[plugin]["ENTRIES"] == {**TOK, **entries}, f"USR-03: {plugin} finds the entries {sorted(done.seen[plugin]['ENTRIES'] or {})}"
        assert not same(handed, authed.dir), f"USR-03: {plugin} is handed the user's own settings directory"


@pytest.mark.parametrize("where", ["unset", "relative"])
def test_AUTH_24_the_entries_are_those_of_the_settings_directory_however_it_is_named(sb, authed, where):
    """AUTH-24, AUTH-02: SANDBOX_SETTINGS_DIR unset (the default directory), or relative to the project's directory: the host stages are handed an
    absolute path, and find there the entries of that directory's authentication file."""
    authed.widget()
    authed.auth({"w1": {"type": "widget-key", "key": "k1"}})
    more = {"SANDBOX_SETTINGS_DIR": None if where == "unset" else os.path.relpath(authed.dir, sb.cwd)}
    seen = authed.run(on("widget", auth="w1"), **more).ok().seen["widget"]
    assert os.path.isabs(seen.get("SANDBOX_SETTINGS_DIR") or ""), seen.get("SANDBOX_SETTINGS_DIR")
    assert (seen["ENTRIES"] or {}).get("w1") == {"type": "widget-key", "key": "k1"}, seen["ENTRIES"]


# --- what a plugin's `suggest` program is handed (AUTH-24) --------------------------------------------

SUGGEST = """#!/usr/bin/env python3
import json, os, sys
json.load(sys.stdin)
print(json.dumps({"dir": os.environ.get("SANDBOX_SETTINGS_DIR")}))
"""


def suggested(sb, authed, services, directory) -> dict:
    """The test's plugin "hinter", whose `suggest` program prints the SANDBOX_SETTINGS_DIR it was
    handed, asked for a suggestion as a driver asks (the checkout's driver interface, suggest.suggest),
    from the project's directory: what it answered. The polling service has the user's job executor run
    the program (POLL-45), with the environment file's settings directory, never the driver's (POLL-21,
    JOB-04): `directory` there and for the driver, which must name the same one (POLL-22); None: unset."""
    d = authed.plugin("hinter", suggest="suggest.py")
    (d / "suggest.py").write_text(SUGGEST)
    (d / "suggest.py").chmod(0o755)
    sb.config(BASE)
    file = sb.home / ENVIRONMENT
    lines = [line for line in file.read_text().splitlines() if not line.startswith("SANDBOX_SETTINGS_DIR=")]
    file.write_text("\n".join([*lines, *([f"SANDBOX_SETTINGS_DIR={directory}"] if directory else [])]) + "\n")
    services.polling_again(sb._env({"SANDBOX_SETTINGS_DIR": directory}))
    script = (f"import json, os, sys\nsys.path.insert(0, {str(authed.checkout / 'src')!r})\n"
              "from interfaces.driver.host import suggest\n"
              "print(json.dumps(suggest.suggest('hinter', 'work', None, dict(os.environ))))\n")
    done = subprocess.run([sys.executable, "-c", script], cwd=sb.cwd, env=sb._env({"SANDBOX_SETTINGS_DIR": directory}),
                          capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_AUTH_24_a_plugins_suggest_program_is_handed_the_settings_directory(sb, authed, credentials_service):
    """AUTH-24: a plugin's `suggest` program, run for a driver, is handed SANDBOX_SETTINGS_DIR, the
    absolute path of the settings directory."""
    assert suggested(sb, authed, credentials_service, str(authed.dir))["dir"] == str(authed.dir)


def test_AUTH_24_without_SANDBOX_SETTINGS_DIR_a_suggest_program_is_handed_the_default_directory(sb, authed, credentials_service):
    """AUTH-24, AUTH-02: SANDBOX_SETTINGS_DIR unset, in the environment file and for the driver: the
    `suggest` program is handed ~/.config/claude-sandbox, as an absolute path."""
    assert suggested(sb, authed, credentials_service, None)["dir"] == str(sb.home / ".config/claude-sandbox")


def test_AUTH_24_a_relative_settings_directory_is_handed_to_a_suggest_program_as_an_absolute_path(sb, authed, credentials_service):
    """AUTH-24: SANDBOX_SETTINGS_DIR relative, in the environment file and for the driver: the `suggest`
    program is handed its absolute path. No requirement says which directory a service takes it from, so
    it climbs to the root first, and names the same one from any."""
    relative = "../" * 40 + str(authed.dir).lstrip("/")
    handed = suggested(sb, authed, credentials_service, relative)["dir"]
    assert handed and os.path.isabs(handed) and same(handed, authed.dir), handed
