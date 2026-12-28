"""What the migration script does where something goes otherwise (REQUIREMENTS.md › Installation and running › The migration script: MIG-08 to MIG-10, MIG-13, MIG-14; SECURITY.md: SEC-134): a session that never ends, a sandbox service that does not answer, a run cut short, a part that cannot be removed, links of NAME's in the home, a host with little or nothing of the version
before. Each on a host of its own (stack_host.py, migrating.py), so that any worker may take any. The run where all goes well: test_migration.py."""
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.migrating import BROKER, ENVIRONMENT, KEY, LAUNCHER, PLACE, SANDBOX_UNIT, SERVICES, SESSIONS, UNITS, container, differ, engine, events, installed, left, listing, migrate, snapshot
from acceptance.stack_host import BEFORE, HOME, HOME_STATE as STATE, NAME, UID, VOLUME


@pytest.fixture
def host():
    stack_host.needed()
    h = stack_host.Host(of=BEFORE)
    try:
        yield h
    finally:
        h.close()


def a_run_left(host, name: str = "sandbox-000001") -> None:
    container(host, "run", name, f"claude-sandbox.owner={UID}")


def through(host, done, what: str) -> None:
    assert done.status == 0, f"{what}: exit status {done.status}:\n{done.said[-3000:]}"
    assert not left(host), f"{what}: there is still {left(host)}:\n{done.said[-3000:]}"


def test_MIG_09_a_session_that_does_not_end_is_waited_for_120_s_and_the_migration_goes_on(host):
    """MIG-09, MIG-10: one of two sessions never ends, and its run's container is there still: no service is told to stop before 120 s after the last session was asked to (5 s left for the clocks), then the container is removed and all else is done: exit status 0."""
    installed(host, [{**s, "stays": s["id"] == SESSIONS[1]["id"]} for s in SESSIONS])
    a_run_left(host)
    done = migrate(host)
    through(host, done, "MIG-09")
    asked = [e["at"] for e in events(host) if e["what"] == "stop"]
    ended = [e["at"] for e in events(host) if e["what"] == "stopping" and e["of"] in SERVICES]
    assert len(asked) == 2 and ended, f"MIG-09: {[(e['what'], e['of']) for e in events(host)]}"
    waited = (min(ended) - max(asked)) / 1e9
    assert waited >= 115, f"MIG-09: it went on after {waited:.0f} s"


def test_MIG_08_MIG_10_a_sandbox_service_that_does_not_answer_holds_nothing_up_and_is_said(host):
    """MIG-08, MIG-10: the sandbox service of before is stopped, its socket's file there still, and the container of a run runs: before the first unit is told to stop one line says that it cannot tell how many sessions end, and that what is not pushed from /workspace is lost; the container is removed, before the services' units are stopped, and all else
    is done; ~/.local/bin/claude-sandbox-web, which links to something of NAME's own there, stays (MIG-13): exit status 0. Lingering is off for NAME by then: nothing is said of it (MIG-15)."""
    installed(host, SESSIONS)
    host.sh(f"systemctl --user stop {SANDBOX_UNIT}", user=NAME)
    assert host.run(f"test -S {STATE}/sessions/daemon.sock").status == 0, "the check itself"
    host.sh(f"ln -sfn {HOME}/of-mine/web {LAUNCHER}", user=NAME)
    host.sh(f"rm /var/lib/systemd/linger/{NAME}")  # the user manager that runs goes on, as in a session of NAME's
    assert host.sh(f"loginctl show-user {NAME} --property=Linger").strip() == "Linger=no", "the check itself: lingering is on"
    before = len(events(host))
    a_run_left(host)
    done = migrate(host, shown="/run/migration-said")
    through(host, done, "MIG-10")
    of_it = events(host)[before:]
    for when, said in (("as the first unit was told to stop", of_it[0]["said"]), ("at the end", done.said)):
        lines = [line for line in said.splitlines() if "/workspace" in line]
        assert len(lines) == 1 and "lost" in lines[0] and re.search(r"\b(cannot|can't|not)\b.*\b(tell|say|know|told|known)\b", lines[0]), f"MIG-08: {when}: {lines}: it had said:\n{said[-1500:]}"
    [removed] = host.sh("docker events --since 1h --until \"$(date +%s.%N)\" --filter event=destroy --filter container=sandbox-000001 --format '{{.TimeNano}}'").split()
    services = [e["at"] for e in of_it if e["what"] == "stopping" and e["of"] in SERVICES]
    assert services and int(removed) < min(services), "MIG-10: a service's unit was told to stop while the container of a run was there"
    assert host.sh(f"readlink {LAUNCHER}").strip() == f"{HOME}/of-mine/web", "MIG-13: a link of NAME's own was removed"
    assert "linger" not in done.said, f"MIG-15: it speaks of lingering, which is off:\n{done.said[-1500:]}"


# --- MIG-14: cut short ----------------------------------------------------------------------------------------------------------------

# Kills every process of the script as soon as a line of the played installation says so, or a file is gone; says in /root/cut that it did.
CUT = r"""
import json, os, signal, sys, time
what, end = sys.argv[1], time.monotonic() + 300
def now():
    if what.startswith("/"):
        return not os.path.lexists(what)
    with open("/opt/of-before/events") as f:
        return any(e["what"] == what.partition(" ")[0] and e["of"].startswith(what.partition(" ")[2]) for e in map(json.loads, f.read().splitlines()))
def ours():
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                words = f.read().split(b"\0")
        except OSError:
            continue
        if words[0].rpartition(b"/")[2].startswith(b"python") and any(w.endswith(b"/migrate-to-stack.py") for w in words):
            yield int(pid)
while not now() and time.monotonic() < end:
    time.sleep(0.002)
killed = 0
for pid in ours():
    try:
        os.kill(pid, signal.SIGKILL)
        killed += 1
    except OSError:
        pass
with open("/root/cut", "w") as f:
    f.write(str(killed))
"""
MOMENTS = {"as the first driver is stopped": "stopping claude-sandbox-", "as the sessions are asked to end": "stop", "as the first session is over": "over", "as a service is stopped": "stopping claude-sandbox-credentials", "as a unit is removed": f"{UNITS}/{SERVICES[0]}",
           "as root's copy of the broker is removed": f"{BROKER}/broker.py"}


@pytest.mark.parametrize("moment", MOMENTS)
def test_MIG_14_MIG_13_cut_short_at_any_moment_the_next_run_does_the_rest(host, moment):
    """MIG-14, MIG-13: the script is killed at some moment after one of those of MOMENTS (which one exactly is no matter: what follows holds for any): the sandbox service's unit is there still, unless all else is done; run again it does what is left, and the host is as after one whole run: exit status 0."""
    installed(host, SESSIONS)
    a_run_left(host)
    host.sh("cat >/root/cut.py", input=CUT)
    host.sh(f"systemd-run --quiet --collect --unit cs-test-cut python3 -I /root/cut.py {shlex.quote(MOMENTS[moment])}")
    migrate(host)
    assert host.until(lambda: host.run("test -s /root/cut").status == 0, 60), "the check itself: the moment never came"
    if host.run(f"test -e {UNITS}/{SANDBOX_UNIT}").status != 0:
        assert not left(host), f"MIG-13: {SANDBOX_UNIT} was removed, and there was still {left(host)}"
    done = migrate(host)
    through(host, done, f"MIG-14: after it was killed {moment}")


# {what: the directory that holds it}: once that is root's, NAME, as whom the script removes what lies in the home (SEC-134), cannot remove it.
OBSTACLES = {"the environment file": f"{HOME}/.config/claude-sandbox", "the web UI's launcher": f"{HOME}/.local/bin", "the drop-in of another service's unit": f"{UNITS}/{SERVICES[0]}.d", "the service key": STATE}


def test_MIG_13_the_sandbox_services_unit_goes_last_so_that_install_sh_refuses_until_all_else_is_done(host):
    """MIG-13, MIG-14: one of the things that the script is to remove cannot be, each alone in the way once: the script ends with exit status 1 and says why, and the sandbox service's unit is there still; once nothing is in the way it does what is left: exit status 0."""
    installed(host, SESSIONS)
    first = f"{UNITS}/{SERVICES[0]}"
    host.sh(f"mkdir {PLACE}/kept && cp -a {ENVIRONMENT} {LAUNCHER} {KEY} {first} {first}.d {PLACE}/kept/", user=NAME)
    wrong = []
    for what, folder in OBSTACLES.items():
        # What the run before removed is there again.
        host.sh(f"cp -a {PLACE}/kept/environment {ENVIRONMENT}; cp -a {PLACE}/kept/service.key {KEY}; cp -a --remove-destination {PLACE}/kept/claude-sandbox-web {LAUNCHER}; cp -a {PLACE}/kept/{SERVICES[0]} {first}; mkdir -p {first}.d; cp -a {PLACE}/kept/{SERVICES[0]}.d/. {first}.d/", user=NAME)
        host.sh(f"chown root:root {folder} && chmod 755 {folder}")
        done = migrate(host)
        host.sh(f"chown {NAME}: {folder} && chmod 700 {folder}")
        if done.status != 1 or "Traceback" in done.said:
            wrong.append(f"{what} could not be removed: exit status {done.status}:\n{done.said[-1200:]}")
        if host.run(f"test -e {UNITS}/{SANDBOX_UNIT}").status != 0:
            wrong.append(f"{what} could not be removed, and {SANDBOX_UNIT} is gone: ./install.sh would go on")
            break
    assert not wrong, "MIG-13: " + "\n".join(wrong)
    through(host, migrate(host), "MIG-14")


# --- MIG-14, MIG-13: little or nothing of the version before ------------------------------------------------------------------------------------------------

def test_MIG_14_MIG_20_with_nothing_of_the_version_before_it_changes_nothing_and_with_the_broker_alone_it_removes_that(host):
    """MIG-14: a host on which nothing of the sandbox was ever installed: the script says so, changes nothing and ends with exit status 0; MIG-20: also where Docker Engine is too old, of which it says nothing. MIG-13: then the install-host.sh of the version before was run and its ./install.sh never: the broker, which install-host.sh stops at (MIG-02), is removed; exit status 0."""
    host.updated()
    before = snapshot(host)
    done = migrate(host)
    assert done.status == 0 and re.search(r"\bnothing\b", done.said, re.I) and "/workspace" not in done.said, f"MIG-14: exit status {done.status}:\n{done.said[-1500:]}"
    assert not differ(before, snapshot(host)), f"MIG-14: {differ(before, snapshot(host))}"
    with engine(host, "an older one"):
        done = migrate(host)
    assert done.status == 0 and "27.5.1" not in done.said and not differ(before, snapshot(host)), f"MIG-20: with nothing to move, exit status {done.status}:\n{done.said[-1500:]}"
    host.sh("git checkout --quiet HEAD~1 && git checkout --quiet -B main", user=NAME, env={"GIT_DIR": f"{host.checkout}/.git", "GIT_WORK_TREE": host.checkout})
    assert host.install_host().status == 0 and host.run(f"test -e {BROKER}/broker.py && ! test -e {BROKER}/stack.py").status == 0, "the check itself: the broker of the version before is not there"
    host.updated()
    through(host, migrate(host), "MIG-13: with the broker alone")


# --- SEC-134: NAME's links ------------------------------------------------------------------------------------------------------------------------------------

def test_SEC_134_what_a_link_in_the_home_leads_to_is_not_removed_for_it(host):
    """SEC-134: NAME has put a link in the place of a directory that the script removes something from, one after the other: to a directory of root's, with files of those names; whatever else the script does then, and however it ends, root's files are as they were."""
    installed(host, None)
    host.sh(f"systemctl --user stop {' '.join(SERVICES)}; cp -a {UNITS} {HOME}/units.kept", user=NAME)
    traps = {f"{HOME}/.config/claude-sandbox": ["environment"], STATE: ["service.key", "driver.token", "executor.token", "sessions/runs/x/run.json"], UNITS: [*SERVICES, f"{SERVICES[1]}.d/x.conf"], f"{HOME}/.local/bin": ["claude-sandbox-web"]}
    for n, (folder, files) in enumerate(traps.items()):
        host.sh(f"cp -an {HOME}/units.kept/. {UNITS}/", user=NAME)  # what the run before removed: without it there is nothing to migrate
        host.docker("volume", "rm", "--force", VOLUME)  # and what it copied, which would have the next one stop at once (MIG-06)
        for name in files:
            host.sh(f"install -D -m 600 /dev/null /srv/trap{n}/{name} && echo of-roots >/srv/trap{n}/{name}")
        if folder.endswith("/bin"):
            host.sh(f"ln -sf /anywhere/drivers/web/serve.sh /srv/trap{n}/claude-sandbox-web")
        host.sh(f"mv {folder} {folder}.aside && ln -s /srv/trap{n} {folder}", user=NAME)
        was = listing(host, "/srv")
        done = migrate(host)
        assert listing(host, "/srv") == was, f"SEC-134: root's files, by the link {folder} of NAME's: {differ(was, listing(host, '/srv'))}\n{done.said[-1500:]}"
        host.sh(f"rm {folder} && mv {folder}.aside {folder}", user=NAME)
