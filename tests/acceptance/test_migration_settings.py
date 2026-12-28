"""What the user had entered in the version before, taken over by the migration script (REQUIREMENTS.md › Installation and running › The migration script: MIG-13, MIG-17 to MIG-19; SECURITY.md: SEC-135, SEC-93): this machine's settings, the roles, the project groups, the projects and the authentications with their
files, out of the settings directory into the stack's volume, where the service that keeps each finds it. One whole run of the script on a host of the test's own (stack_host.py) with the version before installed; then what it wrote is looked at twice: by the storage port's collections (entered.py), and by the sandbox and the
credentials service of this checkout, started on a copy of it on this machine and asked as a driver asks. That a session starts by it once ./install.sh is through: test_migration_copy.py. It goes with the script (MIG-16)."""
import base64
import copy
import io
import json
import os
import re
import shlex
import shutil
import tarfile
import tempfile
from pathlib import Path

import pytest

from acceptance import entered, google_stub, services, stack_host
from acceptance.migrating import ENVIRONMENT, SECRET, SESSIONS, differ, events, installed, listing, migrate, plant, snapshot
from acceptance.stack_host import BEFORE, HOME, KEPT, NAME, SETTINGS, UID

ACCOUNT = "builder@p-1.iam.gserviceaccount.com"
KEY = "-----BEGIN RSA PRIVATE KEY-----\nMIIof-the-github-app\n-----END RSA PRIVATE KEY-----\n"
NO_JSON = {"of-no-json": '{"type": "service_account", "private_key": "MIIof-the-broken-one'}  # {an authentication: its credentialFile, cut short}: the entry is left out (the lead's decision on MIG-17 and MIG-18)
SECRETS = ("sk-of-the-token", "MIIof-the-github-app", "MIIof-the-service-account", "1//of-a-login")
# What the version before had in each file, with what this one does not have (LEFT_OUT).
HAD = {
    "settings.json": {"groups": ["g", "on-the-login", "other-group"], "agents": {"claude": {"homeMount": True, "homeDir": f"{HOME}/.claude", "profiles": [{"name": "main", "auth": "tok", "agentVersion": "1.2.3"}, {"name": "on-the-login"}]},
                                                                 "copilot": {"homeMount": True, "homeDir": f"{HOME}/copilot-of-mine", "profiles": [{"name": "theirs"}]}},
                      "plugins": {"ca-certs": {"enabled": True, "dir": "/opt/certificates-of-mine"}}},
    "roles.json": {"coder": {"label": "Coder", "briefing": "Write it: ünïcode too.", "groupSettings": {"g": {"targetBranch": "dev", "agents": {"claude": {"mcp": {"connectors": ["Google Drive"], "servers": ["of-the-old-servers"]}}}}}},
                   "reviewer": {"description": "Reads it."}},
    "groups/g.json": {"agent": "claude", "agentProfile": "main", "branchPrefix": "team"},
    "groups/other-group.json": {"agent": "copilot", "agentProfile": "theirs"},
    "groups/on-the-login.json": {"agent": "claude", "agentProfile": "on-the-login"},
    "projects/kept.json": {"group": "g", "repo": "https://github.com/o/kept.git", "plugins": {"data-mounts": {"enabled": True}}},
    "projects/müller.json": {"group": "g", "repo": "https://github.com/o/mueller.git"},
    "projects/my project.json": {"group": "other-group"},
    "projects/a..b.json": {"group": "other-group", "repo": "https://github.com/o/dots.git"},
    "auth.json": {
        "tok": {"type": "claude-token", "token": SECRETS[0]}, "coder-app": {"type": "github-app", "appId": "123"},
        "by-its-key": {"type": "gcp-service-account", "serviceAccount": ACCOUNT, "project": "p-1"}, "by-an-address": {"type": "gcp-service-account", "serviceAccount": ACCOUNT},
        "by-a-program": {"type": "gcp-service-account", "serviceAccount": ACCOUNT}, "by-a-file": {"type": "gcp-service-account", "serviceAccount": ACCOUNT},
        "by-the-hosts-login": {"type": "gcp-service-account", "serviceAccount": ACCOUNT}, "of-no-account": {"type": "gcp-service-account"},
        **{name: {"type": "gcp-service-account", "serviceAccount": ACCOUNT} for name in NO_JSON}},
}
FILES = {  # {(entry, field): what its file holds}
    ("coder-app", "privateKeyFile"): KEY,
    ("by-its-key", "credentialFile"): json.dumps({"type": "service_account", "client_email": ACCOUNT, "private_key": f"-----BEGIN PRIVATE KEY-----\n{SECRETS[2]}\n-----END PRIVATE KEY-----\n", "token_uri": "https://oauth2.googleapis.com/token"}),
    ("by-an-address", "credentialFile"): json.dumps(google_stub.external({"url": "https://tokens.example.com/subject"})),
    ("of-no-account", "credentialFile"): json.dumps({"type": "authorized_user", "client_id": "c", "client_secret": "s", "refresh_token": SECRETS[3]}),
}
REFUSED = {name: google_stub.OF_THE_HOST[what] for name, what in (("by-a-program", "a program"), ("by-a-file", "a file"))}  # {entry: (its credentialFile, which AUTH-43 refuses, and what it rests on)}
WITHOUT = ("by-a-program", "by-a-file", "by-the-hosts-login")  # the entries that have no credential any more
# {the key that this version does not have: words of where it stood}
LEFT_OUT = {"homeMount of claude": ("homeMount", "claude", "settings.json"), "homeDir of claude": ("homeDir", "claude", "settings.json"), "homeMount of copilot": ("homeMount", "copilot", "settings.json"),
            "homeDir of copilot": ("homeDir", "copilot", "settings.json"), "dir of ca-certs": ("dir", "ca-certs", "settings.json"), "servers of the role coder's mcp": ("servers", "coder", "roles.json")}
THEIR_OWN = (".claude/.credentials.json", ".copilot/config.json", ".config/gcloud/application_default_credentials.json", ".claude.json")  # logins and more of the home that no setting of the sandbox's is: SECRET in each


def wanted() -> dict:
    """HAD as this version has it: less the keys of LEFT_OUT and the authentications of NO_JSON."""
    had = copy.deepcopy(HAD)
    for name in NO_JSON:
        del had["auth.json"][name]
    for agent in had["settings.json"]["agents"].values():
        del agent["homeMount"], agent["homeDir"]
    del had["settings.json"]["plugins"]["ca-certs"]["dir"]
    del had["roles.json"]["coder"]["groupSettings"]["g"]["agents"]["claude"]["mcp"]["servers"]
    return had


WANTED = wanted()
PROJECTS = [name.removeprefix("projects/").removesuffix(".json") for name in HAD if name.startswith("projects/")]
GROUPS = ["g", "on-the-login", "other-group"]


def written(host, folder: str) -> None:
    """HAD, FILES, REFUSED and NO_JSON as files of NAME's in `folder`, a settings directory of the version before."""
    files = {**{name: json.dumps(value) for name, value in HAD.items()}, **{f"auth-files/{entry}/{field.removesuffix('File')}": text for (entry, field), text in FILES.items()},
             **{f"auth-files/{entry}/credential": json.dumps(held) for entry, (held, _) in REFUSED.items()},
             **{f"auth-files/{entry}/credential": text for entry, text in NO_JSON.items()}}
    for name, text in files.items():
        at = shlex.quote(f"{folder}/{name}")
        host.sh(f"umask 077; mkdir -p \"$(dirname {at})\" && cat >{at}", user=NAME, input=text)


@pytest.fixture(scope="module")
def host():
    """The host, migrated: `.done` what the script said; `.before` and `.after` the settings directory; `.state` a copy on this machine of the volume's `state/`; `.modes` its files' owners and modes as they are there."""
    stack_host.needed()
    h = stack_host.Host(of=BEFORE)
    h.copied = Path(tempfile.mkdtemp(prefix="mig-", dir="/tmp"))
    try:
        installed(h, SESSIONS)
        plant(h)
        written(h, SETTINGS)
        for file in THEIR_OWN:
            h.sh(f"umask 077; mkdir -p \"$(dirname {HOME}/{file})\" && echo '{{\"of\": \"{SECRET}\"}}' >{HOME}/{file}", user=NAME)
        h.before = listing(h, SETTINGS)
        try:
            h.done = migrate(h)
        except AssertionError as e:
            h.done = e
        h.after, h.modes = listing(h, SETTINGS), listing(h, f"{KEPT}/state") if h.run(f"test -d {KEPT}/state").status == 0 else {}
        h.state = h.copied / services.STATE
        h.state.mkdir(parents=True)
        if h.modes:
            with tarfile.open(fileobj=io.BytesIO(base64.b64decode(h.sh(f"cd {KEPT}/state && tar --create --gzip --exclude=./agent/homes . | base64 --wrap=0")))) as tar:
                tar.extractall(h.state, filter="data")
            for folder in (h.state, *(path for path in h.state.rglob("*") if path.is_dir() and not path.is_symlink())):
                folder.chmod(0o700)  # the filter gives a directory the mode that a new one has; those that it has in the volume are in `.modes`
        yield h
    finally:
        h.close()
        shutil.rmtree(h.copied, ignore_errors=True)


@pytest.fixture
def migrated(host):
    if isinstance(host.done, AssertionError):
        raise host.done
    assert host.done.status == 0, f"MIG-15: the script ended with status {host.done.status}:\n{host.done.said[-3000:]}"
    return host


def full(value):
    """A value without the objects in it that hold nothing: whether the script left one that it took the last key of is no matter."""
    if isinstance(value, dict):
        return {k: v for k, v in ((k, full(v)) for k, v in value.items()) if v != {}}
    return [full(v) for v in value] if isinstance(value, list) else value


def test_MIG_17_CFG_29_each_is_in_the_collection_of_the_service_that_keeps_it(migrated):
    """MIG-17, CFG-29, AUTH-01, AUTH-03 (ARCHITECTURE.md, Step 6.2): read through the storage port, the sandbox service's `settings` has this machine's settings, the roles, each project group and each project, those too whose name is no part of a key as it is; the credentials service's `authentications` and
    `authentication-files` have each entry with its secrets and each file with its content; less what this version does not have."""
    port = entered.store(migrated.copied, "sandbox")
    kept = {r["key"][0]: r.get("value") for r in port.ask("record.list", {"collection": "settings"})}
    assert {"system", "roles", "group/g", "group/other-group", "project/kept"} <= set(kept), f"MIG-17: the sandbox service's settings hold {sorted(kept)}"
    assert len(kept) == 2 + len(GROUPS) + len(PROJECTS), f"MIG-17: of {len(PROJECTS)} projects and {len(GROUPS)} project groups there are {sorted(kept)}"
    for key, name in (("system", "settings.json"), ("roles", "roles.json"), ("group/g", "groups/g.json"), ("project/kept", "projects/kept.json")):
        assert full(kept[key]) == full(WANTED[name]), f"MIG-17: {key} is {kept[key]}"
    port = entered.store(migrated.copied, "credentials")
    found = port.ask("record.get", {"collection": "authentications", "key": ["authentications"]})
    assert found and found["value"] == WANTED["auth.json"], f"MIG-17: the authentications are {sorted((found or {}).get('value') or {})}, or not as they were"
    files = {of: port.ask("blob.get", {"collection": "authentication-files", "key": list(of)}) for of in [*FILES, *((entry, "credentialFile") for entry in (*WITHOUT, *NO_JSON))]}
    wrong = [of for of, data in files.items() if data != (FILES[of].encode() if of in FILES else None)]
    assert not wrong, f"MIG-17: these files of the authentications are not as they were, or are there though this version takes none such: {wrong}"


@pytest.fixture
def serving(migrated, docker_env):  # noqa: F811  the fixture, by name
    """The sandbox and the credentials service of this checkout, and the stack's executor, on a copy of what the script wrote: the HOME they answer in."""
    home = Path(tempfile.mkdtemp(prefix="sbs-", dir="/tmp"))
    shutil.copytree(migrated.copied, home, dirs_exist_ok=True, symlinks=True)
    env = {**os.environ, "HOME": str(home), **docker_env}
    services.prepare(home, {"PATH": os.environ["PATH"]})
    started = [services.Daemon(home, env, name=name, folder=folder).start() for folder, name in (services.SANDBOX, ("credentials", "credentials"))]
    started.append(services.user_executor(home, env))
    yield home
    for one in reversed(started):
        one.stop()
    shutil.rmtree(home, ignore_errors=True)


from acceptance.services_fixtures import docker_env  # noqa: E402,F401


def test_MIG_17_the_services_list_the_same_projects_groups_roles_and_authentications(serving):
    """MIG-17: asked as the web UI asks them, the services of this version, started on what the script wrote, list each project (`müller`, `my project` and `a..b` among them, which CFG-21 takes for names), each project group, each role and each authentication, each with what it held; a secret as `(saved, not shown)` and of a file in place what it is."""
    ok = entered.ok
    assert set(ok(entered.settings(serving, read="projects"), "MIG-17: the projects")) == set(PROJECTS)
    assert set(ok(entered.settings(serving, read="groups"), "MIG-17: the project groups")) == set(GROUPS)
    for what, name in (("system", "settings.json"), ("roles", "roles.json"), *((f"group:{g}", f"groups/{g}.json") for g in GROUPS), *((f"project:{p}", f"projects/{p}.json") for p in PROJECTS)):
        assert full(ok(entered.settings(serving, read=what), f"MIG-17: {what}")) == full(WANTED[name]), f"MIG-17: {what}"
    said = ok(entered.authentications(serving, read="auth"), "MIG-17: the authentications")
    assert {name: entry["type"] for name, entry in said["config"].items()} == {name: entry["type"] for name, entry in WANTED["auth.json"].items()}, f"MIG-17: {sorted(said['config'])}"
    assert said["config"]["tok"]["token"] == "(saved, not shown)" and said["config"]["by-its-key"]["serviceAccount"] == ACCOUNT, f"MIG-17: {said['config']}"
    assert {(entry, field) for entry, its in said["files"].items() for field in its} == set(FILES), f"MIG-17: the files in place: {said['files']}"


def test_MIG_17_what_is_taken_over_can_be_saved_again_as_it_is(serving):
    """MIG-17 ("each key of the settings that this version does not have" is left out): each of them, read and saved again unchanged, passes the check of a save (USR-19): nothing in it is unknown to this version."""
    for what in ("system", "roles", *(f"group:{g}" for g in GROUPS), *(f"project:{p}" for p in PROJECTS)):
        value = entered.ok(entered.settings(serving, read=what), f"MIG-17: {what}")
        said = entered.settings(serving, save=what, value=value)
        assert "ok" in said, f"MIG-17: {what}, saved as the script took it over: {said}"


def test_SEC_135_SEC_93_the_secrets_are_in_the_credentials_services_place_alone_and_the_users_alone(migrated):
    """SEC-135, SEC-93: each secret of the authentications and of their files is in the credentials service's directory of the volume and nowhere else there, every file and directory on the way NAME's own and nobody else's to read; a login of an agent's, gcloud's and what else lies in the home is nowhere in the volume (MIG-17, MIG-19); and the script printed none of it."""
    held = {path.relative_to(migrated.state).as_posix(): path.read_bytes() for path in migrated.state.rglob("*") if path.is_file() and not path.is_symlink()}
    for secret in SECRETS:
        at = [path for path, data in held.items() if services.holds(data.decode(errors="replace"), secret)]
        assert at and all(path.startswith("credentials/") for path in at), f"SEC-135: {secret!r} is in {at}"
    assert not [path for path, data in held.items() if SECRET.encode() in data], "SEC-135: of the home's own files the volume has one's content"
    top = f"{KEPT}/state/credentials"
    open_to_others = {path: its[:3] for path, its in migrated.modes.items() if (path == top or path.startswith(f"{top}/")) and (its[1:3] != [UID, stack_host.GID] or its[0][4:] != "------")}
    assert not open_to_others, f"SEC-93: {open_to_others}"
    assert not [s for s in (*SECRETS, SECRET, KEY, "MIIof-the-broken-one") if s in migrated.done.said], f"SEC-135: the script printed a secret:\n{migrated.done.said}"


def test_MIG_13_the_settings_directory_is_as_it_was_but_for_the_environment_file(migrated):
    """MIG-13, MIG-17: what was copied is there still, each file as it was: the version before goes by it where somebody goes back to it."""
    assert WANTED and [k for k in differ(migrated.before, migrated.after) if not k.startswith((ENVIRONMENT, f"{SETTINGS}:"))] == [], f"MIG-13: {differ(migrated.before, migrated.after)[:10]}"


# --- what it says (MIG-19) -------------------------------------------------------------------------------------------------------------

def after_the_rest(migrated) -> list[str]:
    """What it printed once it had said what ends, line by line, with each line's next two: a thing may be said over more than one."""
    lines = migrated.done.said.partition("/workspace")[2].splitlines()
    assert lines, f"the check itself: {migrated.done.said[-1500:]}"
    return [" ".join(lines[n:n + 3]) for n in range(len(lines))]


@pytest.mark.parametrize("what", LEFT_OUT)
def test_MIG_19_it_names_each_key_that_it_left_out_with_where_it_stood(migrated, what):
    """MIG-19, MIG-17."""
    key, *where = LEFT_OUT[what]
    assert [line for line in after_the_rest(migrated) if re.search(rf"\b{key}\b", line) and all(word in line for word in where)], f"MIG-19: {key} is not named with {where}:\n{migrated.done.said[-3000:]}"


def test_MIG_19_it_says_that_each_agent_whose_login_the_runs_used_is_to_be_signed_in_to_again(migrated):
    """MIG-19: claude, whose profile `on-the-login` names no token, and copilot, whose `theirs` does not, each the profile of a project group: each is named, with the sign-in and the dashboard."""
    for agent in ("claude", "copilot"):
        assert [line for line in after_the_rest(migrated) if re.search(rf"\b{agent}\b", line, re.I) and re.search(r"\bsign(ed)?[- ]in\b", line, re.I) and "dashboard" in line], f"MIG-19: nothing on {agent}'s sign-in:\n{migrated.done.said[-3000:]}"


@pytest.mark.parametrize("entry", WITHOUT)
def test_MIG_19_it_names_each_google_authentication_that_has_no_credential_any_more_with_what_that_rested_on(migrated, entry):
    """MIG-19: an entry that went by the host's application default credentials, and two whose credentialFile rests on a file and on a program of the host's: each by its name, with what its credential rested on; and that the sandbox is to be registered with Google, or a credential file uploaded, in the menu General."""
    rested = REFUSED[entry][1] if entry in REFUSED else "application default credentials"
    assert [line for line in after_the_rest(migrated) if entry in line and rested in line], f"MIG-19: {entry} is not named with `{rested}`:\n{migrated.done.said[-3000:]}"
    said = " ".join(migrated.done.said.partition("/workspace")[2].split())
    assert re.search(r"\bregister", said) and re.search(r"\bupload", said) and "General" in said, f"MIG-19: not how it is set right:\n{migrated.done.said[-3000:]}"


@pytest.mark.parametrize("entry", NO_JSON)
def test_MIG_17_MIG_19_an_authentication_whose_credential_file_is_no_json_is_left_out_and_named_with_why(migrated, entry):
    """MIG-17, MIG-19, and not MIG-18, which stops for what makes the whole import unsafe: a credentialFile that is no JSON: the script goes through, takes all else over, leaves this authentication out with its file, and names it, saying that its credential file is no JSON."""
    found = entered.store(migrated.copied, "credentials").ask("record.get", {"collection": "authentications", "key": ["authentications"]})
    assert found and set(found["value"]) == set(WANTED["auth.json"]), f"MIG-17: {entry} is not the one that is left out: there are {sorted((found or {}).get('value') or {})}"
    assert [line for line in after_the_rest(migrated) if entry in line and "JSON" in line], f"MIG-19: {entry} is not named with why:\n{migrated.done.said[-3000:]}"


def test_MIG_19_it_names_a_google_authentication_without_a_service_account_and_no_other(migrated):
    """MIG-19, AUTH-16: `of-no-account` names no `serviceAccount`, which it needs now; those that have what they need, a key file or an address with an account, are not among what it says of either."""
    lines = after_the_rest(migrated)
    assert [line for line in lines if "of-no-account" in line and "serviceAccount" in line], f"MIG-19: of-no-account is not named with `serviceAccount`:\n{migrated.done.said[-3000:]}"
    assert not [line for line in lines if "by-its-key" in line or "by-an-address" in line], f"MIG-19: it names one that has all it needs:\n{migrated.done.said[-3000:]}"


def test_MIG_19_it_says_that_nothing_reads_the_settings_directory_and_the_command_removes_it(migrated):
    """MIG-19: the settings directory by its path, that nothing reads it any more, and the command that removes it: run as it was printed, the directory is gone, and nothing of the volume is another."""
    lines = migrated.done.said.splitlines()
    commands = [line[line.index("rm -r"):].strip(" `.") for line in lines if re.search(rf"\brm -rf?\b.*{re.escape(SETTINGS)}(?=['\" ]|$)", line)]
    assert len(commands) == 1, f"MIG-19: no one command that removes {SETTINGS}: {commands}:\n{migrated.done.said[-3000:]}"
    assert [line for line in after_the_rest(migrated) if SETTINGS in line and re.search(r"\bnothing\b.*\b(any more|no longer|now)\b|\bno longer\b|\bany more\b", line)], f"MIG-19: it does not say that nothing reads it any more:\n{migrated.done.said[-3000:]}"
    migrated.sh(commands[0], user=NAME)
    assert migrated.run(f"test -e {SETTINGS}").status != 0, f"MIG-19: after `{commands[0]}` it is there"
    assert listing(migrated, f"{KEPT}/state") == migrated.modes, "MIG-19: it removes something of the volume"


# --- another directory, and files that cannot be taken over (MIG-17, MIG-18) -----------------------------------------------------------

ELSEWHERE = f"{HOME}/settings of mine"
MOST = 640 << 10
# {what is wrong: (the file, the shell command that has it so)}
BROKEN = {
    "no JSON": ("settings.json", "echo '{\"groups\": [' >AT"),
    "a list": ("roles.json", "echo '[]' >AT"),
    "a text": ("projects/kept.json", "echo '\"kept\"' >AT"),
    "a project group's, too large": ("groups/g.json", "python3 -c \"import json; print(json.dumps({'branchPrefix': 'x' * (640 << 10)}))\" >AT"),
    "an authentication's file, too large": ("auth-files/coder-app/privateKey", f"head -c {MOST + 1} /dev/zero >AT"),
    "the authentications, no JSON": ("auth.json", f"echo '{SECRETS[0]}' >AT"),
    "a link that leads nowhere": ("projects/kept.json", "rm AT && ln -s /nowhere/at/all AT"),
    "a link to a file of root's": ("auth.json", "rm AT && ln -s /root/theirs AT"),
    "a directory": ("settings.json", "rm AT && mkdir AT"),
    # a link inside the settings directory that leads to what could be taken over: none is followed
    "a link to a good file of the user's": ("roles.json", f"cp AT {HOME}/roles-elsewhere.json && ln -sf {HOME}/roles-elsewhere.json AT"),
    "a link to a good file beside it": ("projects/kept.json", "cp AT AT.of-mine && ln -sf kept.json.of-mine AT"),
    "a directory that is a link": ("projects", f"mv AT {HOME}/projects-elsewhere && ln -s {HOME}/projects-elsewhere AT"),
    "an authentication's directory that is a link": ("auth-files/coder-app", f"mv AT {HOME}/coder-app-elsewhere && ln -s {HOME}/coder-app-elsewhere AT"),
}


def test_MIG_18_MIG_17_what_cannot_be_taken_over_stops_it_before_anything_ends_and_the_directory_is_the_one_that_the_environment_file_names(request):
    """MIG-18: one after the other, a file of the settings directory is no JSON, no object, more than 640 KiB, a link that leads nowhere, to a file of root's or to a good one of the user's own, a directory, or below a directory that is a link: no link is followed: exit status 1 and a message that names the file, nothing of what it holds, before a session was asked to end or a unit stopped; every unit, container and file is as it was. MIG-17: that directory is the one that
    SANDBOX_SETTINGS_DIR names in the environment file; the default one beside it, whose files are broken too, is not looked at. With all of them good it goes through, and the volume has them."""
    stack_host.needed()
    h = stack_host.Host(of=BEFORE)
    request.addfinalizer(h.close)
    installed(h, SESSIONS)
    written(h, ELSEWHERE)
    h.sh(f"echo 'SANDBOX_SETTINGS_DIR={ELSEWHERE}' >>{ENVIRONMENT}; echo 'no JSON' >{SETTINGS}/settings.json; echo '[]' >{SETTINGS}/roles.json", user=NAME)
    h.sh("echo of-roots-alone >/root/theirs && chmod 600 /root/theirs")
    wrong = []
    for what, (name, how) in BROKEN.items():
        at = f"{ELSEWHERE}/{name}"
        h.sh(f"cp -a '{at}' /tmp/as-it-was", user=NAME)
        h.sh(how.replace("AT", shlex.quote(at)), user=NAME)
        before, heard = snapshot(h), len(events(h))
        done = migrate(h)
        message = done.said.partition("❌ migrate-to-stack.py: ")[2]
        if done.status != 1 or name not in message or "Traceback" in done.said:
            wrong.append(f"{what} ({name}): exit status {done.status}: {done.said[-600:]}")
            assert done.status == 1, f"MIG-18: it goes on though of {name} it cannot take over what it holds: {what}:\n{done.said[-2500:]}"
        if "a link to a good" in what or "that is a link" in what:
            if "link" not in message:
                wrong.append(f"{what} ({name}): it does not say that it is a link: {done.said[-600:]}")
        if (changed := differ(before, snapshot(h))) or [e for e in events(h)[heard:] if e["what"] in ("stop", "stopping")]:
            wrong.append(f"{what} ({name}): a session or a unit was ended first, or this is another: {changed[:5]}")
        if "of-roots-alone" in done.said or SECRETS[0] in done.said:
            wrong.append(f"{what} ({name}): SEC-135: it prints what the file holds")
        h.sh(f"rm -r '{at}'; mv /tmp/as-it-was '{at}'", user=NAME)
    assert not wrong, "MIG-18: " + "\n".join(wrong)
    done = migrate(h)
    assert done.status == 0, f"MIG-17: with every file good: exit status {done.status}:\n{done.said[-2500:]}"
    names = h.sh(f"grep -rl {SECRETS[0]} {KEPT}/state/credentials; grep -rl mueller.git {KEPT}/state/sessions").splitlines()
    assert len(names) == 2, f"MIG-17: of the directory that the environment file names the volume has {names}"
    assert ELSEWHERE in done.said, f"MIG-19: it does not name {ELSEWHERE} as what nothing reads any more:\n{done.said[-2500:]}"
