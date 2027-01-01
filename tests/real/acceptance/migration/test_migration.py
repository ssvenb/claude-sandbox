"""The migration of a machine that has the version before out of its archive, with a run open (REQUIREMENTS.md › The migration script: MIG-22 to MIG-26; INST-158; SVC-38), on a real Docker under a real systemd (before.py: the real version before, from its release and its images). One machine for the file, and its tests go in the file's order: what stops the script before
it changes anything; the script cut short, killed, after each of its steps in turn and begun again from the start each time; a whole run; one more; and what is said where something is left."""
import json
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.stack_host import COMPOSE, HOME, NAME, UID, all_run, answering, only_the_brokers, units
from acceptance.stack_stub import BUILT, image_of
from real.acceptance.migration.before import HOMES_BEFORE, HOMES_NOW, OPTIONS, SCRIPT, STAGED, STAMP, UNIT, UNITS_FILE, Before, has_copies, snapshot
from real.acceptance.stack.released import images_run, since
from real.acceptance.stack.stack_runs import Runs, container, ended
from real.acceptance.stack.web_stack import asked

WRITES = "echo {word} >>/home/node/.claude/of-the-agent.md"


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = Before()
    try:
        h.archived()
        h.stamped()
        h.lingers = h.sh("ls /var/lib/systemd/linger").split()
        h.had = h.ask("stack.status")["result"]["options"]
        h.runs = Runs(h)
        h.one = h.runs.start().up()
        h.its = its(h)
        agent(h, WRITES.format(word="before"))
        h.release("0.1.0")
        yield h
    finally:
        h.close()


def its(host) -> dict:
    return {name: (c["Id"], c["State"]["StartedAt"], c["State"]["Running"]) for name in (host.one.own, host.one.executor, host.one.agent) if (c := container(host, name))}


def agent(host, command: str) -> str:
    """In the open run's agent's container, as the user."""
    return host.docker("exec", "-u", str(UID), host.one.agent, "sh", "-c", command)


def test_the_version_before_is_there(host):
    """The check itself: its unit, enabled and active, what it staged under /run, the home copy of the open run where it was."""
    said = units(host)
    assert any(UNIT in line for line in said["left"]) and any(".mount" in line for line in said["left"]), said
    assert host.sh(f"find {HOMES_BEFORE} -name of-the-agent.md").strip() and host.run(f"test -e {HOMES_NOW}").status != 0
    assert "images" in host.had and set(host.ids()) == set(host.services), sorted(host.ids())


def test_MIG_22_install_host_of_the_new_version_refuses_and_names_the_script(host):
    """MIG-22, on the machine itself: exit status 1, `sudo DIR/migrate-to-0.1.py --user NAME`, and nothing is another."""
    before = snapshot(host)
    done = host.install_host()
    assert done.status == 1 and f"sudo {host.checkout}/{SCRIPT} --user {NAME}" in done.said, f"MIG-22: exit status {done.status}: {done.said[-1500:]}"
    assert snapshot(host) == before, "MIG-22: it changed something"


ASIDE = f"mv {HOMES_BEFORE} {HOMES_BEFORE}.aside"
AGAIN = f"rm -rf {HOMES_BEFORE}; mv {HOMES_BEFORE}.aside {HOMES_BEFORE}"
# {what is wrong: (what brings it about, what undoes it, the script's arguments, what the message names)}
WRONG = {"no such user": (None, None, ("--user", "nobody-of-that-name"), "nobody-of-that-name"), "root": (None, None, ("--user", "root"), "root"), "another user than the stack is of": (None, None, ("--user", "otto"), "otto"), 
         "the images cannot be fetched": ("docker stop cs-test-registry", "docker start cs-test-registry", ("--user", NAME), "ghcr.io"),
         "a link in the home copies' place": (f"{ASIDE} && ln -s /root {HOMES_BEFORE}", AGAIN, ("--user", NAME), "homes"),
         "a link on the way to them": (f"mv {HOMES_BEFORE.rpartition('/')[0]} {HOMES_BEFORE.rpartition("/state/")[0]}/of-the-agent-service && ln -s {HOMES_BEFORE.rpartition("/state/")[0]}/of-the-agent-service {HOMES_BEFORE.rpartition('/')[0]}", f"rm {HOMES_BEFORE.rpartition('/')[0]}; mv {HOMES_BEFORE.rpartition("/state/")[0]}/of-the-agent-service {HOMES_BEFORE.rpartition('/')[0]}", ("--user", NAME), "agent"),
         "home copies at both places": (f"mkdir -p {HOMES_NOW}/claude/0a1b2c", f"rm -r {HOMES_NOW}", ("--user", NAME), HOMES_NOW.rpartition("/_data/")[2])}


@pytest.mark.parametrize("what", WRONG)
def test_MIG_25_what_is_wrong_stops_it_before_it_changes_anything(host, what):
    """MIG-25: exit status 1 and a message that names what is wrong; the unit, its mounts, every container and the home copies are as they were."""
    does, undoes, args, named = WRONG[what]
    if does:
        host.sh(does)
    try:
        before = snapshot(host)
        done = host.migrate(*args)
        assert done.status == 1 and named in done.said and "Traceback" not in done.said, f"MIG-25: exit status {done.status}: {done.said[-1500:]}"
        after = snapshot(host)
        assert after == before, f"MIG-25: it changed {[k for k in before if before[k] != after[k]]}"
    finally:
        if undoes:
            host.sh(undoes)


RUNS = "[ -n \"$(docker ps --quiet --filter name=^claude-sandbox-{}-1$)\" ]"
# Between two of the script's steps (MIG-23, whose numbers these are): after which it is killed, by what that step has done.
CUTS = {"(1) the images are fetched": " && ".join(f"docker image inspect ghcr.io/ssvenb/{image}:0.1" for image in BUILT), "(2) the unit is stopped and disabled": f"! systemctl is-active --quiet {UNIT} && ! systemctl is-enabled --quiet {UNIT}",
        "(3) the two containers are stopped": f"! {RUNS.format('agent')} && ! {RUNS.format('sandbox')}", "(4) the home copies have moved": f"[ -n \"$(ls -A {HOMES_NOW})\" ]", "(5) the unit is deleted": f"[ ! -e {UNITS_FILE} ] && [ -z \"$(systemctl list-units --all --plain --no-legend {UNIT})\" ]",
        "(6) install-host.sh is through": f"[ \"$(stat -c %a {COMPOSE})\" = 600 ] && ! pgrep -f '[i]nstall-host.sh --user'", "(7) what was staged is gone": f"[ ! -e {STAGED} ]"}
MAY_BE_MISSED = ("(7)",)  # after which there is a moment's work left


@pytest.mark.parametrize("when", CUTS)
def test_MIG_24_SVC_38_cut_short_between_two_steps_nothing_is_lost_and_the_open_run_goes_on(host, when):
    """MIG-24, MIG-23, SVC-38: the script, begun from its start each time, is killed with all it started once it has come so far; then the open run's three containers are those of before, and run; its agent's home copy, wherever it is by now, has what the agent wrote, and what it writes now; there are home copies at one place and not at two. The tests after this one begin where it left the machine, so that each shows
    that the script finishes what the cut before left. (Killed within step 6: a test of its own, below.)"""
    caught = host.cut(CUTS[when])
    said = host.sh("cat /root/cut.said")
    assert caught or when.startswith(MAY_BE_MISSED), f"MIG-24: the script did not come to {when}, or was through before it was seen: {said[-2500:]}"
    assert its(host) == host.its, f"SVC-38: {when}: {its(host)}, before: {host.its}"
    agent(host, WRITES.format(word="after-a-cut"))
    [file] = host.sh(f"find {HOMES_BEFORE} {HOMES_NOW} -name of-the-agent.md 2>/dev/null; true").split()
    text = host.sh(f"cat {file}")
    assert text.startswith("before\n") and text.endswith("after-a-cut\n"), f"MIG-23: {file}: {text}"
    assert has_copies(host, HOMES_BEFORE) != has_copies(host, HOMES_NOW), "MIG-23: home copies at both places, or at none"
    if host.run(f"test -e {UNITS_FILE}").status == 0:
        assert host.install_host().status == 1, "MIG-22: install-host.sh goes on over a migration that is not done"


def sound(host, when: str) -> None:
    """All that a whole run leaves (MIG-23, MIG-26)."""
    only_the_brokers(host, when)
    assert host.run(f"test -e {STAGED}").status != 0 and host.run(f"test -e {STAMP}").status != 0 and "claude-sandbox-stack" not in host.sh("cat /proc/self/mounts"), f"MIG-23: {when}: {STAGED} or the stamp is there still"
    assert not has_copies(host, HOMES_BEFORE) and host.sh(f"stat -c '%u %a' {HOMES_NOW}").split() == [str(UID), "700"], f"MIG-23: {when}: the home copies"
    all_run(host)
    answering(host)
    assert images_run(host) == {name: host.id_of(image_of(name), "0.1") for name in host.services}, f"STK-05: {when}"
    assert host.sh("ls /var/lib/systemd/linger").split() == host.lingers, f"INST-158: {when}: lingering is another"


def test_MIG_23_MIG_26_INST_158_a_whole_run_moves_the_machine_over_with_the_run_open(host):
    """MIG-23, MIG-24, MIG-26, INST-158, INST-165, SVC-38: begun again after all these cuts it goes through, status 0: no unit, timer, mount or drop-in is left but the Docker broker's two, nothing under /run/claude-sandbox-stack and no stamp; every container of the new file runs, of the images of 0.1, by the options of before; the open run goes on; lingering is as it was."""
    done = host.migrate()
    assert done.status == 0, f"MIG-26: exit status {done.status}: {done.said[-3000:]}"
    sound(host, "after the migration")
    options = lambda its: {k: v for k, v in its.items() if k != "images"}  # which no option is any more; what the version before kept of it goes with the next ./install.sh (the next test but one)  # noqa: E731
    assert options(now := host.ask("stack.status")["result"]["options"]) == options(host.had), f"STK-28: {sorted(now)}"
    assert asked(host, "/", port=9443).status == 200, "STK-28: the web UI is not at the port of before"
    assert its(host) == host.its and host.one.get()["exit"] is None and "the agent runs" in host.one.said(), f"SVC-38: {its(host)}"


def test_MIG_24_run_once_more_it_changes_nothing(host):
    """MIG-24, INST-18: status 0, and every file, container and home copy is as it was, started when it was."""
    before, ran = snapshot(host), since(host)
    done = host.migrate()
    after = snapshot(host)
    assert done.status == 0 and since(host) == ran and after == before, f"MIG-24: exit status {done.status}, changed: {[k for k in before if before[k] != after[k]]}: {done.said[-1500:]}"


LEFT_SO = "docker ps --all --format '{{.Names}}' | grep -E '^[0-9a-f]+_claude-sandbox-'"


def test_MIG_24_MIG_26_STK_47_killed_while_compose_made_containers_anew_it_names_them_and_leaves_them_to_the_user(host):
    """MIG-24, MIG-26, STK-47, INST-166, SVC-38: every image has a bugfix, so that step 6 makes every container anew, and the script is killed in the middle of that: some are left as `<id>_claude-sandbox-<name>-<n>`. Run again it removes none of them and ends with status 1, naming each container of the stack that they stand for, with INST-166's commands and the README. Once the user has removed them as the README says
    (`sudo docker rm -f`), one more run makes the machine whole, status 0; the open run goes on through all of it."""
    host.bugfix("0.1.1", *BUILT)
    assert host.cut(LEFT_SO), f"the check itself: it was never caught there: {host.sh('cat /root/cut.said')[-2000:]}"
    done = host.migrate()
    left = host.run(LEFT_SO).said.split()
    assert left, f"MIG-24: the script, or its Docker Compose, has made it good itself, and the case is another than STK-47's: exit status {done.status}: {done.said[-2000:]}"
    said = done.said[done.said.rindex("❌"):] if "❌" in done.said else ""
    unnamed = [n for n in left if not re.search(rf"(?<![\w-]){re.escape(n.partition('_claude-sandbox-')[2].rpartition('-')[0])}(?![\w-])", said)]
    assert done.status == 1 and not unnamed, f"MIG-26: exit status {done.status}, not named: {unnamed}: {done.said[-2500:]}"
    assert "README" in said and f"sudo {stack_host.STACKS_COMMAND}" in said and "sudo docker rm -f" in said, f"MIG-26: {said}"
    assert its(host) == host.its, f"SVC-38: {its(host)}"
    host.docker("rm", "--force", *left)
    assert (done := host.migrate()).status == 0, f"MIG-24: once they are removed: exit status {done.status}: {done.said[-2500:]}"
    sound(host, "after a killed `up` that the user has made good")
    assert its(host) == host.its and host.one.get()["exit"] is None, f"SVC-38: {its(host)}"


def test_MIG_23_the_moved_machine_is_as_any_other(host):
    """MIG-23, STK-47, AGS-06: the open run stopped and resumed has its home copy, from its new place; `./install.sh` of the new folder, the stack's command, a restart of Docker and a boot work as on a machine that was set up anew, without a unit."""
    s = host.one
    s.stop(), s.over()
    assert host.until(lambda: not ended(host, s), 90), f"SBX-33: {ended(host, s)}"
    host.one = host.runs.start(s.run, resume=True).up()
    assert "before\n" in agent(host, "cat /home/node/.claude/of-the-agent.md"), "AGS-06: the run resumed has not its home copy"
    host.one.stop(), host.one.over()
    done = host.install_web(*OPTIONS[0], env=OPTIONS[1])
    assert done.status == 0 and host.stack_up().status == 0, done.said[-2000:]
    assert "images" not in host.ask("stack.status")["result"]["options"], "STK-28"
    host.restart_docker()
    all_run(host)
    host.back()
    sound(host, "after a restart of Docker")
    host.reboot()
    all_run(host)
    only_the_brokers(host, "after a boot")


def test_MIG_26_a_container_that_does_not_run_is_named_with_what_to_do(host):
    """MIG-26, INST-166: the web UI's port is another program's: exit status 1, naming the web server and the commands of INST-166; every other container runs. The port free again: status 0."""
    host.ghcr(real=False)
    host.back()
    host.docker("rm", "--force", "claude-sandbox-web-server-1")
    host.sh("systemd-run --quiet --unit cs-taker python3 -I -m http.server --bind 127.0.0.1 -d /srv 9443")
    try:
        assert host.until(lambda: host.run("timeout 2 bash -c '</dev/tcp/127.0.0.1/9443'").status == 0, 30), "the check itself: the port is not taken"
        done = host.migrate()
        assert done.status == 1 and "web-server" in done.said and f"sudo {stack_host.STACKS_COMMAND}" in done.said and "sudo docker rm -f" in done.said, f"MIG-26: exit status {done.status}: {done.said[-2000:]}"
        assert set(host.ids()) == set(host.services) - {"web-server"}, f"MIG-26: {sorted(host.ids())}"
    finally:
        host.sh("systemctl stop cs-taker")
    assert (done := host.migrate()).status == 0, f"MIG-26: {done.said[-2000:]}"


# Units of the sandbox's that a version before may have left: whose, the file, what is in it.
LEFT = {"a timer of the system's": ("/etc/systemd/system/claude-sandbox-x.timer", "[Timer]\nOnCalendar=daily\n"), "a service of NAME's": (f"{HOME}/.config/systemd/user/claude-sandbox-x.service", "[Service]\nExecStart=/usr/bin/true\n"),
        "a drop-in of the broker's": ("/etc/systemd/system/claude-sandbox-broker.service.d/x.conf", "[Service]\nEnvironment=X=1\n")}


@pytest.mark.parametrize("what", LEFT)
def test_MIG_26_INST_158_a_unit_that_is_left_is_named_and_the_status_is_1(host, what):
    """MIG-26, INST-158: a unit, a timer or a drop-in of the sandbox's is there besides the Docker broker's two: the script, all its steps done, names it and ends with status 1, and does not pass over it in silence; it gone, status 0."""
    file, text = LEFT[what]
    who = NAME if file.startswith(HOME) else "root"
    host.sh(f"mkdir -p {shlex.quote(file.rpartition('/')[0])} && cat >{file}", user=who, input=text)
    try:
        done = host.migrate()
        named = "/".join(file.split("/")[-2:]) if ".d/" in file else file.rpartition("/")[2]
        assert done.status == 1 and re.search(re.escape(named), done.said), f"MIG-26: exit status {done.status}: {done.said[-2000:]}"
    finally:
        host.sh(f"rm {file}; rmdir --ignore-fail-on-non-empty {file.rpartition('/')[0]}; systemctl daemon-reload")
    assert (done := host.migrate()).status == 0, f"MIG-26: {done.said[-2000:]}"


def test_MIG_24_the_options_are_those_of_before(host):
    """STK-28, MIG-23: after all of it: the environment file's variable that `--env` named, and the port."""
    assert OPTIONS[1]["MY_SECRET"] in host.sh(f"cat {stack_host.ROOTS}/environment") and json.loads(host.sh("docker inspect claude-sandbox-web-server-1"))[0]["HostConfig"]["PortBindings"], "STK-28"
