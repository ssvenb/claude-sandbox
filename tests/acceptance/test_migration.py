"""One whole run of the migration script (REQUIREMENTS.md › Installation and running › The migration script: MIG-04, MIG-05, MIG-08 to MIG-10, MIG-13 to MIG-15; SECURITY.md: SEC-134, SEC-135), on a host of the test's own (stack_host.py) with the version before installed by its own installers, a real Docker and a real systemd. Its sandbox service alone is played
(migrating.SERVICE), so that what is asked of it, and what ran meanwhile, is known; with the real one, and sessions that are resumed after it: test_stack_update.py. What it does where something goes otherwise, each on a host of its own: test_migration_cases.py. What it copies: test_migration_copy.py.

The script runs once for the file, as root, from a copy of root's own; each test looks at what it said, did and left."""
import re

import pytest

from acceptance import stack_host
from acceptance.migrating import (BIND, BROKER, DIRECTORIES, ENVIRONMENT, KEY, LAUNCHER, ORCHESTRATOR, OLD_UNITS, SCRIPT, SERVICES, SESSIONS, SWEEP, TOKENS, UNITS, WEB, container, differ, events, installed, left, listing, migrate, owned,
                                  snapshot)
from acceptance.stack_host import BEFORE, HOME, HOME_STATE as STATE, NAME

COPY = "/root/its own copy"
SAID = "/run/migration-said"
SECRETS = {"the environment file": "of-the-environment-file", "a run's credentials": "of-a-runs-credentials"}
KEPT = tuple(f"{STATE}/{at}" for at in ("sessions/0a1b2c3d/meta.json", "runs/0a1b2c.json", "agent/homes/claude/0a1b2c/settings.json", "plugin-data/plugins/of-before/entry"))  # of what stays in the state, a file each
LIVE = [s for s in SESSIONS if s["live"]]
# A module of the standard library's name each, that Python would take from the directory it is run in, or the script lies in, without `-I`.
TRAPS = ("json", "socket", "subprocess", "pathlib", "argparse")
CONTAINERS = {"sandbox-000001": ("run", "1234"), "sandbox-aaaaaa": ("create", "1234"), "claude-sandbox-demo-777777": ("run", "1234"), "sandbox-of-otto": ("run", "1777"), "somebodys": ("run", "")}
WRONG = {"not root": ({"by": NAME}, "root"), "no user of the host": ({"user": "ghost"}, "ghost"), "root": ({"user": "root"}, "root"), "another user than the broker's": ({"user": "otto"}, NAME)}

# What Docker answers where the script asks it for a version, {why: (a command that says it, what the script's message then names)}: a `docker` before the host's own on root's PATH, which hands every other command on.
OLD = "27.5.1"
ENGINES = {"an older one": (f"""/usr/bin/docker "$@" | sed "s/$(/usr/bin/docker version --format '{{{{.Server.Version}}}}' | sed 's/[.]/[.]/g')/{OLD}/g" """, (OLD, "28.0")), "it fails": ("echo 'no answer' >&2; exit 1", ("no answer",)), "it says nothing": ("exit 0", ("28.0",))}
STAND_IN = "/usr/local/sbin/docker"


@pytest.fixture(scope="module")
def host():
    """The host, migrated: `.before` its home before, `.done` what the script said, `.refused` what each of WRONG and of ENGINES was answered and changed before that, `.again` what a second run was and changed."""
    stack_host.needed()
    h = stack_host.Host(of=BEFORE)
    try:
        installed(h, SESSIONS)
        for name, (how, owner) in CONTAINERS.items():
            container(h, how, name, *([f"claude-sandbox.owner={owner}"] if owner else []))
        h.sh(f"""set -e
echo 'OF_THE_USER={SECRETS["the environment file"]}' >>{ENVIRONMENT}
mkdir -p {STATE}/credentials/runs/000001-1a2b3c4d/credentials {HOME}/.agent-workspaces/widget {HOME}/.local/share/claude-sandbox/data/p
echo {SECRETS["a run's credentials"]} >{STATE}/credentials/runs/000001-1a2b3c4d/credentials/token
mkdir -p {' '.join(at.rpartition('/')[0] for at in KEPT)}
echo kept | tee {' '.join(KEPT)} >/dev/null
echo kept | tee {HOME}/.agent-workspaces/widget/file {HOME}/.local/share/claude-sandbox/data/p/file {HOME}/.local/bin/mine >/dev/null
printf '[Service]\\nExecStart=/bin/sleep infinity\\n[Install]\\nWantedBy=default.target\\n' >{UNITS}/claude-sandboxes-of-mine.service
systemctl --user daemon-reload; systemctl --user enable --now claude-sandboxes-of-mine.service 2>&1""", user=NAME)
        h.sh(f"mkdir '{COPY}'; cp '{h.checkout}/{SCRIPT}' '{COPY}/' 2>/dev/null; for m in {' '.join(TRAPS)}; do echo 'raise SystemExit(\"a module beside the script was loaded\")' >'{COPY}'/$m.py; done")
        h.key = h.sh(f"python3 -I -c \"print(open('{KEY}', 'rb').read().hex())\"").strip()
        was = snapshot(h)
        h.refused = {}
        for why, how in {**{why: how for why, (how, _) in WRONG.items()}, **dict.fromkeys(ENGINES, {})}.items():
            if why in ENGINES:
                h.sh(f"cat >{STAND_IN} && chmod 755 {STAND_IN}", input=f"""#!/bin/sh
case " $* " in *" version "*|*" info "*|*" --version "*|*" -v "*) {ENGINES[why][0]} ;; *) exec /usr/bin/docker "$@" ;; esac
""")
            try:
                done = migrate(h, **how)
            except AssertionError as e:  # there is no script: each test says so
                done = e
            h.sh(f"rm -f {STAND_IN}")
            h.refused[why] = done, differ(was, was := snapshot(h)), events(h)
        h.before = listing(h, HOME)
        try:
            h.done = migrate(h, script=f"{COPY}/{SCRIPT}", shown=SAID)
            h.after, h.events = listing(h, HOME), events(h)
            was = snapshot(h)
            h.again = migrate(h), differ(was, snapshot(h))
        except AssertionError as e:
            h.done = e
        yield h
    finally:
        h.close()


@pytest.fixture
def migrated(host):
    """The host once the script is through; the test fails here where it was not."""
    if isinstance(host.done, AssertionError):
        raise host.done
    assert host.done.status == 0, f"MIG-15: the script ended with status {host.done.status}:\n{host.done.said[-3000:]}"
    return host


def at(host, what: str) -> list[int]:
    return [i for i, e in enumerate(host.events) if e["what"] == what]


@pytest.mark.parametrize("why", WRONG)
def test_MIG_05_a_wrong_user_or_one_whose_broker_is_anothers_stops_it_before_it_changes_anything(host, why):
    """MIG-05: run by NAME and not by root; for a user there is not; for root; and for OTTO, while the Docker broker of the version before is NAME's: exit status 1 and a message that names what is wrong, in the last case NAME; every unit runs as it did, no session was asked to stop, and every file and container is as it was."""
    done, changed, heard = host.refused[why]
    if isinstance(done, AssertionError):
        raise done
    assert done.status == 1 and WRONG[why][1] in done.said and "Traceback" not in done.said, f"MIG-05: {why}: exit status {done.status}: {done.said[-1500:]}"
    assert not changed, f"MIG-05: {why}: {changed}"
    assert not [e for e in heard if e["what"] in ("stop", "stopping")], f"MIG-05: {why}: {[(e['what'], e['of']) for e in heard]}"


@pytest.mark.parametrize("why", ENGINES)
def test_INST_146_STK_15_a_docker_engine_older_than_28_or_of_no_known_version_stops_it_before_it_changes_anything(host, why):
    """INST-146, STK-15, at which the installers of the new version would stop when the version before is gone: Docker's Engine is 27.5.1, or says no version: exit status 1 and a message that names the version found and the one needed, 28.0, or, where the question itself fails, why; every unit runs as it did, no session was asked to stop, and every file and container is as it was."""
    done, changed, heard = host.refused[why]
    if isinstance(done, AssertionError):
        raise done
    assert done.status == 1 and all(its in done.said for its in ENGINES[why][1]) and "Traceback" not in done.said, f"INST-146: {why}: exit status {done.status}: {done.said[-1500:]}"
    assert not changed, f"INST-146: {why}: {changed}"
    assert not [e for e in heard if e["what"] in ("stop", "stopping")], f"INST-146: {why}: {[(e['what'], e['of']) for e in heard]}"


def test_MIG_04_from_a_copy_of_roots_own_with_nothing_beside_it_and_nobody_to_answer_it_moves_all_in_one_run(migrated):
    """MIG-04, MIG-10, MIG-13: run on a terminal nobody types at, from a directory of root's where the script lies alone, beside files that Python without `-I` would take for its own modules: exit status 0, and of the version before nothing is left: no unit, of a service's, a driver's or the sweep's, no launcher of the web UI's, no broker, no service key and no token, no container of NAME's."""
    assert not left(migrated), f"MIG-04, MIG-10, MIG-13: there is still: {left(migrated)}\n{migrated.done.said[-2500:]}"


def test_MIG_08_before_anything_ends_one_line_says_how_many_sessions_do_and_what_is_lost(migrated):
    """MIG-08: as the first unit was told to stop and the first session was, the terminal had one line already that says that 2 sessions end (a third had ended before) and that what is not pushed from /workspace is lost; and there is no second."""
    first = next(e for e in migrated.events if e["what"] in ("stopping", "stop"))
    for when, said in ((f"as {first['of']} was told to stop", first["said"]), ("at the end", migrated.done.said)):
        lines = [line for line in said.splitlines() if "/workspace" in line]
        assert len(lines) == 1 and re.search(r"\b2\b", lines[0]) and "lost" in lines[0], f"MIG-08: {when}: {lines}: it had said:\n{said[-1500:]}"


def test_MIG_09_the_drivers_and_the_sweep_first_then_every_session_at_once_with_the_services_there(migrated):
    """MIG-09: as the first session was told to stop neither the web UI, the orchestrator driver nor the sweep's timer ran any more, and each service did; each of the two that ran was told so, once, both before either had ended, and the one that had ended was not; and as each run's hooks were through every service still ran and none had been told to stop."""
    order = [(e["what"], e["of"]) for e in migrated.events if e["what"] != "connected"]
    stops, overs = at(migrated, "stop"), at(migrated, "over")
    assert stops and not {WEB, ORCHESTRATOR, *SWEEP} & set(migrated.events[stops[0]]["active"]), f"MIG-09: as the first session was told to stop there ran {migrated.events[stops[0]]['active'] if stops else 'no session told to'}: {order}"
    assert sorted(migrated.events[i]["of"] for i in stops) == sorted(s["id"] for s in LIVE), f"MIG-09: told to stop were {[migrated.events[i]['of'] for i in stops]}: {order}"
    assert len(overs) == 2 and all(migrated.events[i]["together"] for i in overs), f"MIG-09: one session waited for another to end: {order}"
    for i in (*stops, *overs):
        assert set(SERVICES) <= set(migrated.events[i]["active"]), f"MIG-09: at {order} a service was gone: there ran {migrated.events[i]['active']}"
    ended = [i for i in at(migrated, "stopping") if migrated.events[i]["of"] in SERVICES]
    assert ended and min(ended) > max(overs), f"MIG-09, MIG-10: a service was told to stop while a run was ending: {order}"


def test_MIG_10_every_container_with_NAMEs_label_goes_before_the_services_do_and_no_other(migrated):
    """MIG-10: the agent's container of a run, one of a run that has ended and a demo's, each with the owner's label and NAME's uid, are removed, all before the first service was told to stop, by Docker's own events; another user's and one without the label are there and run."""
    assert not owned(migrated), f"MIG-10: {owned(migrated)}"
    assert migrated.docker("ps", "--format", "{{.Names}}").split() and set(migrated.docker("ps", "--format", "{{.Names}}").split()) == {"sandbox-of-otto", "somebodys"}, "MIG-10: another's container was removed or ended"
    destroyed = {name: int(when) for name, when in (line.split() for line in migrated.sh("docker events --since 1h --until \"$(date +%s.%N)\" --filter event=destroy --format '{{.Actor.Attributes.name}} {{.TimeNano}}'").splitlines())}
    first = min(e["at"] for e in migrated.events if e["what"] == "stopping" and e["of"] in SERVICES)
    ours = [name for name, (_, owner) in CONTAINERS.items() if owner == "1234"]
    assert all(destroyed.get(name, first) < first for name in ours), f"MIG-10: as the first service was told to stop these were there: {[n for n in ours if destroyed.get(n, first) >= first]}"


def test_MIG_13_nothing_else_of_the_home_is_another(migrated):
    """MIG-13, SEC-134: of the home there are gone the old units with their drop-ins, the web UI's launcher, the environment file, the service key and the two tokens alone; all else is as it was: a unit of NAME's own whose name begins alike, which runs, the settings; and of the three directories that the script copies from all that no service of before writes by itself: the sessions, the
    runs' records, the home copies, the plugins' and the projects' data, what lies in ~/.agent-workspaces; and nothing there is root's."""
    changed = {path for path in {*migrated.before, *migrated.after} if migrated.before.get(path) != migrated.after.get(path)}
    # What the services of before keep there by themselves, and the played one's records of its runs.
    may = re.compile("|".join([rf"{re.escape(STATE)}/.*(daemon\.sock|\.lock)", rf"{re.escape(STATE)}/(delegation|agent|credentials|credproxy|plugin-data|poll)/.*", rf"{re.escape(STATE)}/sessions/runs(/.*)?", re.escape(ENVIRONMENT), re.escape(KEY), *map(re.escape, TOKENS),
                               rf"{re.escape(UNITS)}/(.*\.wants/)?({'|'.join(map(re.escape, OLD_UNITS))})(\.d(/.*)?)?", rf"{re.escape(UNITS)}/[a-z.]+\.wants", re.escape(LAUNCHER), rf"{re.escape(HOME)}/\.local/share/systemd(/.*)?",
                               r".*/__pycache__(/.*)?"]))
    wrong = sorted(path for path in changed if not may.fullmatch(path))
    assert not wrong, f"MIG-13: in the home these are another than before: {wrong[:20]}"
    assert all(at in migrated.before for at in KEPT), "the check itself"
    assert not changed & set(KEPT), f"MIG-13: of the state these are another: {sorted(changed & set(KEPT))}"
    roots = [path for path, its in migrated.after.items() if its[1] == 0 and migrated.before.get(path, [None] * 4)[1] != 0]
    assert not roots, f"SEC-134: the script left files of root's in the home: {roots[:10]}"
    assert migrated.sh("systemctl --user is-active claude-sandboxes-of-mine.service", user=NAME).strip() == "active", "MIG-13: a unit of NAME's own was ended"


def test_SEC_134_the_sandbox_service_of_before_is_asked_as_NAME(migrated):
    """SEC-134: whoever connected to that service's socket, which lies in NAME's home, was NAME, not root."""
    who = {e["of"] for e in migrated.events if e["what"] == "connected"}
    assert who == {str(stack_host.UID)}, f"SEC-134: the uids that connected: {who}"


def test_SEC_135_it_prints_no_key_no_token_and_nothing_of_the_environment_file(migrated):
    """SEC-135."""
    for what, secret in {**SECRETS, "the service key": migrated.key}.items():
        assert secret and secret not in migrated.done.said, f"SEC-135: it prints {what}:\n{migrated.done.said}"


def test_MIG_15_it_says_what_ended_what_it_removed_how_the_web_UI_was_bound_and_what_comes_next(migrated):
    """MIG-15: after the line of what is lost: each session that ended by its id, project and title, and that it can be resumed with its conversation, of the one that had ended before nothing; each old unit, the launcher, root's copy of the broker, the service key and the tokens as removed; `--bind HOST` as the web UI's old unit had it, for ./install.sh; the three directories that it left, with the command that removes them (test_migration_copy.py runs it); and, last, the two commands that come next, in their
    order, install-host.sh's with NAME."""
    said = migrated.done.said
    _, _, after = said.partition("/workspace")
    for s in LIVE:
        assert [line for line in after.splitlines() if all(word in line for word in (s["id"], s["project"], s["title"]))], f"MIG-15: the session {s['id']} is not named by its id, project and title:\n{said}"
    assert re.search(r"\bresum", after) and "conversation" in after, f"MIG-15: it does not say that they can be resumed with their conversation:\n{said}"
    assert SESSIONS[0]["id"] not in said and SESSIONS[0]["title"] not in said, f"MIG-15: it names a session that it did not end:\n{said}"
    unnamed = [what for what in (*(u for u in OLD_UNITS if u != SWEEP[1]), "claude-sandbox-web", BROKER, KEY, *TOKENS) if what not in after]
    assert not unnamed, f"MIG-15: it does not say that it removed {unnamed}:\n{said}"
    assert re.search(rf"--bind[ =]{re.escape(BIND)}\b", after), f"MIG-15: `--bind {BIND}` is not named:\n{said}"
    unnamed = [at for at in DIRECTORIES if at not in after]
    assert not unnamed and "sudo " in after, f"MIG-15: it does not say that it left {unnamed}, or not how to remove them:\n{said}"
    first, second = after.rfind(f"install-host.sh --user {NAME}"), after.rfind("/install.sh")
    assert 0 <= first < second, f"MIG-15: the two commands that come next are not named in their order:\n{said}"


def test_MIG_15_it_says_that_lingering_is_needed_no_longer_and_leaves_it_on(migrated):
    """MIG-15, INST-158: lingering is on for NAME, as the version before needed it: the script says that the sandbox needs it no longer and names the command that switches it off, before the two that come next, and switches nothing off itself: it is NAME's, who may have it for something else."""
    said = migrated.done.said
    lines = [i for i, line in enumerate(said.splitlines()) if f"sudo loginctl disable-linger {NAME}" in line]
    assert len(lines) == 1 and re.search(r"\blinger", said) and re.search(r"no longer|not .*any more", " ".join(said.splitlines()[max(0, lines[0] - 2):lines[0] + 1])), f"MIG-15: it does not say that lingering is needed no longer, or not how it is switched off:\n{said[-2500:]}"
    assert said.index("disable-linger") < said.rfind("/install.sh"), "MIG-15: it is said after what comes next"
    assert migrated.sh(f"loginctl show-user {NAME} --property=Linger").strip() == "Linger=yes", "MIG-15: lingering was switched off"


def test_MIG_14_run_again_it_changes_nothing_says_so_and_ends_with_status_0(migrated):
    """MIG-14: nothing of the version before is there any more: a second run says so, ends with exit status 0 and changes no file, unit or container."""
    done, changed = migrated.again
    assert done.status == 0 and re.search(r"\bnothing\b", done.said, re.I) and "/workspace" not in done.said, f"MIG-14: exit status {done.status}:\n{done.said[-1500:]}"
    assert not changed, f"MIG-14: {changed}"
