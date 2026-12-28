"""Acceptance tests of the settings as a driver reads and saves them (REQUIREMENTS.md › Services › A run's plan and the user's own files: USR-19, USR-04; SECURITY.md: SEC-126, SEC-129,
AUTH-13), step 5.5 of stage 5: a driver asks the sandbox service (its op `settings`), which has the user's executor do it (the worker `settings`), in the settings directory alone.

What is asked and answered is ARCHITECTURE.md's, The worker `settings`: `{"read": what}`, `{"save": what, "value"}`, `{"remove": what}` and `{"file": [entry, field], "data": base64}`, what being
`system`, `groups`, `group:<name>`, `projects`, `project:<name>`, `roles` or `auth`. The op takes what the worker takes, and answers what that prints. Seen from two sides:
- `files`: the sandbox service and the real executor over a settings directory of the test's: what is asked of the service, and what the files then are;
- `played`: the same service with an executor of the test's own in that one's place, which sees what the service has it do and answers whatever the test says.
What the document leaves open is taken either way: in what form `auth` is answered beside its entries (`texts`, `numbers`), and how the reading of a file that is not there is (`nothing`)."""
import base64
import json
import os
import stat
import threading

import pytest

from acceptance.planning import texts
from acceptance.checkout import stood_in
from acceptance.services import SANDBOX, Daemon, Executor, UsersExecutor, ask, holds, stand_in_docker, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

KINDS = {"bad_request", "refused", "not_found", "conflict", "too_large", "timeout", "failed"}  # SVC-18, but for unknown_op: there is the op
MASKED = "(saved, not shown)"
KIB = 1 << 10
KEY, TOKEN = "ak-5ecret-of-key", "sk-ant-5ecret-of-tok"
BODY = "MIIEsecretbytes-of-the-key"
PEM = f"-----BEGIN RSA PRIVATE KEY-----\n{BODY}\n-----END RSA PRIVATE KEY-----\n".encode()
PUT_THERE = 1_700_000_000  # 2023-11-14: when the entry's file was
TYPES = {"a-key": {"required": ["key"], "optional": [], "secrets": ["key"]}, "an-app": {"required": ["appId", "privateKeyFile"], "optional": [], "secrets": []}}
AUTH = {"tok": {"type": "an-agent-token", "token": TOKEN}, "key": {"type": "a-key", "key": KEY}, "coder": {"type": "an-app", "appId": "123"}}
CONTENT = {
    "system": {"groups": ["g", "h"], "agents": {"an-agent": {"mount": False, "profiles": [{"name": "p", "auth": "tok", "agentVersion": "1.2.3"}]}}},
    "group:g": {"agentProfile": "p", "branchPrefix": "team"},
    "project:p": {"group": "g", "repo": "https://github.com/o/p.git"},
    "project:q": {"group": "g"},
    "roles": {"r": {"label": "Reviewer", "briefing": "Be thorough."}},
}
PLACES = {"system": "settings.json", "group:g": "groups/g.json", "project:p": "projects/p.json", "project:q": "projects/q.json", "roles": "roles.json", "auth": "auth.json"}
# Another content of each, as good as the one there; of `auth`, one that a driver would save: with what it was shown for each secret.
OTHER = {
    "system": {**CONTENT["system"], "groups": ["g", "h", "i"]},
    "group:g": {"agentProfile": "p", "branchPrefix": "others"},
    "project:p": {"group": "h", "repo": "https://github.com/o/other.git"},
    "roles": {**CONTENT["roles"], "coder": {"description": "Writes it."}},
    "auth": {"tok": {"type": "an-agent-token", "token": MASKED}, "key": {"type": "a-key", "key": "ak-another"}, "coder": {"type": "an-app", "appId": "456"}},
}
SAVED = {**OTHER, "auth": {**OTHER["auth"], "tok": AUTH["tok"]}}


def laid(folder) -> None:
    for sub in ("groups", "projects", "auth-files/coder"):
        (folder / sub).mkdir(parents=True, exist_ok=True)
    for what, content in {**CONTENT, "auth": AUTH}.items():
        (folder / PLACES[what]).write_text(json.dumps(content))
    (folder / "auth.json").chmod(0o600)
    key = folder / "auth-files/coder/privateKey"
    key.write_bytes(PEM)
    key.chmod(0o600)
    os.utime(key, (PUT_THERE, PUT_THERE))


class Files:
    """`.dir` the settings directory; `.ask(**what)` the op's answer; `.ok(**what)` its result; `.error(**what)` its error; `.executor` the user's, `.service` the sandbox service's daemon."""

    def __init__(self, home, service, executor):
        self.home, self.dir, self.service, self.executor = home, home / ".config/claude-sandbox", service, executor

    def ask(self, **what):
        return ask(self.home, "settings", what, name=SANDBOX[1])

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
        return json.loads((self.dir / PLACES[what]).read_text())

    def all(self) -> dict:
        """Everything in HOME but the services' own state: each path, with what it holds."""
        return {str(p.relative_to(self.home)): p.read_bytes() if p.is_file() else None for p in sorted(self.home.rglob("*")) if not str(p.relative_to(self.home)).startswith(".local/state/")}


@pytest.fixture
def sandbox_service(home, tmp_path):
    copy = stood_in(tmp_path / "checkout")
    copy.plugin("types", {"name": "types", "description": "Types of its own.", "scope": "project", "priority": 90, "settings": [], "authTypes": TYPES})
    laid(home / ".config/claude-sandbox")
    with stand_in_docker() as env:
        d = Daemon(home, {**os.environ, "HOME": str(home), **env}, name=SANDBOX[1], folder=SANDBOX[0], root=copy.root)
        yield d.start()
        d.stop()


@pytest.fixture
def files(home, sandbox_service):
    executor = UsersExecutor(home, {"PATH": os.environ["PATH"], "HOME": str(home)}, root=sandbox_service.root).start()
    yield Files(home, sandbox_service, executor)
    executor.stop()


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
    """Whether the reading of a file that is not there is answered as that."""
    return "ok" in said and not said["ok"] or said.get("error", {}).get("kind") == "not_found"


def no_secret(said, *more) -> None:
    text = json.dumps(said)
    for secret in (KEY, TOKEN, BODY, *more):
        assert not holds(text, secret), f"SEC-126: a driver is answered with {secret!r}: {text[:1500]}"


# --- who may ask (SEC-129, SVC-27) ---------------------------------------------------------------------------------------------------------

def test_SEC_129_USR_19_the_settings_are_the_drivers_alone_to_ask_for(files):
    """SEC-129, SVC-27: the sandbox service's op `settings` declares the driver as its one caller; a plugin's and an agent's code, of a run and without one, a run's container, one beside it, a job executor and a session's holder
    are refused it, naming the caller and the op, whether they read or save, and nothing is saved."""
    with files.service.wire() as w:
        ops = w.call("hello")["ok"]["ops"]
    assert "settings" in ops, f"USR-19: the sandbox service has no op `settings`, but {sorted(ops)}"
    assert ops["settings"]["callers"] == ["driver"], f"SEC-129: it is for {ops['settings']['callers']}"
    before, run = files.all(), "0a1b2c-1a2b3c4d"
    for who in (f"plugin:a-plugin@{run}", f"agent:an-agent@{run}", "plugin:a-plugin", "agent:an-agent", f"container@{run}", f"sibling@{run}", f"executor@{run}", "executor", "holder@0a1b2c3d"):
        for what in ({"read": "auth"}, {"save": "group:g", "value": OTHER["group:g"]}):
            said = ask(files.home, "settings", what, who, SANDBOX[1])
            assert said.get("error", {}).get("kind") == "refused" and who in said["error"]["message"] and "settings" in said["error"]["message"], f"SEC-129: {who} is answered {str(said)[:800]}"
    assert files.all() == before, "SEC-129: something was saved for one who may not"


# --- read ------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("what", CONTENT)
def test_USR_19_a_driver_reads_what_a_file_of_the_settings_holds_now(files, what):
    """USR-19: this machine's settings, a project group's, a project's and the roles are answered as their file holds them, and, once it was changed by hand, as it holds them then."""
    assert files.ok(read=what) == CONTENT[what], f"USR-19: {what}"
    changed = {**CONTENT[what], "groups": ["g", "h", "by-hand"]} if what == "system" else {**CONTENT[what], "by-hand": {}} if what == "roles" else {**CONTENT[what], "group" if what.startswith("project") else "branchPrefix": "h"}
    (files.dir / PLACES[what]).write_text(json.dumps(changed))
    assert files.ok(read=what) == changed, f"USR-19: {what}, changed by hand"


def test_USR_19_a_driver_reads_which_projects_and_project_groups_there_are(files):
    """USR-19: `projects` names each project's file there is, one put there since among them, and `groups` each project group that this machine's settings define."""
    assert {"p", "q"} <= set(texts(files.ok(read="projects"))) and {"g", "h"} <= set(texts(files.ok(read="groups")))
    (files.dir / "projects/later.json").write_text(json.dumps({"group": "h"}))
    (files.dir / "projects/q.json").unlink()
    there = set(texts(files.ok(read="projects")))
    assert {"p", "later"} <= there and "q" not in there, f"USR-19: {there}"


def test_USR_19_what_is_not_there_is_answered_as_that_and_the_next_is_answered(files):
    """USR-19: a group without a file of its own, a project there is not, and a settings directory that has nothing at all: each is answered as nothing, or `not_found`."""
    for what in ("group:h", "project:nosuch"):
        assert nothing(said := files.ask(read=what)), f"USR-19: {what}: {said}"
    for place in PLACES.values():
        (files.dir / place).unlink()
    (files.dir / "auth-files/coder/privateKey").unlink()
    for what in ("system", "roles", "groups", "projects"):
        assert nothing(said := files.ask(read=what)), f"USR-19: {what} with nothing there: {said}"
    said = files.ask(read="auth")
    assert "ok" in said or nothing(said), f"USR-19: `auth` with nothing there: {said}"


# --- the authentications, read (SEC-126, AUTH-13, AUTH-21) ------------------------------------------------------------------------------------

def test_SEC_126_AUTH_13_AUTH_21_the_authentications_are_read_without_a_secret_and_their_files_with_what_they_are_alone(files):
    """SEC-126, AUTH-13: each authentication is there with its fields, `(saved, not shown)` in the place of each secret's value; AUTH-21: of a file in place, its kind, its size and when it was put there; and no byte of a secret or of the file."""
    said = files.ok(read="auth")
    no_secret(said)
    found = entries(said, set(AUTH))
    assert found["key"]["key"] == found["tok"]["token"] == MASKED and found["coder"]["appId"] == "123", f"SEC-126: {found}"
    assert len(PEM) in numbers(said), f"AUTH-21: the file's size, {len(PEM)}, is not said: {str(said)[:1500]}"
    assert any(int(n) == PUT_THERE for n in numbers(said)) or any("2023-11-14" in t for t in texts(said)), f"AUTH-21: when the file was put there is not said: {str(said)[:1500]}"
    assert any("RSA" in t for t in texts(said)), f"AUTH-21: the file's kind is not said: {str(said)[:1500]}"


@pytest.mark.parametrize("how", ["open-to-others", "no-json", "no-object", "no-entries"])
def test_SEC_126_AUTH_05_AUTH_28_an_authentication_file_that_is_refused_is_named_and_nothing_of_it_said(files, how):
    """SEC-126, AUTH-05, AUTH-28: an authentication file that others may read, that is no JSON, or no object of entries: the driver is answered an error that names the file, and nothing of what it holds; and what else is read goes on."""
    file = files.dir / "auth.json"
    if how == "open-to-others":
        file.chmod(0o644)
    else:
        file.write_text(f'{{"key": {{"type": "a-key", "key": "{KEY}"' if how == "no-json" else json.dumps([KEY, TOKEN] if how == "no-object" else {"key": KEY}))
    error = files.error(read="auth")
    no_secret(error)
    assert str(file) in error["message"], f"AUTH-05: the file is not named: {error}"
    assert files.ok(read="project:p") == CONTENT["project:p"]


def test_USR_19_a_file_that_is_no_json_is_said_to_be_none_naming_it(files):
    """USR-19: a project's file broken by hand: the driver is told so, naming the file; another is read as ever."""
    (files.dir / "projects/p.json").write_text('{"group": "g",')
    assert str(files.dir / "projects/p.json") in files.error(read="project:p")["message"]
    assert files.ok(read="project:q") == CONTENT["project:q"]


# --- saved ------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("what", OTHER)
def test_USR_19_a_save_replaces_the_file_in_one_step(files, what):
    """USR-19: what is saved is in the file, and read from then on, and the file is another one put in the place of the old, which whoever has it open still reads whole; its mode is as it was (AUTH-20's 0600 of the authentications'
    file), nothing else in the settings directory has changed, and nothing of the save is left beside it."""
    place = files.dir / PLACES[what]
    before, mode = files.all(), stat.S_IMODE(place.stat().st_mode)
    with open(place) as old:
        files.ok(save=what, value=OTHER[what])
        assert json.loads(old.read()) == {**CONTENT, "auth": AUTH}[what], f"USR-19: {what}: the file was written in place: whoever reads it meanwhile has part of it"
        assert os.fstat(old.fileno()).st_ino != place.stat().st_ino, f"USR-19: {what}: the file was not replaced"
    assert files.held(what) == SAVED[what], f"USR-19: {what}"
    assert stat.S_IMODE(place.stat().st_mode) == mode, f"USR-19: {what}: mode {oct(stat.S_IMODE(place.stat().st_mode))}"
    after = files.all()
    assert {p for p in {*before, *after} if before.get(p) != after.get(p)} == {str(place.relative_to(files.home))}, f"USR-19: {what}: more than its file is another"
    assert (entries(files.ok(read=what), set(AUTH))["coder"]["appId"] if what == "auth" else files.ok(read=what)) == ("456" if what == "auth" else OTHER[what])


def test_USR_19_a_file_that_was_not_there_is_made_and_one_removed_is_gone(files):
    """USR-19: a group's first settings and a new project have their file made, in a directory that is made where it is missing; a project removed has none any more, and the others are as they were."""
    (files.dir / "groups/g.json").unlink()
    (files.dir / "groups").rmdir()
    files.ok(save="group:h", value={"branchPrefix": "h"})
    files.ok(save="project:new", value={"group": "h"})
    assert json.loads((files.dir / "groups/h.json").read_text()) == {"branchPrefix": "h"} and json.loads((files.dir / "projects/new.json").read_text()) == {"group": "h"}
    files.ok(remove="project:p")
    assert sorted(p.name for p in (files.dir / "projects").iterdir()) == ["new.json", "q.json"], "USR-19: the project removed, and it alone"
    files.ok(remove="group:h")
    assert not (files.dir / "groups/h.json").exists()


def test_AUTH_13_SEC_126_a_secret_saved_as_it_was_shown_stays_and_none_is_answered_of_a_new_one(files):
    """AUTH-13, SEC-126, USR-19: an entry saved with `(saved, not shown)` for its secret keeps the one it has; one typed anew is saved and not shown again; a new entry with it, for which there is none saved, is refused, naming it, and the
    file stays as it is."""
    typed = "ak-typed-just-now"
    no_secret(files.ask(save="auth", value={**AUTH, "tok": {"type": "an-agent-token", "token": MASKED}, "key": {"type": "a-key", "key": typed}}), typed)
    assert files.held("auth") == {**AUTH, "key": {"type": "a-key", "key": typed}}
    said = files.ok(read="auth")
    no_secret(said, typed)
    held = files.dir / "auth.json"
    before = held.read_bytes()
    error = files.error(save="auth", value={**entries(said, set(AUTH)), "renamed": {"type": "a-key", "key": MASKED}})
    no_secret(error, typed)
    assert "renamed" in error["message"] and held.read_bytes() == before, f"AUTH-13: {error}"


REFUSED = {  # what is saved, and what the refusal has to name
    "a-project-of-no-group": ("project:p", {"group": "nosuch"}, "nosuch"),
    "a-setting-of-another-type": ("group:g", {"branchPrefix": 7}, "branchPrefix"),
    "a-setting-of-another-file": ("group:g", {"repo": "https://github.com/o/p.git"}, "repo"),
    "groups-that-are-none": ("system", {**CONTENT["system"], "groups": "g"}, "groups"),
    "a-role-with-what-is-none-of-its": ("roles", {"r": {"nonsense": 1}}, "nonsense"),
    "an-authentication-of-no-type": ("auth", {**OTHER["auth"], "odd": {"type": "no-such-type", "key": "x"}}, "odd"),
    "an-authentication-named-that-is-none": ("system", {**CONTENT["system"], "agents": {"an-agent": {"profiles": [{"name": "p", "auth": "no-such-entry"}]}}}, "no-such-entry"),
}


@pytest.mark.parametrize("key", REFUSED)
def test_USR_19_a_save_that_does_not_fit_what_is_declared_is_refused_saying_why(files, key):
    """USR-19 (ARCHITECTURE.md: a value is checked against its declaration by the job): why it could not be saved is what the driver is answered, no secret in it, and every file is as it was."""
    what, value, named = REFUSED[key]
    before, inode = files.all(), (files.dir / PLACES[what]).stat().st_ino
    error = files.error(save=what, value=value)
    no_secret(error)
    assert named in error["message"], f"USR-19: {key}: {named!r} is not named: {error}"
    assert files.all() == before and (files.dir / PLACES[what]).stat().st_ino == inode, f"USR-19: {key}: a file is another"


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes everywhere")
def test_USR_19_a_save_that_cannot_be_written_is_answered_with_why(files):
    """USR-19: the projects' directory cannot be written: the driver is told the file, the project stays as it was, and once it can be written the same save is done."""
    folder = files.dir / "projects"
    folder.chmod(0o500)
    try:
        error = files.error(save="project:p", value=OTHER["project:p"])
        assert "projects" in error["message"], f"USR-19: where is not said: {error}"
        assert files.held("project:p") == CONTENT["project:p"]
    finally:
        folder.chmod(0o700)
    files.ok(save="project:p", value=OTHER["project:p"])
    assert files.held("project:p") == OTHER["project:p"]


# --- an authentication's file (AUTH-20) ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("there", [True, False], ids=["one-is-there", "none-is-there"])
def test_USR_19_AUTH_20_an_authentications_file_is_saved_at_its_place_for_the_user_alone(files, there):
    """USR-19, AUTH-20: the file is at its entry's place, mode 0600, in directories of 0700, replaced in one step where there was one; nothing is left beside it, and no byte of it comes back."""
    place, inode = files.dir / "auth-files/coder/privateKey", None
    if there:
        inode = place.stat().st_ino
    else:
        place.unlink()
        place.parent.rmdir()
        place.parent.parent.rmdir()
    body = "MIIEanotherkeysbytes"
    data = PEM.replace(BODY.encode(), body.encode())
    no_secret(files.ok(file=["coder", "privateKeyFile"], data=base64.b64encode(data).decode()), body)
    assert place.read_bytes() == data and [p.name for p in place.parent.iterdir()] == ["privateKey"]
    assert [oct(stat.S_IMODE(p.stat().st_mode)) for p in (place, place.parent, place.parent.parent)] == ["0o600", "0o700", "0o700"], "AUTH-20: who may read it"
    assert place.stat().st_ino != inode, "USR-19: written in place"
    said = files.ok(read="auth")
    no_secret(said, body)
    assert len(data) in numbers(said), f"AUTH-21: its size is not said: {str(said)[:1500]}"


# --- in the settings directory alone -----------------------------------------------------------------------------------------------------------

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
    """USR-19, SEC-126: a name that leads to another file of the settings directory, out of it, or to none of an authentication's files: an error, with nothing of what lies there, and every file of HOME is as it was: a project's name does not
    read `auth.json` past the masking."""
    elsewhere = files.home / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "kept.json").write_text(json.dumps({"group": "of-elsewhere"}))
    before = files.all()
    asked = {k: v.replace("{elsewhere}", str(elsewhere)) if isinstance(v, str) else v for k, v in LEAD_OUT[key].items()}
    error = files.error(**asked)
    no_secret(error, "of-elsewhere")
    assert files.all() == before, f"USR-19: {key}: {[p for p in {*before, *files.all()} if before.get(p) != files.all().get(p)]}"


@pytest.mark.parametrize("asked", [{}, {"read": "nonsense"}, {"read": "group:"}, {"save": "projects", "value": {}}, {"save": "project:p"}, {"file": ["coder"], "data": "eA=="}, {"file": ["coder", "privateKeyFile"], "data": "no base64!"}],
                         ids=["nothing", "what-is-none", "a-group-without-a-name", "save-a-list", "save-nothing", "a-file-without-a-field", "no-base64"])
def test_USR_19_what_asks_for_nothing_there_is_is_refused_and_the_next_is_answered(files, asked):
    """USR-19: a request of no form there is gets an error, changes nothing, and has the next one answered as ever."""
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


# --- the user's executor, that does it (USR-04, JOB-06) -----------------------------------------------------------------------------------------

def test_USR_19_JOB_06_without_the_users_executor_it_fails_saying_so_and_goes_on_with_the_next_one(files):
    """USR-19, JOB-06, SEC-129: with the user's executor away a read and a save are answered `failed`, naming where it says more, and the file is as it was: nobody else opens it; with another connected both are answered again."""
    files.ok(read="project:p")  # its worker runs
    files.executor.stop()
    # A request on its way as it goes is told that it may have been carried out (JOB-07): the service has noticed first.
    assert until(lambda: "claude-sandbox-" in files.ask(read="project:p").get("error", {}).get("message", ""), 60), f"JOB-06: {files.ask(read='project:p')}"
    for asked in ({"read": "project:p"}, {"save": "project:p", "value": OTHER["project:p"]}):
        error = files.error(**asked)
        assert error["kind"] == "failed" and "claude-sandbox-" in error["message"], f"JOB-06: {error}"
    assert files.held("project:p") == CONTENT["project:p"]
    files.executor.start()
    assert until(lambda: "ok" in files.ask(read="project:p"), 60), f"USR-19: {files.ask(read='project:p')}"
    files.ok(save="project:p", value=OTHER["project:p"])
    assert files.held("project:p") == OTHER["project:p"]


def test_USR_19_each_of_many_drivers_at_once_has_its_own_answer(files):
    """USR-19: 12 connections ask at once, each for a project of its own, read and saved in turn: each is answered what is that project's."""
    for n in range(12):
        (files.dir / f"projects/n{n}.json").write_text(json.dumps({"group": "g", "repo": f"https://github.com/o/n{n}.git"}))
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


# --- what the service has the executor do ---------------------------------------------------------------------------------------------------------

class Played:
    """An executor of the test's own: `.asked(**what)` asks the op beside it: `.line()` the worker's next line of input, as JSON, `.print(…)` what it prints; `.answer()` what the driver is answered. The worker, `.job`, is started once and ready."""

    def __init__(self, home):
        self.home, self.executor, self.job, self.jobs = home, Executor(home, SANDBOX[1]).ok(), None, []

    def asked(self, **what) -> dict:
        said: list = []
        thread = threading.Thread(target=lambda: said.append(ask(self.home, "settings", what, name=SANDBOX[1])), daemon=True)
        thread.start()
        line = None
        while line is None:
            event = self.executor.said(0.2)
            assert event is not None or not said, f"USR-19: the driver is answered {said[0]}, and the user's executor was asked for nothing"
            if event and "start" in event:
                self.job = event["start"]
                self.jobs.append(self.job)
                assert self.job["kind"] == "settings", f"USR-19: the user's executor is handed a job {self.job['kind']!r}"
                self.print({"ready": True})
            elif event and "say" in event:
                assert self.job is not None and event["say"]["id"] == self.job["id"], event
                line = json.loads(event["say"]["line"])
        self.thread, self.said = thread, said
        return line

    def print(self, line: dict) -> None:
        self.executor.tell(self.job, out=base64.b64encode(json.dumps(line).encode() + b"\n").decode())

    def answer(self) -> dict:
        self.thread.join(60)
        assert self.said, "USR-19: the driver is not answered within 60 s of the worker's answer"
        return self.said[0]


@pytest.fixture
def played(home, sandbox_service):
    it = Played(home)
    yield it
    it.executor.close()


def test_USR_19_SVC_41_the_service_has_one_worker_of_the_users_executor_do_it_as_nobody_and_hands_on_what_it_says(played):
    """USR-19, SVC-41, SVC-44, SVC-45 (ARCHITECTURE.md's table of jobs): the job `settings`, without arguments, handed no token and no environment, one worker for one request after another; each line it is sent has what the driver asked for and an
    `id`; what it answers with that id is what the driver is answered: the content, or the error's kind and message. The service opens no file itself: what the worker says there is, the driver gets."""
    asked = [({"read": "project:p"}, {"ok": {"group": "of-the-worker"}}), ({"save": "group:g", "value": {"branchPrefix": "x"}}, {"ok": True}), ({"remove": "project:p"}, {"ok": True}),
             ({"file": ["coder", "privateKeyFile"], "data": "eA=="}, {"ok": True}),
             *(({"save": "project:p", "value": {"group": "g"}}, {"error": {"kind": kind, "message": f"the worker's own words: {kind}"}}) for kind in sorted(KINDS - {"timeout"}))]
    ids = []
    for what, answer in asked:
        line = played.asked(**what)
        assert {k: v for k, v in line.items() if k != "id"} == what and line.get("id"), f"USR-19: asked {what}, the worker is sent {line}"
        ids.append(json.dumps(line["id"]))
        played.print({"id": line["id"], **answer})
        said = played.answer()
        assert said.get("ok") == answer.get("ok") and {k: v for k, v in (said.get("error") or {}).items() if k in ("kind", "message")} == answer.get("error", {}), f"USR-19: the worker says {answer}, the driver is answered {said}"
    assert len(set(ids)) == len(ids), f"USR-19: two requests with one id: {ids}"
    assert len(played.jobs) == 1, f"USR-19: {len(played.jobs)} workers for {len(asked)} requests"
    assert played.job["args"] == [] and not played.job["tokens"] and not played.job.get("env"), f"SVC-41, SVC-44, SVC-45: the worker is handed {({k: played.job.get(k) for k in ('args', 'tokens', 'env')})}"


def test_USR_19_JOB_07_a_worker_that_ends_fails_the_request_it_had_and_the_next_has_another(played):
    """USR-19, JOB-07: the worker ends with a save under way: the driver is answered an error, not left waiting, and the save is handed out no second time; the next request is a new worker's, and answered."""
    played.asked(save="project:p", value={"group": "g"})
    first = played.job
    played.executor.tell(first, exit=1, err=base64.b64encode(b"it fell over\n").decode(), last=True)
    assert played.answer().get("error", {}).get("kind") == "failed", f"JOB-07: {played.answer()}"
    line = played.asked(read="project:q")
    assert line.get("read") == "project:q" and played.job["id"] != first["id"], f"JOB-07: the next worker is sent {line}"
    played.print({"id": line["id"], "ok": {"group": "g"}})
    assert played.answer() == {"ok": {"group": "g"}}


def test_USR_19_a_driver_is_never_answered_what_was_another_requests(played):
    """USR-19: the worker prints an answer of another `id` (one that came too late for whoever asked, say) before that of the request under way: the driver is answered its own, or an error, never the other's."""
    line = played.asked(read="project:p")
    played.print({"id": f"not-{line['id']}", "ok": {"group": "of-another"}})
    played.print({"id": line["id"], "ok": {"group": "its-own"}})
    said = played.answer()
    assert said.get("ok") == {"group": "its-own"} or said.get("error"), f"USR-19: {said}"
