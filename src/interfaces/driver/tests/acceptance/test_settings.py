"""Acceptance tests of what the user has entered as a driver reads and saves it (REQUIREMENTS.md: CFG-29, USR-19, AUTH-03, AUTH-20, AUTH-28; SECURITY.md: SEC-48, SEC-126, SEC-129), step 6.2 of stage 6: a driver asks
the sandbox service for the settings and the credentials service for the authentications and their files; each has the stack's executor check what is to be saved, and keeps it.

What is asked and answered is entered.py's: `{"read": what}`, `{"save": what, "value"}`, `{"remove": what}` and `{"file": [entry, field], "data": base64}`, what being
`system`, `groups`, `group:<name>`, `projects`, `project:<name>` or `roles`, and of the credentials service `auth` and `file:<entry>/<field>`. Seen from outside: the two services and the real
executor in a HOME of the test's (`files`): what is asked of them, what they answer from then on, and what they keep in the storage port's collections."""
import base64
import json
import os
import threading
import time

import pytest

from acceptance import entered
from acceptance.planning import texts
from acceptance.checkout import stood_in
from acceptance.services import EXECUTORS_LINES, SANDBOX, Daemon, UsersExecutor, holds, stand_in_docker, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

KINDS = {"bad_request", "refused", "not_found", "conflict", "too_large", "timeout", "failed"}  # SVC-18, but for unknown_op: there is the op
MASKED = "(saved, not shown)"
KIB = 1 << 10
KEY, TOKEN = "ak-5ecret-of-key", "sk-ant-5ecret-of-tok"
BODY = "MIIEsecretbytes-of-the-key"
PEM = f"-----BEGIN RSA PRIVATE KEY-----\n{BODY}\n-----END RSA PRIVATE KEY-----\n".encode()
TYPES = {"a-key": {"required": ["key"], "optional": [], "secrets": ["key"]}, "an-app": {"required": ["appId", "privateKeyFile"], "optional": [], "secrets": []},
         "a-cloud": {"required": ["account"], "optional": ["credentialFile"], "secrets": []}}
AUTH = {"tok": {"type": "an-agent-token", "token": TOKEN}, "key": {"type": "a-key", "key": KEY}, "coder": {"type": "an-app", "appId": "123"}}
CONTENT = {
    "system": {"groups": ["g", "h"], "agents": {"an-agent": {"profiles": [{"name": "p", "auth": "tok", "agentVersion": "1.2.3"}]}}},
    "group:g": {"agentProfile": "p", "branchPrefix": "team"},
    "project:p": {"group": "g", "repo": "https://github.com/o/p.git"},
    "project:q": {"group": "g"},
    "roles": {"r": {"label": "Reviewer", "briefing": "Be thorough."}},
}
# Another content of each, as good as the one there; of `auth`, one that a driver would save: with what it was shown for each secret.
OTHER = {
    "system": {**CONTENT["system"], "groups": ["g", "h", "i"]},
    "group:g": {"agentProfile": "p", "branchPrefix": "others"},
    "project:p": {"group": "h", "repo": "https://github.com/o/other.git"},
    "roles": {**CONTENT["roles"], "coder": {"description": "Writes it."}},
    "auth": {"tok": {"type": "an-agent-token", "token": MASKED}, "key": {"type": "a-key", "key": "ak-another"}, "coder": {"type": "an-app", "appId": "456"}},
}
SAVED = {**OTHER, "auth": {**OTHER["auth"], "tok": AUTH["tok"]}}


def of_the_credentials(what: dict) -> bool:
    """Whether what is asked is the credentials service's to answer: the authentications and their files."""
    named = what.get("read") or what.get("save") or what.get("remove") or ""
    return "file" in what or named == "auth" or str(named).startswith("file:")


class Files:
    """`.ask(**what)` the answer of the service that keeps it; `.ok(**what)` its result; `.error(**what)` its error; `.held(what)` what is kept of it, `.all()` everything, as the storage port has it;
    `.executor` the stack's, `.service` the sandbox service's daemon, `.credentials` the credentials service's."""

    def __init__(self, home, service, credentials, executor):
        self.home, self.service, self.credentials, self.executor = home, service, credentials, executor

    def ask(self, **what):
        return (entered.authentications if of_the_credentials(what) else entered.settings)(self.home, **what)

    def laid(self) -> "Files":
        """What the tests begin with, entered."""
        for what in ("auth", "system", "roles", "group:g", "project:p", "project:q"):
            self.ok(save=what, value=AUTH if what == "auth" else CONTENT[what])
        self.ok(file=["coder", "privateKeyFile"], data=base64.b64encode(PEM).decode())
        return self

    def ok(self, **what):
        said = self.ask(**what)
        assert isinstance(said, dict) and "ok" in said, f"USR-19: {str(what)[:200]} is answered {str(said)[:1500]}"
        return said["ok"]

    def error(self, **what) -> dict:
        said = self.ask(**what)
        error = said.get("error") if isinstance(said, dict) else None
        assert isinstance(error, dict), f"USR-19: {str(what)[:200]} is answered {str(said)[:800]}, not refused"
        assert error.get("kind") in KINDS and error.get("message", "").strip(), f"USR-19: {str(what)[:200]}: no kind or no message says why: {str(error)[:800]}"
        return error

    def held(self, what: str):
        service, collection = ("credentials", "authentications") if what == "auth" else ("sandbox", "settings")
        found = entered.store(self.home, service).ask("record.get", {"collection": collection, "key": ["authentications" if what == "auth" else what.replace(":", "/")]})
        return found and found["value"]

    def key(self) -> bytes | None:
        """The file of the authentication `coder`, as it is kept."""
        port = entered.store(self.home, "credentials")
        return next((data for field in ("privateKeyFile", "privateKey") if (data := port.ask("blob.get", {"collection": "authentication-files", "key": ["coder", field]})) is not None), None)

    def all(self) -> dict:
        settings = entered.store(self.home, "sandbox").ask("record.list", {"collection": "settings"})
        kept = entered.store(self.home, "credentials").ask("record.list", {"collection": "authentications"})
        return {**{"/".join(r["key"]): r.get("value") for r in [*settings, *kept]}, "the file": self.key()}


@pytest.fixture
def sandbox_service(home, tmp_path):
    copy = stood_in(tmp_path / "checkout")
    copy.plugin("types", {"name": "types", "description": "Types of its own.", "scope": "project", "priority": 90, "settings": [], "authTypes": TYPES})
    with stand_in_docker() as env:
        d = Daemon(home, {**os.environ, "HOME": str(home), **env}, name=SANDBOX[1], folder=SANDBOX[0], root=copy.root)
        yield d.start()
        d.stop()


@pytest.fixture
def credentials(home, sandbox_service):
    d = Daemon(home, {**os.environ, "HOME": str(home)}, root=sandbox_service.root)
    yield d.start()
    d.stop()


@pytest.fixture
def nothing_yet(home, sandbox_service, credentials):
    """Two services that keep nothing yet."""
    executor = UsersExecutor(home, {"PATH": os.environ["PATH"], "HOME": str(home)}, root=sandbox_service.root).start()
    yield Files(home, sandbox_service, credentials, executor)
    executor.stop()


@pytest.fixture
def files(nothing_yet):
    """The services with the test's settings and authentications in them, from the first request a test makes on: what stands in the way is a test's to say, and no fixture's."""
    first, asks = [], nothing_yet.ask

    def ask(**what):
        if not first:
            first.append(True)
            nothing_yet.laid()
        return asks(**what)
    nothing_yet.ask = ask
    return nothing_yet


def numbers(value) -> list:
    if isinstance(value, dict):
        return [n for one in value.values() for n in numbers(one)]
    return [n for one in value for n in numbers(one)] if isinstance(value, list) else [value] if isinstance(value, (int, float)) and not isinstance(value, bool) else []


def entries(value, names: set) -> dict:
    """The authentications in what `auth` is answered with: the object that has each of them by its name."""
    looking = [value]
    while looking:
        one = looking.pop()
        if isinstance(one, dict) and names <= set(one) and all(isinstance(one[n], dict) and "type" in one[n] for n in names):
            return one
        looking += one.values() if isinstance(one, dict) else one if isinstance(one, list) else []
    raise AssertionError(f"USR-19: no object with the authentications {sorted(names)} in {str(value)[:1500]}")


def nothing(said) -> bool:
    """Whether the reading of what is not there is answered as that."""
    return "ok" in said and not said["ok"] or said.get("error", {}).get("kind") == "not_found"


def no_secret(said, *more) -> None:
    text = json.dumps(said)
    for secret in (KEY, TOKEN, BODY, *more):
        assert not holds(text, secret), f"SEC-126: a driver is answered with {secret!r}: {text[:1500]}"


# --- who may ask (SEC-129, SVC-27) ---------------------------------------------------------------------------------------------------------

def test_SEC_129_USR_19_the_settings_and_the_authentications_are_the_drivers_alone_to_ask_for(files):
    """SEC-129, SVC-27: the op `settings` of the two services declares the driver as its one caller; a plugin's and an agent's code, of a run and without one, a run's container, one beside it, a run's executor and a session's holder
    are refused it, naming the caller and the op, whether they read or save, and nothing is saved."""
    files.ok(read="project:p")
    before, run = files.all(), "0a1b2c-1a2b3c4d"
    for daemon, asking, asked in ((files.service, entered.settings, ({"read": "project:p"}, {"save": "group:g", "value": OTHER["group:g"]})),
                               (files.credentials, entered.authentications, ({"read": "auth"}, {"save": "auth", "value": {}}))):
        with daemon.wire() as w:
            ops = w.call("hello")["ok"]["ops"]
        assert "settings" in ops and ops["settings"]["callers"] == ["driver"], f"SEC-129: the {daemon.service} service's op `settings`: {ops.get('settings')}"
        for who in (f"plugin:a-plugin@{run}", f"agent:an-agent@{run}", "plugin:a-plugin", "agent:an-agent", f"container@{run}", f"sibling@{run}", f"executor@{run}", "executor", "holder@0a1b2c3d"):
            for what in asked:
                said = asking(files.home, who, **what)
                assert said.get("error", {}).get("kind") == "refused" and who in said["error"]["message"] and "settings" in said["error"]["message"], f"SEC-129: {who} is answered {str(said)[:800]}"
    assert files.all() == before, "SEC-129: something was saved for one who may not"


# --- read ------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("what", CONTENT)
def test_USR_19_CFG_29_a_driver_reads_what_was_saved_and_reads_it_after_a_restart_too(files, what):
    """USR-19, CFG-29: this machine's settings, a project group's, a project's and the roles are answered as they were saved, and once another is saved, as that; the same after the services were started again; and the sandbox service
    keeps them through the storage port, in its collection `settings`."""
    assert files.ok(read=what) == CONTENT[what], f"USR-19: {what}"
    files.ok(save=what, value=OTHER.get(what, {"group": "h"}))
    for again in (False, True):
        if again:
            for daemon in (files.service, files.credentials):
                daemon.stop()
                daemon.start()
        assert until(lambda: files.ask(read=what).get("ok") == OTHER.get(what, {"group": "h"}), 15), f"CFG-29: {what}: {files.ask(read=what)}"
    assert files.held(what) == OTHER.get(what, {"group": "h"}), f"CFG-29: the storage port's collection `settings` has of {what} {files.held(what)}"


@pytest.mark.parametrize("name", ["müller", "a.b-c_d", "2nd"])
def test_CFG_29_a_project_of_any_name_that_a_save_takes_is_there_after_a_restart(files, name):
    """CFG-29, CFG-21: a project's name may have letters of any alphabet: saved, read, listed, and there after a restart."""
    files.ok(save=f"project:{name}", value={"group": "g"})
    files.service.stop()
    files.service.start()
    assert until(lambda: files.ask(read=f"project:{name}").get("ok") == {"group": "g"}, 15), f"CFG-29: {files.ask(read=f'project:{name}')}"
    assert name in files.ok(read="projects")


def test_USR_19_a_driver_reads_which_projects_and_project_groups_there_are(files):
    """USR-19: `projects` names each project there is, one saved since among them, with the group its file names, and `groups` each project group that this machine's settings define."""
    assert files.ok(read="projects") == {"p": "g", "q": "g"} and {"g", "h"} == set(files.ok(read="groups"))
    files.ok(save="project:later", value={"group": "h"})
    files.ok(remove="project:q")
    assert files.ok(read="projects") == {"p": "g", "later": "h"}


def test_USR_19_what_is_not_there_is_answered_as_that(nothing_yet):
    """USR-19, CFG-29: on a machine where nothing was entered yet everything is answered as nothing, or `not_found`, and the first of each may be saved."""
    for what in ("system", "roles", "groups", "projects", "group:h", "project:nosuch"):
        assert nothing(said := nothing_yet.ask(read=what)), f"USR-19: {what} with nothing there: {said}"
    said = nothing_yet.ok(read="auth")
    assert not said["config"] and not said["files"], f"USR-19: `auth` with nothing there: {said}"
    nothing_yet.laid()
    assert nothing_yet.ok(read="project:p") == CONTENT["project:p"]


# --- the authentications, read (SEC-126) ------------------------------------------------------------------------------------

def test_SEC_126_AUTH_13_AUTH_21_the_authentications_are_read_without_a_secret_and_their_files_with_what_they_are_alone(files):
    """SEC-126: each authentication is there with its fields, `(saved, not shown)` in the place of each secret's value; of a file in place, its kind, its size and when it was put there; and no byte of a secret or of the file."""
    began = time.time()
    said = files.ok(read="auth")
    no_secret(said)
    found = entries(said, set(AUTH))
    assert found["key"]["key"] == found["tok"]["token"] == MASKED and found["coder"]["appId"] == "123", f"SEC-126: {found}"
    assert len(PEM) in numbers(said), f"the file's size, {len(PEM)}, is not said: {str(said)[:1500]}"
    assert any(began - 5 <= n <= time.time() + 1 for n in numbers(said)), f"when the file was put there is not said: {str(said)[:1500]}"
    assert any("RSA" in t for t in texts(said)), f"the file's kind is not said: {str(said)[:1500]}"


@pytest.mark.parametrize("value", [{"key": KEY}, {"key": [KEY]}, {"key": None}], ids=["a text", "a list", "nothing"])
def test_AUTH_28_what_is_no_object_of_entries_is_refused_saying_so_and_nothing_of_it(files, value):
    """AUTH-28, SEC-126: what is saved as the authentications has an entry that is no object: refused with a message that says so, and nothing of what it holds; the authentications stay."""
    files.ok(read="auth")
    before = files.all()
    error = files.error(save="auth", value=value)
    no_secret(error)
    assert "object" in error["message"] or "key" in error["message"], f"AUTH-28: {error}"
    assert files.all() == before


# --- saved ------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("what", OTHER)
def test_USR_19_a_save_is_kept_whole_and_changes_nothing_else(files, what):
    """USR-19: what is saved is read from then on and is what the service keeps, and nothing else that is kept has changed; nothing of it is in the user's home but where the services keep their state."""
    files.ok(read=what)
    before = files.all()
    files.ok(save=what, value=OTHER[what])
    assert files.held(what) == SAVED[what], f"USR-19: {what}"
    after = files.all()
    assert {p for p in {*before, *after} if before.get(p) != after.get(p)} == {"authentications" if what == "auth" else what.replace(":", "/")}, f"USR-19: {what}: more than it is another"
    assert (entries(files.ok(read=what), set(AUTH))["coder"]["appId"] if what == "auth" else files.ok(read=what)) == ("456" if what == "auth" else OTHER[what])
    elsewhere = [str(p) for p in files.home.rglob("*") if p.is_file() and not str(p.relative_to(files.home)).startswith(".local/state/") and p.name != "environment"]
    assert not elsewhere, f"USR-01: files in the user's home: {elsewhere}"


def test_USR_19_what_is_removed_is_gone_and_the_others_stay(files):
    """USR-19: a project, a role and an authentication's file removed are there no more, after a restart too, and the others are as they were."""
    files.ok(remove="project:p")
    files.ok(remove="role:r")
    files.ok(remove="file:coder/privateKeyFile")
    for daemon in (files.service, files.credentials):
        daemon.stop()
        daemon.start()
    assert until(lambda: files.ask(read="projects").get("ok") == {"q": "g"}, 15), f"USR-19: {files.ask(read='projects')}"
    assert not files.ok(read="roles") and not files.ok(read="auth")["files"] and files.key() is None
    assert files.error(remove="project:p")["kind"] == "not_found" and files.ok(read="system") == CONTENT["system"]


def test_AUTH_13_SEC_48_SEC_126_a_secret_saved_as_it_was_shown_stays_and_none_is_answered_of_a_new_one(files):
    """SEC-48, SEC-126, USR-19: an entry saved with `(saved, not shown)` for its secret keeps the one it has; one typed anew is saved and not shown again; a new entry with it, for which there is none saved, is refused, naming it and the field, and
    all stays as it is."""
    typed = "ak-typed-just-now"
    files.ok(read="auth")
    no_secret(files.ask(save="auth", value={**AUTH, "tok": {"type": "an-agent-token", "token": MASKED}, "key": {"type": "a-key", "key": typed}}), typed)
    assert files.held("auth") == {**AUTH, "key": {"type": "a-key", "key": typed}}
    said = files.ok(read="auth")
    no_secret(said, typed)
    before = files.all()
    error = files.error(save="auth", value={**entries(said, set(AUTH)), "renamed": {"type": "a-key", "key": MASKED}})
    no_secret(error, typed)
    assert "renamed" in error["message"] and "key" in error["message"] and files.all() == before, f"SEC-48: {error}"


# CFG-19: a project's file names no group, or one there is not
REFUSED = {  # what is saved, and what the refusal has to name
    "a-project-of-no-group": ("project:p", {"group": "nosuch"}, "nosuch"),
    "a-project-without-a-group": ("project:p", {"repo": "https://github.com/o/p.git"}, "group"),
    "a-setting-of-another-type": ("group:g", {"branchPrefix": 7}, "branchPrefix"),
    "a-setting-of-another-file": ("group:g", {"repo": "https://github.com/o/p.git"}, "repo"),
    "groups-that-are-none": ("system", {**CONTENT["system"], "groups": "g"}, "groups"),
    "a-role-with-what-is-none-of-its": ("roles", {"r": {"nonsense": 1}}, "nonsense"),
    "an-authentication-of-no-type": ("auth", {**OTHER["auth"], "odd": {"type": "no-such-type", "key": "x"}}, "odd"),
    "an-authentication-named-that-is-none": ("system", {**CONTENT["system"], "agents": {"an-agent": {"profiles": [{"name": "p", "auth": "no-such-entry"}]}}}, "no-such-entry"),
}


@pytest.mark.parametrize("key", REFUSED)
def test_USR_19_CFG_19_a_save_that_does_not_fit_what_is_declared_is_refused_saying_why(files, key):
    """USR-19 (ARCHITECTURE.md: a value is checked against its declaration by the job): why it could not be saved is what the driver is answered, no secret in it, and all is as it was. CFG-19: a project that names no group, or none there is."""
    what, value, named = REFUSED[key]
    files.ok(read=what)
    before = files.all()
    error = files.error(save=what, value=value)
    no_secret(error)
    assert named in error["message"], f"USR-19: {key}: {named!r} is not named: {error}"
    assert files.all() == before, f"USR-19: {key}: something was saved"


# --- an authentication's file (AUTH-20) ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("there", [True, False], ids=["one-is-there", "none-is-there"])
def test_USR_19_AUTH_20_AUTH_03_an_authentications_file_is_kept_for_its_entry_and_field(files, there):
    """USR-19, AUTH-20, AUTH-03: the file is kept for its entry and field, in place of the one there was; the entry itself has no value for it; SEC-93: the user alone may read what is kept; and no byte of it comes back."""
    if not there:
        files.ok(remove="file:coder/privateKeyFile")
    body = "MIIEanotherkeysbytes"
    data = PEM.replace(BODY.encode(), body.encode())
    no_secret(files.ok(file=["coder", "privateKeyFile"], data=base64.b64encode(data).decode()), body)
    assert files.key() == data and "privateKeyFile" not in files.held("auth")["coder"]
    said = files.ok(read="auth")
    no_secret(said, body)
    assert len(data) in numbers(said), f"its size is not said: {str(said)[:1500]}"
    state = files.home / ".local/state/claude-sandbox/credentials"
    loose = [str(p) for p in state.rglob("*") if p.is_file() and p.stat().st_mode & 0o077 and state.stat().st_mode & 0o077]
    assert not loose, f"SEC-93: others may read {loose}"


@pytest.mark.parametrize("how", ["removed", "renamed"])
def test_AUTH_03_CFG_31_an_authentication_that_goes_leaves_no_file_behind(files, how):
    """AUTH-03, CFG-31: an authentication with a file is removed, or saved under another name: nothing is kept under the name that is gone, no file is shown for it, and a new authentication of that name has none; the same after a restart. One that is renamed has its file under the new name (as the lead decided)."""
    rest = {name: entry for name, entry in OTHER["auth"].items() if name != "coder"}
    files.ok(read="auth")
    assert files.key() == PEM, "the check itself: the entry has no file"
    files.ok(save="auth", value={**rest, **({"moved": AUTH["coder"]} if how == "renamed" else {})})
    for again in (False, True):
        if again:
            files.credentials.stop()
            files.credentials.start()
        assert files.key() is None, f"AUTH-03: the file of an authentication that was {how} is kept still"
        shown = files.ok(read="auth")["files"]
        assert set(shown) == ({"moved"} if how == "renamed" else set()), f"AUTH-03: files are shown of {sorted(shown)}"
        moved = [entered.store(files.home, "credentials").ask("blob.get", {"collection": "authentication-files", "key": ["moved", field]}) for field in ("privateKeyFile", "privateKey")]
        assert (PEM in moved) == (how == "renamed"), "AUTH-03: the file did not go with its authentication to the new name"
    files.ok(save="auth", value={**rest, **({"moved": AUTH["coder"]} if how == "renamed" else {}), "coder": {"type": "an-app", "appId": "of-a-new-one"}})
    assert "coder" not in files.ok(read="auth")["files"], "AUTH-03: a new authentication has the file of one of before"


# --- the name of an authentication with a file (AUTH-47) -----------------------------------------------------------------------------------------------

NO_FILES_NAME = {"201 letters": "n" * 201, "a space": "my app", "a letter that is none of a to z": "müller", "a dot first": ".app", "a dash first": "-app", "two dots": "a..b", "a slash": "a/b", "a colon": "a:b"}


@pytest.mark.parametrize("which", NO_FILES_NAME)
def test_AUTH_47_an_entry_that_needs_a_file_is_refused_under_a_name_that_no_file_can_have_and_no_other_is(files, which):
    """AUTH-47: an entry whose type requires a file, saved under a name that is not 1 to 200 letters, digits, `.`, `_`, `-`, starts with `.` or `-`, or holds `..`: refused, naming the entry, and all is as it was. Entries of that name whose types require none are saved and read;
    a file uploaded for one of them, whose type may have one, is refused, naming the entry."""
    name = NO_FILES_NAME[which]
    files.ok(read="auth")
    before = files.all()
    said = files.error(save="auth", value={**OTHER["auth"], name: {"type": "an-app", "appId": "1"}})
    assert name[:40] in said["message"], f"AUTH-47: the entry is not named: {said}"
    assert files.all() == before, "AUTH-47: something of a save that was refused is kept"
    for entry in ({"type": "a-key", "key": "ak-of-this-one"}, {"type": "a-cloud", "account": "x"}):
        files.ok(save="auth", value={**OTHER["auth"], name: entry})
        assert files.held("auth")[name] == entry and name in entries(files.ok(read="auth"), {"tok", "key", "coder"}), "AUTH-47: an entry without a file is not kept under its name"
    before = files.all()
    said = files.error(file=[name, "credentialFile"], data=base64.b64encode(b"{}").decode())
    assert name[:40] in said["message"], f"AUTH-47: the entry is not named: {said}"
    assert files.all() == before and name not in files.ok(read="auth")["files"], "AUTH-47: something of a file that was refused is kept"


@pytest.mark.parametrize("name", ["n" * 200, "A.b_c-1", "7", "_x", "a.", "a.b.c-"], ids=["200 letters", "each kind", "a digit", "an underscore first", "a dot last", "single dots"])
def test_AUTH_47_an_entry_with_a_file_is_taken_under_each_name_that_a_file_can_have(files, name):
    """AUTH-47: 1 to 200 letters, digits, `.`, `_` and `-`, not starting with `.` or `-` and without `..`: the entry is saved, and its file is kept for it."""
    files.ok(save="auth", value={**OTHER["auth"], name: {"type": "an-app", "appId": "1"}})
    files.ok(file=[name, "privateKeyFile"], data=base64.b64encode(PEM).decode())
    assert name in files.ok(read="auth")["files"], "AUTH-47: its file is not shown"


# --- what is asked for and nothing else -----------------------------------------------------------------------------------------------------------

LEAD_OUT = {
    "read-the-authentications-as-a-project": {"read": "project:../auth"}, "read-the-authentications-as-a-group": {"read": "group:../auth"},
    "read-elsewhere": {"read": "project:../../../elsewhere/kept"}, "read-an-absolute-path": {"read": "project:{elsewhere}/kept"}, "read-an-entrys-file": {"read": "auth-files/coder/privateKey"},
    "save-the-authentications-as-a-group": {"save": "group:../auth", "value": {}}, "save-elsewhere": {"save": "group:../../../elsewhere/kept", "value": {}}, "save-an-absolute-path": {"save": "group:{elsewhere}/new", "value": {}},
    "save-a-hidden-name": {"save": "group:.hidden", "value": {}},
    "remove-the-authentications": {"remove": "project:../auth"}, "remove-elsewhere": {"remove": "project:../../../elsewhere/kept"},
    "an-entry-elsewhere": {"file": ["../../../../elsewhere", "privateKeyFile"], "data": "eA=="}, "an-entry-above": {"file": ["..", "privateKeyFile"], "data": "eA=="},
    "a-field-elsewhere": {"file": ["coder", "../../auth.jsonFile"], "data": "eA=="}, "a-field-that-is-no-file": {"file": ["coder", "appId"], "data": "eA=="},
}


@pytest.mark.parametrize("key", LEAD_OUT)
def test_USR_19_SEC_126_what_leads_out_of_its_place_is_refused_and_nothing_of_it_read_written_or_removed(files, key):
    """USR-19, SEC-126: a name that leads to another file of the settings directory, out of it, or to none of an authentication's files: an error, with nothing of what lies there, and all is as it was: a project's name does not
    read `auth.json` past the masking."""
    elsewhere = files.home / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "kept.json").write_text(json.dumps({"group": "of-elsewhere"}))
    files.ok(read="auth")
    before = files.all()
    asked = {k: v.replace("{elsewhere}", str(elsewhere)) if isinstance(v, str) else v for k, v in LEAD_OUT[key].items()}
    error = files.error(**asked)
    no_secret(error, "of-elsewhere")
    assert files.all() == before, f"USR-19: {key}: {[p for p in {*before, *files.all()} if before.get(p) != files.all().get(p)]}"


@pytest.mark.parametrize("asked", [{}, {"read": "nonsense"}, {"read": "group:"}, {"save": "projects", "value": {}}, {"save": "project:p"}, {"file": ["coder"], "data": "eA=="}, {"file": ["coder", "privateKeyFile"], "data": "no base64!"}],
                         ids=["nothing", "what-is-none", "a-group-without-a-name", "save-a-list", "save-nothing", "a-file-without-a-field", "no-base64"])
def test_USR_19_what_asks_for_nothing_there_is_is_refused_and_the_next_is_answered(files, asked):
    """USR-19: a request of no form there is gets an error, changes nothing, and has the next one answered as ever."""
    files.ok(read="project:p")
    before = files.all()
    files.error(**asked)
    assert files.all() == before
    assert files.ok(read="project:p") == CONTENT["project:p"]


# --- 640 KiB ------------------------------------------------------------------------------------------------------------------------------------

def test_USR_19_a_save_of_more_than_640_kib_is_too_large_and_one_of_less_is_saved(files):
    """USR-19: roles with a briefing of 600 KiB are saved and read; with one of 700 KiB the save is refused, `too_large`, and the file is as it was; so is an authentication's file of 700 KiB; and the next save is done."""
    most = {"r": {"briefing": "b" * (600 * KIB)}}
    files.ok(save="roles", value=most)
    assert files.held("roles") == most and files.ok(read="roles") == most
    before = files.all()
    assert files.error(save="roles", value={"r": {"briefing": "b" * (700 * KIB)}})["kind"] == "too_large"
    assert files.error(file=["coder", "privateKeyFile"], data=base64.b64encode(PEM + b"x" * (700 * KIB)).decode())["kind"] == "too_large"
    assert files.all() == before, "USR-19: a file is another after a save that was refused"
    files.ok(save="roles", value=CONTENT["roles"])
    assert files.held("roles") == CONTENT["roles"]


# --- the stack's executor, that does it (USR-04, JOB-06) -----------------------------------------------------------------------------------------

def test_USR_19_JOB_06_without_the_stacks_executor_a_save_fails_saying_so_and_the_next_is_done(files):
    """USR-19, JOB-06: with the stack's executor away nobody checks what is to be saved: a save of either service is answered `failed`, naming where the executor says more, and what is kept is as it was; with another connected it is saved."""
    files.ok(read="project:p")
    files.executor.stop()
    save = {"save": "project:p", "value": OTHER["project:p"]}
    # A request on its way as it goes is told that it may have been carried out (JOB-07): the service has noticed first.
    assert until(lambda: EXECUTORS_LINES in files.ask(**save).get("error", {}).get("message", ""), 60), f"JOB-06: {files.ask(**save)}"
    for asked in (save, {"save": "auth", "value": OTHER["auth"]}):
        error = files.error(**asked)
        assert error["kind"] == "failed" and EXECUTORS_LINES in error["message"], f"JOB-06: {error}"
    assert files.held("project:p") == CONTENT["project:p"] and files.held("auth") == AUTH
    files.executor.start()
    assert until(lambda: "ok" in files.ask(**save), 60), f"USR-19: {files.ask(**save)}"
    assert files.held("project:p") == OTHER["project:p"]


def test_USR_19_each_of_many_drivers_at_once_has_its_own_answer(files):
    """USR-19: 12 connections ask at once, each for a project of its own, read and saved in turn: each is answered what is that project's."""
    for n in range(12):
        files.ok(save=f"project:n{n}", value={"group": "g", "repo": f"https://github.com/o/n{n}.git"})
    wrong = []

    def one(n: int) -> None:
        for turn in range(4):
            said = files.ask(read=f"project:n{n}")
            if said.get("ok", {}).get("repo") != f"https://github.com/o/n{n}{'-' + str(turn) if turn else ''}.git":
                wrong.append((n, turn, said))
            saved = files.ask(save=f"project:n{n}", value={"group": "g", "repo": f"https://github.com/o/n{n}-{turn + 1}.git"})
            if "ok" not in saved:
                wrong.append((n, turn, saved))
    asking = [threading.Thread(target=one, args=(n,)) for n in range(12)]
    for t in asking:
        t.start()
    for t in asking:
        t.join(180)
    assert not wrong and not any(t.is_alive() for t in asking), f"USR-19: {wrong[:4]}"
