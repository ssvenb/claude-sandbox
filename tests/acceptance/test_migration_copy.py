"""What the migration script copies into the stack's volume (REQUIREMENTS.md › Installation and running › The migration script: MIG-10, MIG-11, MIG-13 to MIG-15; › The services' containers: STK-21; › Storage: STO-12; › Plugins › data-mounts: DM-03; SECURITY.md: SEC-134, SEC-135; ARCHITECTURE.md › The migration to the stack), in one whole run of it on a host of the test's own
(stack_host.py) with the version before installed and what such a version leaves in the home (migrating.plant), and then the two installers. A copy that fails, is cut short, takes long or finds no room: test_migration_copy_cases.py; sessions of the real service of before, resumed after it: test_stack_update.py. It goes with the script (MIG-16)."""
import json
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.migrating import DIRECTORIES, HELD, KEY, SECRET, SERVICES, SESSIONS, about, at_home, differs, events, in_volume, installed, migrate, plant
from acceptance.stack_host import BEFORE, HOME, HOME_DATA as DATA, HOME_STATE as STATE, KEPT, NAME, UID, VOLUME, answering, kept
from real.acceptance.stack.stack_runs import GROUP, Runs, inside, lay_out, project

BULK = 200  # MB of a run's home copy
WHO = {"id", "ui", "run_id", "key", "started", "meta", "locks"}  # of a session's record (ARCHITECTURE.md, What each service keeps), as the stack's sandbox service writes it


def conversation(n: int, exit) -> dict:
    """What the service of before kept of a chat that ended, or was running (`exit` None), before its agent had taken the last prompt."""
    waits = {"type": "user", "id": "u2", "text": f"the prompt that waits in {n}", "queued": True}
    said = [{"type": "user", "id": "u1", "text": f"the first prompt of {n}"}, {"type": "text", "id": "t1", "text": f"the answer in {n}"}, waits]
    return {"exit": exit, "events": said + ([{"type": "exit", "code": exit}] if exit is not None else []), "info": {}, "todos": [], "tasks": [], "ready": False, "state": "idle", "waiting": [[waits, {"type": "prompt", "text": waits["text"]}]], "pending": {},
            "title": f"the title in {n}", "tool": None, "said": "", "cost": None, "context": None, "sent": 2, "offset": 0, "sides": {}, "sided": 0, "stopped_in": None, "killed": [], "resuming": None}


THEIRS = {"project": "kept", "kind": "run", "role": "", "branch": "b"}
# {what: (its id, who it is, what is known of it)}: chats of before, none of which its service has in its list any more.
RECORDS = {
    "one that has ended": ("11111111", {"id": "11111111", "ui": "chat", "run_id": "aaaaa1", "key": "kept/aaaaa1", "started": 1.0, "meta": THEIRS, "locks": {}}, conversation(1, 0)),
    "one whose end was missed": ("22222222", {"id": "22222222", "ui": "chat", "run_id": "aaaaa2", "key": "kept/aaaaa2", "started": 2.0, "meta": THEIRS, "locks": {}}, conversation(2, None)),
    "one that the web UI's server wrote": ("33333333", {"id": "33333333", "run_id": "aaaaa3", "started": 3.0, **THEIRS}, conversation(3, 1)),
}


@pytest.fixture(scope="module")
def host():
    """The host, migrated, both installers run after it: `.home` what was in the home of HELD before, `.volume` what was in the volume right after the script; `.found` where in it a secret was then."""
    stack_host.needed()
    h = stack_host.Host(of=BEFORE)
    try:
        installed(h, SESSIONS)
        plant(h, BULK)
        for sid, who, known in RECORDS.values():
            for name, holds in (("meta", who), ("state", known)):
                h.sh(f"umask 077; mkdir -p {STATE}/sessions/{sid} && cat >{STATE}/sessions/{sid}/{name}.json", user=NAME, input=json.dumps(holds))
            h.sh(f"umask 077; echo printed >{STATE}/sessions/{sid}/out; mkdir -p {STATE}/runs", user=NAME)
        h.home, h.key = at_home(h), h.sh(f"python3 -I -c \"print(open('{KEY}', 'rb').read().hex())\"").strip()
        h.took = occupied(h)
        lay_out(h)  # what NAME had entered in the version before, which the stack has from the script alone (MIG-17: test_migration_settings.py)
        project(h, "kept", {"data-mounts": {"enabled": True}})
        try:
            h.done = migrate(h, timeout=900)
        except AssertionError as e:
            h.done = e
            yield h
            return
        h.volume, h.after, h.events = in_volume(h), at_home(h), events(h)
        h.tops = h.run(f"ls -A {KEPT}").said.split()
        h.found = json.loads(h.python(SEARCH, KEPT, h.key, SECRET.encode().hex(), user="root"))
        h.written = [int(t) for t in h.python(WRITTEN, *(kept(at) for at in HELD), user="root").split()]
        h.records = {what: {name: h.run(f"cat {kept(STATE)}/sessions/{sid}/{name}").said for name in ("meta.json", "state.json", "out")} for what, (sid, _, _) in RECORDS.items()}
        h.prepared, h.installed = h.install_host(), h.install()
        yield h
    finally:
        h.close()


SEARCH = """import json, os, sys
found = []
for at, _, files in os.walk(sys.argv[1]):
    for path in (os.path.join(at, f) for f in files):
        if os.path.isfile(path) and not os.path.islink(path):
            with open(path, "rb") as f:
                holds = f.read()
            found += [path for its in sys.argv[2:] if bytes.fromhex(its).strip() in holds]
print(json.dumps(found))
"""
# When the kernel last saw each file change (ctime, which no program sets).
WRITTEN = """import os, sys
for top in sys.argv[1:]:
    for at, _, files in os.walk(top):
        print(*(os.lstat(os.path.join(at, f)).st_ctime_ns for f in files))
"""


def occupied(host) -> int:
    return int(host.sh(f"du -s --total --block-size=1 {' '.join(DIRECTORIES)} | tail -n 1").split()[0])


@pytest.fixture
def migrated(host):
    if isinstance(host.done, AssertionError):
        raise host.done
    assert host.done.status == 0, f"MIG-15: the script ended with status {host.done.status}:\n{host.done.said[-3000:]}"
    return host


@pytest.fixture
def stack(migrated):
    """The host with the stack up on what was copied."""
    for command, done in (("install-host.sh", migrated.prepared), ("./install.sh", migrated.installed)):
        assert done.status == 0, f"the check itself: {command} after the migration: exit status {done.status}:\n{done.said[-2500:]}"
    answering(migrated)
    return migrated


def test_MIG_11_each_file_is_in_the_volume_with_its_content_owner_mode_and_time_and_each_link_as_a_link(migrated):
    """MIG-11, STO-12: of a run's home copy, a plugin's data, an agent's record of a run and a project's data: files of NAME's, and ones that containers wrote as root and as another uid, read-only, setuid and unreadable ones, names with a line break and bytes that are no text, links that lead nowhere, to /etc/shadow and to themselves, 200 MB in one file and 4000 small ones, and the directories
    they lie in: each is at the place where the stack's containers find it, with its content, owner, mode and time, and each link as a link. In the home all is as it was."""
    wrong = differs(migrated.home, migrated.volume)
    assert not wrong, f"MIG-11: {len(wrong)} of {len(migrated.home)} are not as they were: {wrong[:10]}"
    wrong = differs(migrated.home, migrated.after)
    assert not wrong, f"MIG-13: in the home these are another than before: {wrong[:10]}"


def test_MIG_11_STK_21_the_volume_is_made_as_roots_program_makes_it(migrated):
    """MIG-11, STK-21: there is one volume, `claude-sandbox-<uid>`, with the label of its owner; the directories in it are NAME's, 0700, and beside them nothing is left of the script's own (ARCHITECTURE.md, A copy cut short)."""
    assert [v for v in migrated.docker("volume", "ls", "--quiet").split() if "claude" in v] == [VOLUME], "STK-21: not one volume of that name"
    assert (json.loads(migrated.docker("volume", "inspect", VOLUME))[0]["Labels"] or {}).get("claude-sandbox.owner") == str(UID), "STK-21: it has not its owner's label"
    assert {"state", "data"} <= set(migrated.tops) <= {"state", "data", "workspaces"}, f"MIG-11: right after the script the volume holds {migrated.tops}"
    said = migrated.sh(f"stat -c '%u %a' {KEPT}/state {KEPT}/data").splitlines()
    assert said == [f"{UID} 700"] * 2, f"STK-21: {said}"


def test_MIG_10_nothing_is_copied_before_all_of_the_version_before_is_gone(migrated):
    """MIG-10: no file of the copy was written before the last run's hooks were through and the last service was told to stop."""
    last = max(e["at"] for e in migrated.events if e["what"] == "over" or e["what"] == "stopping" and e["of"] in SERVICES)
    assert migrated.written and min(migrated.written) > last, f"MIG-10: {len([t for t in migrated.written if t <= last])} of {len(migrated.written)} files were copied while something of before ran"


def test_SEC_135_no_key_no_token_and_no_credential_of_a_run_is_in_the_volume_nor_what_the_stack_makes_itself(migrated):
    """SEC-135, MIG-11 (ARCHITECTURE.md, The migration to the stack, the table): the service key, a run's credentials, and what lies in credproxy/, delegation/, poll/ and the open runs' directories of before, in ~/.agent-workspaces and of VS Code is nowhere in the volume, by whichever name; and the script printed none of it."""
    assert migrated.volume, "MIG-11: nothing was copied, which is no copy without them"
    assert not migrated.found, f"SEC-135: of the key and of what stays in the home there is in the volume: {sorted(set(migrated.found))}"
    assert migrated.key not in migrated.done.said and SECRET not in migrated.done.said, "SEC-135: the script printed it"


@pytest.mark.parametrize("what", RECORDS)
def test_MIG_11_a_sessions_record_is_in_the_volume_in_the_form_the_stack_writes_it(migrated, what):
    """MIG-11 ("what the stack reads in another form … in that form"): a session whose record names its project, kind, role and branch beside its id, as the web UI's server once wrote it, has in the copy the record that the stack's service writes, its project and run as its key; and in each that has ended, no prompt waits any more: it is marked as not delivered. What it printed is as it was."""
    sid, who, known = RECORDS[what]
    assert all(said.startswith("{") for said in (migrated.records[what]["meta.json"], migrated.records[what]["state.json"])), f"MIG-11: the session's record is not in the volume: {migrated.records[what]}"
    record, state = (json.loads(migrated.records[what][name]) for name in ("meta.json", "state.json"))
    assert set(record) == WHO and record["id"] == sid and record["key"] == f"kept/{who['run_id']}" and record["meta"] == THEIRS and record["ui"] == "chat" and record["started"] == who["started"], f"MIG-11: {record}"
    assert [e["text"] for e in state["events"] if "text" in e] == [e["text"] for e in known["events"] if "text" in e] and state["title"] == known["title"], f"MIG-11: the conversation is another: {state}"
    if known["exit"] is not None:
        [waited] = [e for e in state["events"] if e.get("id") == "u2"]
        assert waited.get("undelivered") is True and "queued" not in waited, f"MIG-11: the session has ended, and its prompt waits still: {waited}"
    assert migrated.records[what]["out"] == "printed\n", f"MIG-11: {migrated.records[what]['out']}"


def test_MIG_11_STO_12_every_session_of_before_is_listed_with_its_conversation_and_none_says_that_a_prompt_waits(stack):
    """MIG-11, STO-12, SBX-49: after ./install.sh each of those sessions is listed, under its project and run, as ended and not lost, the one whose end was missed too; its conversation is what it was, and the prompt that its agent never took is said to be not delivered, not to wait."""
    runs, wrong = Runs(stack), []
    listed = stack.until(lambda: (now := runs.sessions()) and all(now.get(sid, {}).get("exit") is not None for sid, _, _ in RECORDS.values()) and now, 60, 1) or runs.sessions()
    for n, (what, (sid, who, _)) in enumerate(RECORDS.items(), 1):
        its = listed.get(sid)
        if its is None or its["exit"] is None or its["lost"] or its["key"] != f"kept/{who['run_id']}" or its["meta"].get("project") != "kept" or its["title"] != f"the title in {n}":
            wrong.append(f"{what} is listed as {its}")
            continue
        snapshot = runs.ask("snapshot", id=sid).get("ok") or {}
        texts = [e.get("text") for e in snapshot.get("events", []) if e["type"] in ("user", "text")]
        waited = [e for e in snapshot.get("events", []) if e.get("text") == f"the prompt that waits in {n}"]
        if texts[:2] != [f"the first prompt of {n}", f"the answer in {n}"] or len(waited) != 1 or waited[0].get("queued") or waited[0].get("undelivered") is not True:
            wrong.append(f"the conversation of {what} is {snapshot.get('events')}")
    assert not wrong, "MIG-11: " + "\n".join(wrong)


def test_MIG_11_DM_03_a_projects_next_run_has_at_data_what_it_held(stack):
    """MIG-11, DM-03: a run of the project whose data lay in the home finds it at /data: what was put there by hand, and what a container wrote as root."""
    runs = Runs(stack)
    try:
        there = inside(stack, runs.start(project="kept").up().agent, "import json; print(json.dumps([open(f'/data/{name}').read() for name in ('by-hand', 'sub/of-a-container')]))")
        assert there == ["put there by hand before the update", "of-roots"], f"MIG-11: at /data there is {there}"
    finally:
        runs.end()


def test_MIG_15_the_three_directories_are_named_with_their_size_and_a_command_that_removes_them(stack):
    """MIG-15, MIG-13, STK-29: the script named the three directories, their size (over 200 MB) and the command that removes them, `sudo rm -rf` with each path. Run as root as it was printed, with the stack up: nothing is left of the three; every service still answers, run.sh works, and NAME's settings are there."""
    said = stack.done.said
    assert all(at in said for at in DIRECTORIES), f"MIG-15: not each of the three is named:\n{said[-2500:]}"
    assert about(stack.took, "\n".join(line for line in said.splitlines() if not line.startswith("▸"))), f"MIG-15: they hold {stack.took} bytes, which it does not name:\n{said[-2500:]}"
    commands = [line[line.index("sudo "):].strip(" `") for line in said.splitlines() if "sudo " in line and any(at in line.partition("sudo ")[2] for at in DIRECTORIES)]
    assert commands, f"MIG-15: no command that removes them:\n{said[-2500:]}"
    assert all(re.search(rf"sudo rm -rf\b.*{re.escape(at)}(?=['\" ]|$)", "\n".join(commands), re.M) for at in DIRECTORIES), f"MIG-15: no `sudo rm -rf` of each of the three: {commands}"
    for command in commands:
        stack.sh('sudo() { "$@"; }\n' + command)
    assert not (there := [at for at in DIRECTORIES if stack.run(f"test -e {at}").status == 0]), f"MIG-15: `{commands}` leaves {there}"
    assert stack.run(f"test -e {HOME}/.config/claude-sandbox/groups/{GROUP}.json").status == 0, "MIG-15: it removes NAME's settings"
    answering(stack)
    listed = stack.run(f"cd / && {shlex.quote(stack.checkout)}/run.sh --list", user=NAME)
    assert listed.status == 0, f"MIG-15, SEC-125: run.sh goes by what was in the home: {listed.said[-1500:]}"
    assert not differs({path: its for path, its in stack.home.items() if path.startswith(f"{DATA}/")}, {path: its for path, its in in_volume(stack).items() if path.startswith(f"{DATA}/")}), "MIG-15: it removes something of the volume"
