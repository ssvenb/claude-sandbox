"""Acceptance tests of REQUIREMENTS.md's Authentications › The authentication file, › Authentication
types and › Authentication settings: a run, as a
session starts it (the driver interface's run of a checkout), and the project's view, as the polling
service composes it.

Each test runs a copy of this checkout with plugins of its own beside the shipped ones (the sandbox
runs plugin code only from the checkout it runs from: SEC-28). What a run is to go by is entered (entered.py). A plugin of the test's records the environment of its host
stage (`.seen`), so what an authentication setting filled is read there, with what the files it names hold (HELD) and the entries of the
authentication file it is handed (ENTRIES): both are at paths of the run's plan (USR-03), which is gone once the run is over."""
import json
import os
import shutil
import subprocess
import sys

import pytest

from acceptance.authed import BASE, TOK, WIDGET_KEY, on, same, widget_setting




# --- the authentication file (AUTH-01, AUTH-03, AUTH-04, AUTH-25) ---------

def test_AUTH_01_a_run_takes_its_authentication_from_what_the_credentials_service_keeps(sb, authed):
    """AUTH-01, USR-01: the entry a setting names, and its file, are what was entered: not an `auth.json` of the home's, nor one that a variable of the environment names."""
    authed.widget()
    authed.auth({"w1": {"type": "widget-key", "key": "as-it-was-entered"}})
    authed.file("w1", "key", "the-file-that-was-entered")

    def after():
        authed.auth({"w1": {"type": "widget-key", "key": "of-a-file-in-the-home"}})
        authed.file("w1", "key", "of-the-home")
    done = authed.run(on("widget", auth="w1"), after=after, SANDBOX_AUTH_FILE=str(authed.dir / "auth.json")).ok()
    assert done.seen["widget"].get("WIDGET_KEY") == "as-it-was-entered", "AUTH-01: taken from a file of the home's"
    assert done.seen["widget"]["HELD"]["WIDGET_KEY_FILE"] == "the-file-that-was-entered"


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


# --- an authentication setting's entry (AUTH-27) ----------------------------------------------------

W1 = {"type": "widget-key", "key": "k"}  # as an entry is to be, when the project that names it is saved


def test_AUTH_27_an_entry_the_file_lacks_stops_the_run_naming_the_variable_and_the_entry(authed):
    authed.widget()
    authed.auth({"w1": W1, "w2": W1})
    authed.run(on("widget", auth="w1"), after=lambda: authed.lay({**TOK, "w2": W1})).stopped("WIDGET_AUTH", "w1")


def test_AUTH_27_a_missing_authentication_file_lacks_every_entry(authed):
    """AUTH-27: no authentication at all any more: the run stops, naming a setting's variable and its entry."""
    authed.widget()
    authed.auth({"w1": W1})
    done = authed.run(on("widget", auth="w1"), after=lambda: authed.lay({}))
    done.stopped()
    assert ("WIDGET_AUTH" in done.said and "w1" in done.said) or ("AN_AGENT_AUTH" in done.said and "tok" in done.said), \
        done.said


def test_AUTH_27_an_entry_of_another_type_stops_the_run(authed):
    authed.widget()
    authed.auth({"w1": W1})
    authed.run(on("widget", auth="w1"), after=lambda: authed.lay({**TOK, "w1": {"type": "an-agent-token", "token": "t"}})).stopped("WIDGET_AUTH", "w1")


def test_AUTH_27_an_entry_without_a_required_field_stops_the_run(authed):
    """AUTH-27: the entry lacks key, a required field other than a File field."""
    authed.widget()
    authed.auth({"w1": W1})
    authed.file("w1", "key")
    authed.run(on("widget", auth="w1"), after=lambda: authed.lay({**TOK, "w1": {"type": "widget-key", "host": "h"}})).stopped("WIDGET_AUTH", "w1")


def test_AUTH_27_a_type_no_plugin_or_agent_declares_stops_the_run(authed):
    """AUTH-27: the setting takes gadget-key, which no plugin or agent declares any more."""
    keeper = authed.plugin("keeper", auth_types={"gadget-key": {"required": ["key"]}})
    authed.plugin("gadget", [{"key": "auth", "env": "GADGET_AUTH", "type": "auth", "auth": "gadget-key",
                              "fills": {"key": "GADGET_KEY"}}])
    authed.auth({"g1": {"type": "gadget-key", "key": "k"}})
    authed.run(on("gadget", auth="g1"), after=lambda: shutil.rmtree(keeper)).stopped("GADGET_AUTH", "g1")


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
    authed.auth({"w1": {"type": "widget-key", "key": "k1"}})
    authed.run(on("widget", auth="w1"), after=lambda: authed.plugin("keeper", auth_types={"widget-key": {**WIDGET_KEY, "optional": ["host", "certFile"]}})).stopped("widget-key", "widget", "keeper")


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
    authed.auth({"w1": {"type": "widget-key", "key": "k1"}})
    authed.run(on("widget", auth="w1"), after=lambda: authed.plugin("broken", auth_types={kind: declared})).stopped("broken", kind)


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
    {"key": "viewTokens", "type": "list", "label": "Host tokens", "withoutRole": True,
     "kinds": {"widget-key": {"env": "LIST_WIDGET", "fills": {"key": "LIST_KEY", "host": "LIST_HOST"}}}},
]
LISTED = {"w-run": {"type": "widget-key", "key": "k-run", "host": "h-run"},
          "w-view": {"type": "widget-key", "key": "k-view"}}
LISTS = on("lister", tokens=[{"kind": "widget-key", "auth": "w-run"}], viewTokens=[{"kind": "widget-key", "auth": "w-view"}])


def test_AUTH_18_in_a_run_a_kinds_list_not_marked_withoutRole_sets_its_kinds_variables(authed):
    """AUTH-18: in a run, `tokens` (not marked withoutRole) sets LIST_WIDGET to the name its entry
    gives and fills its kind's variables; `viewTokens` (withoutRole) does not."""
    authed.plugin("lister", LISTER, {"widget-key": WIDGET_KEY})
    authed.auth(LISTED)
    env = authed.run(LISTS).ok().seen["lister"]
    assert (env.get("LIST_WIDGET"), env.get("LIST_KEY"), env.get("LIST_HOST")) == ("w-run", "k-run", "h-run")


def test_AUTH_18_in_the_configuration_without_a_role_only_the_withoutRole_list_counts(authed):
    """AUTH-18: the project's view (its configuration without a role): `viewTokens` sets LIST_WIDGET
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


# --- what the host stages are handed (AUTH-24) --------------------------------------------------------

def test_AUTH_24_USR_03_every_host_stage_is_handed_a_settings_directory_with_the_runs_entries(authed):
    """AUTH-24, USR-03: a run a session starts hands each plugin's host stage SANDBOX_SETTINGS_DIR, the absolute path of a settings directory whose
    auth.json holds the entries its configuration names, as they are, and no other; it is the plan's."""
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


# --- what a plugin's `suggest` program is handed (AUTH-24) --------------------------------------------

SUGGEST = """#!/usr/bin/env python3
import json, os, sys
json.load(sys.stdin)
folder = os.environ.get("SANDBOX_SETTINGS_DIR") or "/nowhere"
held = {os.path.relpath(os.path.join(at, f), folder): open(os.path.join(at, f)).read() for at, _, files in os.walk(folder) for f in files}
print(json.dumps({"dir": folder, "held": held}))
"""


def suggested(sb, authed, services, config: dict) -> dict:
    """The test's plugin "hinter", whose `suggest` program prints the SANDBOX_SETTINGS_DIR it was
    handed and what is in it, asked for a suggestion for the project group "test" as a driver asks (the checkout's driver interface, suggest.suggest): what it answered.
    The polling service has the stack's job executor run the program (POLL-45), with nothing of the driver's environment (POLL-21)."""
    d = authed.plugin("hinter", [widget_setting(scope="group", env="HINTER_AUTH")], {"widget-key": WIDGET_KEY}, suggest="suggest.py")
    (d / "suggest.py").write_text(SUGGEST)
    (d / "suggest.py").chmod(0o755)
    sb.config({**BASE, **config})
    services.polling_again(sb._env({}))
    script = (f"import json, os, sys\nsys.path.insert(0, {str(authed.checkout / 'src')!r})\n"
              "from interfaces.driver.host import suggest\n"
              "print(json.dumps(suggest.suggest('hinter', 'test', None, dict(os.environ))))\n")
    done = subprocess.run([sys.executable, "-c", script], cwd=sb.cwd, env=sb._env({"SANDBOX_SETTINGS_DIR": "/nowhere/of-the-drivers"}),
                          capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_AUTH_24_a_plugins_suggest_program_is_handed_a_directory_with_the_entries_of_its_configuration_alone(sb, authed, credentials_service):
    """AUTH-24: a plugin's `suggest` program, run for a driver, is handed SANDBOX_SETTINGS_DIR, the
    absolute path of a directory made for it alone: its auth.json has the entry that the project group's settings name, with its file, and no other entry of the user's; two calls have a directory each, which is gone after them."""
    entries = {"w1": {"type": "widget-key", "key": "k1"}, "w2": {"type": "widget-key", "key": "k2"}}
    authed.auth(entries)
    authed.file("w1", "key", "the-file-of-w1")
    authed.file("w2", "key", "the-file-of-w2")
    first = suggested(sb, authed, credentials_service, {"plugins": {"hinter": {"auth": "w1"}}})
    assert os.path.isabs(first["dir"]) and first["dir"] != "/nowhere/of-the-drivers" and not same(first["dir"], authed.dir), f"AUTH-24: {first['dir']}"
    held = json.loads(first["held"].get("auth.json", "null"))
    assert held and held.get("w1") == entries["w1"] and "w2" not in held, f"AUTH-24: {held}"
    assert first["held"].get("auth-files/w1/key") == "the-file-of-w1" and "k2" not in json.dumps(first["held"]) and "the-file-of-w2" not in json.dumps(first["held"])
    assert not os.path.exists(first["dir"]), "AUTH-24: the directory made for it is still there"
