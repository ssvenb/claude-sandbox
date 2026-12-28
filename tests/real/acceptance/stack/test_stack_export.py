"""What the user has entered, kept by the services' stack, exported and imported (REQUIREMENTS.md › Configuration: CFG-29 to CFG-32; › The services' containers: STK-08; SECURITY.md: SEC-123, SEC-136, SEC-137), on a real Docker under a real systemd (stack_host.py): run.sh on the host, the broker, root's program and the services as they are. What run.sh
checks and says by itself: drivers/cli/tests/acceptance/test_export_import.py; the form of FILE: acceptance/entered.py. One host for the file; each test leaves entered what it found."""
import base64
import json
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.entered import EXPORT
from acceptance.google_stub import OF_THE_HOST
from acceptance.stack_host import HOME, KEPT, NAME, SETTINGS, SOCKET, STACKS, Up, answering
from acceptance.stack_secrets import on_the_host
from real.acceptance.stack.stack_runs import GROUP, PROJECT, TOKEN, asked, lay_out, names, project

OTTO = "otto"
FOLDER = f"{HOME}/kept here"  # NAME's alone, for the files
KEY = f"-----BEGIN PRIVATE KEY-----\n{base64.b64encode(b'a key of an app that nobody has').decode()}\n-----END PRIVATE KEY-----\n"
LOGIN = "of-the-login-of-claude"
MASKED = "(saved, not shown)"
b64 = lambda text: base64.b64encode(text.encode()).decode()  # noqa: E731


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        lay_out(h)
        h.sh(f"cat >{SETTINGS}/roles.json", user=NAME, input=json.dumps({"coder": {"label": "Coder", "briefing": "Écris-le \u2014 bien."}}))
        h.sh(f"umask 077 && mkdir -p {SETTINGS}/auth-files/app && cat >{SETTINGS}/auth.json", user=NAME, input=json.dumps({"tok": {"type": "claude-token", "token": TOKEN}, "app": {"type": "github-app", "appId": "123"}}))
        h.sh(f"umask 077 && cat >{SETTINGS}/auth-files/app/privateKey", user=NAME, input=KEY)
        project(h, "second")
        h.sh(f"mkdir -m 700 {shlex.quote(FOLDER)}", user=NAME)
        h.installed = h.install()
        h.n = 0
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    """The host with its stack up; what is entered is, after the test, what it was."""
    up = Up(host)
    before = kept(host) if host.installed.status == 0 else None
    yield up
    if before is not None and kept(host) != before:
        assert imported(host, before).status == 0, "the check itself: what was entered cannot be put back"


def run_sh(host, *args):
    return host.run(f"cd {HOME} && {shlex.quote(host.checkout)}/run.sh {shlex.join(args)} </dev/null", user=NAME)


def exported(host) -> dict:
    """What run.sh exports now."""
    host.n += 1
    file = f"{FOLDER}/export-{host.n}.json"
    done = run_sh(host, "--export", file)
    assert done.status == 0, f"CFG-31: exit status {done.status}: {done.said[-2000:]}"
    return json.loads(host.sh(f"cat {shlex.quote(file)} && rm {shlex.quote(file)}", user=NAME))


def kept(host) -> dict | None:
    """The same; None where there is no such option yet."""
    try:
        return exported(host)
    except AssertionError:
        return None


def imported(host, what):
    """run.sh's import of that."""
    file = f"{FOLDER}/import.json"
    host.sh(f"umask 077 && cat >{shlex.quote(file)}", user=NAME, input=what if isinstance(what, str) else json.dumps(what))
    return run_sh(host, "--import", file)


# --- CFG-31, SEC-137 -----------------------------------------------------------------------------------------------------------------

def test_CFG_31_an_export_holds_all_that_was_entered_with_its_secrets_and_nothing_that_is_a_machines_own(stack):
    """CFG-31: this machine's settings, the roles, each project group and project and each authentication, with its secret and what its files hold, as they were entered; no login of an agent's, though the agent service keeps one, no signing key and no issuer, and nothing of a session."""
    logins = f"{KEPT}/state/agent/logins"
    stack.sh(f"install -d -m 700 -o {stack_host.UID} -g {stack_host.GID} {logins} && install -m 600 -o {stack_host.UID} -g {stack_host.GID} /dev/stdin {logins}/claude", input=json.dumps({"claudeAiOauth": {"accessToken": LOGIN}}))
    try:
        found = exported(stack.h)
    finally:
        stack.sh(f"rm -f {logins}/claude")
    assert set(found) == EXPORT, f"CFG-31: {sorted(found)}"
    assert found["settings"]["groups"] == [GROUP] and found["roles"]["coder"]["briefing"] == "Écris-le \u2014 bien." and set(found["projects"]) == {PROJECT, "second"} and found["groups"] == {GROUP: {"agentProfile": "main"}}, f"CFG-31: {str(found)[:1500]}"
    assert found["authentications"] == {"tok": {"type": "claude-token", "token": TOKEN}, "app": {"type": "github-app", "appId": "123"}} and found["authentication-files"] == {"app": {"privateKeyFile": b64(KEY)}}, "CFG-31: not the authentications as they were entered"
    issuer = asked(stack.h, "credentials", "google").get("ok", {}).get("issuer")
    assert issuer, "AUTH-37: the check itself: the sandbox has no issuer"
    text = json.dumps(found)
    assert LOGIN not in text and issuer not in text and ".claude-sandbox.invalid" not in text and "signing" not in text, "CFG-31: a login, or what is this machine's own, is in it"


def test_SEC_137_SEC_136_an_export_leaves_no_copy_on_the_host_or_in_a_container(stack):
    """SEC-137, SEC-136: with debug lines asked for: after an export the token and the app's key are in no other file of the host's that lies outside the stack's volume, in no line of the journal, and in no file under /tmp or /run of any container of the stack."""
    file = f"{FOLDER}/one.json"
    done = stack.run(f"{shlex.quote(stack.checkout)}/run.sh --export {shlex.quote(file)}", user=NAME, env={"CLAUDE_SANDBOX_LOG": "debug"})
    assert done.status == 0, f"CFG-31: {done.said[-1500:]}"
    try:
        found = on_the_host(stack, {"the token": [TOKEN.encode(), b64(TOKEN).rstrip("=").encode()], "the key": [KEY.encode(), json.dumps(KEY)[1:-1].encode(), b64(KEY).encode()]})
        assert found.pop(file, None) == ["the token", "the key"], f"the check itself: FILE is not found: {found}"
        found = {at: its for at, its in found.items() if not at.startswith((f"{SETTINGS}/", f"{stack.checkout}/", "/run/claude-sandbox-stack/credentials/"))}  # where this test laid them, its own sources, and the place at which root's program has the stack's volume mounted for the credentials service
        assert not found, f"SEC-137: also in {found}"
        assert TOKEN not in stack.sh("journalctl --no-pager -o cat; true") + done.said, "SEC-137: the token is in the journal, or printed"
        there = [n for n in names(stack) if stack.run(f"docker exec {n} grep -rqsF -- {TOKEN} /tmp /run").status == 0]
        assert not there, f"SEC-137: the token is in {there}"
    finally:
        stack.sh(f"rm -f {shlex.quote(file)}")


@pytest.mark.parametrize("how", ["removed", "renamed"])
def test_CFG_31_CFG_30_what_is_exported_after_an_authentication_with_a_file_went_can_be_imported(stack, how):
    """CFG-31, CFG-30: `app`, which has a key, is removed, or saved under another name, as the web UI saves it: the export then has no file of an authentication that it does not have, nor the key of the one removed, and its import is taken, here and where nothing was entered."""
    before = exported(stack.h)
    assert before["authentication-files"].get("app"), "the check itself: `app` has no file"
    try:
        left = {"tok": {**before["authentications"]["tok"], "token": MASKED}, **({"moved": before["authentications"]["app"]} if how == "renamed" else {})}
        assert "ok" in (said := asked(stack.h, "credentials", "settings", save="auth", value=left)), f"USR-19: {said}"
        after = exported(stack.h)
        stray = set(after["authentication-files"]) - set(after["authentications"])
        assert not stray, f"CFG-31: it has the files of {stray}, of which it has no authentication"
        assert how == "removed" or after["authentication-files"] == {"moved": before["authentication-files"]["app"]}, "CFG-31: the authentication's file did not go with it to its new name"
        assert how == "renamed" or b64(KEY) not in json.dumps(after), "CFG-31: the key of an authentication that was removed is in it"
        done = imported(stack.h, after)
        assert done.status == 0 and exported(stack.h) == after, f"CFG-30: here: exit status {done.status}: {done.said[-1500:]}"
        stack.docker("stop", "claude-sandbox-sandbox-1", "claude-sandbox-credentials-1")
        stack.sh(f"find {KEPT}/state/credentials -mindepth 1 -maxdepth 1 ! -name 'signing*' -exec rm -r {{}} + ; rm -rf {KEPT}/state/sessions/settings")
        assert "result" in stack.ask("stack.up")
        answering(stack)
        done = imported(stack.h, after)
        assert done.status == 0 and exported(stack.h) == after, f"CFG-31: on a machine without settings: exit status {done.status}: {done.said[-1500:]}"
    finally:
        imported(stack.h, before)
        put_back(stack.h, before)


# --- CFG-30 ------------------------------------------------------------------------------------------------------------------------------

def test_CFG_31_CFG_30_an_import_on_a_machine_without_settings_gives_the_same(stack):
    """CFG-31, CFG-30: what the sandbox and the credentials service keep of what was entered is gone, as on a machine that is set up anew: nothing is entered. The export of before is imported: exit status 0, and an export then is the one of before; a driver reads the same project."""
    before = exported(stack.h)
    stack.docker("stop", "claude-sandbox-sandbox-1", "claude-sandbox-credentials-1")
    stack.sh(f"rm -rf {KEPT}/state/sessions/settings {KEPT}/state/credentials/authentications {KEPT}/state/credentials/authentication-files")
    assert "result" in stack.ask("stack.up")
    answering(stack)
    empty = exported(stack.h)
    assert not empty["projects"] and not empty["authentications"] and not empty["authentication-files"], f"the check itself: it is all there still: {sorted(empty['projects'])}"
    done = imported(stack.h, before)
    assert done.status == 0, f"CFG-30: exit status {done.status}: {done.said[-2000:]}"
    assert exported(stack.h) == before, "CFG-31: an export after it is another"
    assert asked(stack.h, "sandbox", "settings", read=f"project:{PROJECT}") == {"ok": before["projects"][PROJECT]}, "CFG-30: a driver reads something else"


def test_CFG_30_what_the_file_names_takes_the_place_of_the_one_there_and_all_else_stays(stack):
    """CFG-30: FILE has one project of two, one new, another secret for one authentication, `(saved, not shown)` for another's, and nothing else: these are as FILE has them, the secret that is saved stays, everything it does not name is as it was; one line is printed for each thing, without its content; exit status 0."""
    before = exported(stack.h)
    new = {"projects": {"second": {**before["projects"]["second"], "repo": "https://github.com/o/another.git"}, "third": {"group": GROUP}},
           "authentications": {"tok": {"type": "claude-token", "token": MASKED}, "other": {"type": "claude-token", "token": "of-another-token"}}}
    done = imported(stack.h, new)
    assert done.status == 0, f"CFG-30: exit status {done.status}: {done.said[-2000:]}"
    for name in ("project second", "project third", "authentication tok", "authentication other"):
        assert len(re.findall(rf"(?m)^.*(?<![\w/-]){name}(?![\w/-]).*$", done.said)) == 1, f"CFG-30: no line, or more than one, for {name}: {done.said}"
    assert "of-another-token" not in done.said and TOKEN not in done.said and "another.git" not in done.said, f"CFG-30: content is printed: {done.said}"
    wanted = {**before, "projects": {**before["projects"], **new["projects"]}, "authentications": {**before["authentications"], "other": new["authentications"]["other"]}}
    after = exported(stack.h)
    assert after == wanted, f"CFG-30: {[k for k in EXPORT if after[k] != wanted[k]]} are not as they should be"
    put_back(stack.h, before)


def put_back(host, before: dict) -> None:
    """What an import only adds to (a project, an authentication there was not) taken out again, as a driver does it."""
    for name in set(exported(host)["projects"]) - set(before["projects"]):
        assert "ok" in asked(host, "sandbox", "settings", remove=f"project:{name}")
    assert "ok" in asked(host, "credentials", "settings", save="auth", value={n: {k: MASKED if k == "token" else v for k, v in its.items()} for n, its in before["authentications"].items()})


# --- CFG-32 ------------------------------------------------------------------------------------------------------------------------------

WRONG = {
    "a project of a group there is not": ({"projects": {"q": {"group": "nobodys"}}}, ["q", "nobodys"]),
    "a setting that nobody declares": ({"settings": {"groups": [GROUP], "of-nobody": 1}}, ["of-nobody"]),
    "a value of another type": ({"projects": {"q": {"group": GROUP, "plugins": {"dev-server": {"port": "eighty"}}}}}, ["q", "port"]),
    "an authentication of no type there is": ({"authentications": {"odd": {"type": "of-nobody", "key": "of-a-secret"}}}, ["odd"]),
    "a secret that is not saved": ({"authentications": {"lost": {"type": "claude-token", "token": MASKED}}}, ["lost"]),
    "authentications that are a list": ({"authentications": [{"type": "claude-token"}]}, ["authentications"]),
    "a credential that rests on the host": ({"authentications": {"cloud": {"type": "gcp-service-account", "serviceAccount": "x@p.iam.gserviceaccount.com"}},
                                             "authentication-files": {"cloud": {"credentialFile": b64(json.dumps(OF_THE_HOST["a file"][0]))}}}, ["cloud", OF_THE_HOST["a file"][1]]),
    "a file that is no base64": ({"authentication-files": {"app": {"privateKeyFile": "-----BEGIN"}}}, ["app"]),
    "a file of no authentication there is": ({"authentication-files": {"nosuch": {"privateKeyFile": b64(KEY)}}}, ["nosuch"]),
    "a project's name that leads elsewhere": ({"projects": {"../../roles": {"group": GROUP}}}, ["../../roles"]),
    "a part that an export has not": ({"projects": {}, "logins": {"claude": "x"}}, ["logins"]),
    "a role of more than 640 KiB": ({"roles": {"big": {"briefing": "x" * (641 << 10)}}}, ["roles"]),
}


@pytest.mark.parametrize("name", ["..", "a..b", "n" * 201, "my app", "-app"], ids=["two dots", "two dots within", "201 characters", "a space", "a dash first"])
def test_CFG_32_AUTH_47_an_authentications_name_that_cannot_be_kept_has_nothing_written_at_all(stack, name):
    """CFG-32, AUTH-47: FILE has, beside a project, this machine's settings and an authentication that are as they should be, one whose name with its file the storage does not take: exit status 1, naming it, and not one of the others is there: everything is as it was."""
    before = exported(stack.h)
    said = f"{name[:40]}"
    done = imported(stack.h, {"settings": {**before["settings"], "groups": [*before["settings"]["groups"], "of-the-import"]}, "projects": {"of-the-import": {"group": GROUP}},
                              "authentications": {"a-good-one": {"type": "claude-token", "token": "x"}, name: {"type": "github-app", "appId": "1"}},
                              "authentication-files": {"app": {"privateKeyFile": b64("another key")}, name: {"privateKeyFile": b64(KEY)}}})
    after = exported(stack.h)
    if after != before:
        put_back(stack.h, before)
    assert after == before, f"CFG-32: written all the same: {[k for k in EXPORT if after.get(k) != before[k]]} are others; exit status {done.status}: {done.said[-800:]}"
    assert done.status == 1 and said in done.said and KEY not in done.said, f"CFG-32: exit status {done.status}: {done.said[-1500:]}"


def test_AUTH_47_CFG_30_an_authentication_without_a_file_is_imported_under_any_name(stack):
    """AUTH-47: no other entry is refused for its name: one whose type requires no file, under names that no file could have: imported, and exported again."""
    before = exported(stack.h)
    more = {name: {"type": "claude-token", "token": "x"} for name in ("my token", "a..b", "-t", "n" * 201)}
    try:
        done = imported(stack.h, {"authentications": {**before["authentications"], **more}, "authentication-files": before["authentication-files"]})
        assert done.status == 0, f"AUTH-47: exit status {done.status}: {done.said[-1500:]}"
        assert exported(stack.h)["authentications"] == {**before["authentications"], **more}
    finally:
        put_back(stack.h, before)


@pytest.mark.parametrize("which", WRONG)
def test_CFG_32_a_file_with_one_thing_that_no_save_would_take_changes_nothing(stack, which):
    """CFG-32: FILE has one thing that a save in the web UI would refuse, or is not of an export's form, beside a good project, which comes first: exit status 1, a message that names what is at fault, no secret among it, and nothing is another, the good one among it."""
    before = exported(stack.h)
    what, named = WRONG[which]
    done = imported(stack.h, {**what, "projects": {"a-good-one": {"group": GROUP}, **what.get("projects", {})}})
    lacking = [n for n in named if n not in done.said]
    assert done.status == 1 and not lacking and "Traceback" not in done.said, f"CFG-32: {which}: exit status {done.status}, without {lacking}: {done.said[-2000:]}"
    assert "of-a-secret" not in done.said and b64(KEY)[:40] not in done.said, f"CFG-32: a secret is said: {done.said[-1500:]}"
    assert exported(stack.h) == before, f"CFG-32: {which}: refused, and something is another"


def test_CFG_32_each_thing_at_fault_is_named(stack):
    """CFG-32: three things at fault in one FILE, of the sandbox service's and of the credentials service's: each is named."""
    done = imported(stack.h, {"projects": {"stray": {"group": "nobodys"}}, "settings": {"groups": [GROUP], "of-nobody": 1}, "authentications": {"lost": {"type": "claude-token", "token": MASKED}}})
    lacking = [n for n in ("stray", "of-nobody", "lost") if n not in done.said]
    assert done.status == 1 and not lacking, f"CFG-32: exit status {done.status}, without {lacking}: {done.said[-2000:]}"


# --- SEC-136, SEC-123 ------------------------------------------------------------------------------------------------------------------------

CALLS = """import json, os, socket, sys
said = {}
for at in sys.argv[1:]:
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(20)
            s.connect(at)
            s.sendall(b'{"v": 1, "op": "stack.export", "args": {}}\\n')
            said[at] = json.loads(s.makefile("rb").readline() or b"null")
    except OSError as e:
        said[at] = str(e)
print(json.dumps(said))
"""
# Every service that this container reaches, as the caller whose token it has: which of its ops speaks of an export.
OPS = """import json, sys
sys.path.insert(0, "/opt/claude-sandbox/src")
from interfaces.service.host.client import Client
print(json.dumps({name: sorted(Client(name).hello()["ops"]) for name in sys.argv[1:]}))
"""


def test_SEC_136_SEC_123_no_container_and_no_other_user_can_call_the_export(stack):
    """SEC-136, SEC-123: NAME has an answer to `stack.export` on the stack's own socket. OTTO does not open it; in no container of the stack is it to be reached; and on the broker's, which the sandbox service alone has, it is refused, with no secret in the answer. No service has an op that is called so, and what the two that keep it answer a driver has no secret in it (SEC-126)."""
    said = stack.ask("stack.export")
    assert "result" in said and TOKEN in json.dumps(said), f"STK-08: NAME is answered {str(said)[:800]}"
    assert stack.ask("stack.export", who=OTTO).get("unreached") is True, "SEC-123: OTTO opens the socket"
    for name in names(stack):
        done = stack.run(shlex.join(["docker", "exec", "-i", name, "python3", "-I", "-", STACKS, SOCKET]), input=CALLS)
        assert done.status == 0, f"the check itself: {name}: {done.said}"
        found = json.loads(done.said)
        assert isinstance(found[STACKS], str), f"SEC-136: {name} reaches the stack's socket"
        assert isinstance(found[SOCKET], str) or found[SOCKET].get("refused") is True and TOKEN not in json.dumps(found[SOCKET]), f"SEC-136: {name} is answered {str(found[SOCKET])[:500]}"
    ops = json.loads(stack.sh(shlex.join(["docker", "exec", "-i", stack_host.DRIVER, "/opt/venv/bin/python", "-", "sandbox", "credentials", "agent", "plugin-data"]), input=OPS))
    assert not [(name, op) for name, its in ops.items() for op in its if "export" in op or "import" in op], f"SEC-136: {ops}"
    text = json.dumps([asked(stack.h, "credentials", "settings", read="auth"), asked(stack.h, "sandbox", "settings", read="system")])
    assert MASKED in text and TOKEN not in text and b64(KEY)[:60] not in text, f"SEC-126: {text[:800]}"


# --- CFG-29 ------------------------------------------------------------------------------------------------------------------------------------

EVENTS = {"another ./install.sh": lambda h: h.install(), "their containers made anew": lambda h: [h.ask("stack.restart", container=n) for n in ("sandbox", "credentials", "jobs")], "a boot": lambda h: h.reboot()}


@pytest.mark.parametrize("event", EVENTS)
def test_CFG_29_AUTH_01_what_was_entered_is_there_after(stack, event):
    """CFG-29, AUTH-01, AUTH-03: after another ./install.sh, after the containers that keep it were made anew, after a boot: an export holds all that it held before; and nothing that lies in the settings directory of NAME's home, changed meanwhile, has come into it (USR-01)."""
    before = exported(stack.h)
    stack.sh(f"cp -a {SETTINGS} {HOME}/aside && echo '{{\"group\": \"{GROUP}\", \"repo\": \"https://github.com/o/of-the-home.git\"}}' >{SETTINGS}/projects/{PROJECT}.json", user=NAME)
    try:
        EVENTS[event](stack.h)
        answering(stack.h, 180)
        assert exported(stack.h) == before, f"CFG-29: after {event} it is another"
    finally:
        stack.sh(f"rm -rf {SETTINGS} && mv {HOME}/aside {SETTINGS}", user=NAME)
