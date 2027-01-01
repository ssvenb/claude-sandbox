"""ASM-81, a part of it on a host of its own: run.py PART (the functions below)."""
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
import tags
from lab import CHECKOUT, COMMAND, ROOT, Host, Session, enter, say, verdict
from tags import OF, TagHost, last_lines, move, move_all

PART = sys.argv[1]
OWNER = f"t075{PART}"
ok = {}


def held(part, good, text):
    ok[part] = verdict(good, text) and ok.get(part, True)


def begun(**more):
    h = TagHost(f"075-{PART}", OWNER, **more)
    t, status, said = h.command()
    done = h.healthy(60)
    say(f"=== a machine without an image, `{COMMAND} --pull always`: exit {status}, {t:.0f} s, all {len(h.ids())} healthy {done} s later")
    assert status == 0 and done is not None, said[-1500:]
    return h


def update():
    """(a), (b), and the runs' image of (e)"""
    move_all(OWNER)
    h = begun()
    say(h.sh("cat /etc/claude-sandbox/compose.yml; grep -n 'image: registry' /etc/claude-sandbox/stack.yml"))
    enter(h)
    r = Session(h, via="orchestrator").up()
    r.talk("first", until="answer 1")
    n = 1
    for image in (None, "services", "drivers", "runs", "web-server", None):
        if image:
            move(OWNER, image, f"new {image}")
        before, own = h.ids(), r.containers()
        t, status, said = h.command()
        done, after = h.healthy(), h.ids()
        n += 1
        talk = r.talk(f"prompt {n}", until=f"answer {n} ", within=30)
        anew = {k for k in after if after[k][0] != before[k][0]}
        touched = {k for k in after if after[k] != before[k]}
        first, last, whole = r.ticks()
        say(f"\n=== {'(a) `main` of ' + image + ' has moved' if image else '(b) nothing has moved'}: exit {status}, {t:.1f} s, all healthy {done} s later\n    made anew: {sorted(anew) or 'none'}; started again besides: {sorted(touched - anew) or 'none'}\n"
            f"    the run's containers: {'the same, never restarted' if own == r.containers() else 'OTHERS'}; its output: lines {first} to {last}, {'each once' if whole else 'NOT each once'}")
        held("a" if image else "b", status == 0 and done is not None and anew == touched == OF.get(image, set()) and own == r.containers() and whole and f"answer {n} to 'prompt {n}'" in talk and "'first'" in talk,
             "only what differs is made anew, and the session goes on" if image else "nothing is made anew or started again, and the session goes on")
    say("    the containers' images:", h.images())
    say("\n=== (e) the runs' image: a new run after the update, the registry having a newer one that was not fetched")
    move(OWNER, "runs", "newer runs")
    s = Session(h, via="orchestrator").up()
    its = {n: h.sh(f"docker inspect -f '{{{{.Image}}}}' {n}").strip() for n in ("claude-sandbox-jobs-1", s.own[0], s.own[1])}
    label = h.sh(f"docker exec {s.own[1]} cat /etc/lab-release").strip()
    held("e (runs)", len(set(its.values())) == 1 and label == "new runs", f"the new run's container and its executor are of the image that `jobs` runs ({label}): not an older one, nor one that nobody fetched")
    say("\n=== the images there are, those of before without a name:\n" + h.sh("docker images -a --format '{{.Repository}}:{{.Tag}} {{.ID}} {{.Size}}'"))
    return h


def boot():
    """(c)"""
    move_all(OWNER)
    h = begun()

    def asked():
        return int(subprocess.run(f"docker logs csl2-registry 2>&1 | grep -c '/v2/{OWNER}/'", shell=True, capture_output=True, text=True).stdout)
    move(OWNER, "drivers", "newer drivers")
    for what in ("a restart of Docker", "a boot"):
        before, was, requests = h.ids(), h.images(), asked()
        if what == "a boot":
            h.reboot()
            h.booted()
        else:
            h.sh("systemctl reset-failed docker; systemctl restart docker")
        done, after = h.healthy(), h.ids()
        held("c", done is not None and {k: v[0] for k, v in before.items()} == {k: v[0] for k, v in after.items()} and was == h.images() and requests == asked(),
             f"{what}, a newer image in the registry: all healthy after {done} s, the same 12 containers of the same images; requests to the registry for them: {requests} before, {asked()} after")
        held("c", h.units(what), "no unit of ours but the broker's two")
    before = h.ids()
    status = h.command()[1]
    say(f"    the next command then brings it: exit {status}, healthy {h.healthy()} s later, made anew {sorted(k for k, v in h.ids().items() if v[0] != before[k][0])}; requests now: {asked()}")
    return h


def away():
    """(d)"""
    move_all(OWNER)
    h = begun()
    enter(h)
    r = Session(h, via="orchestrator").up()
    at = h.sh("getent hosts registry.lab").split()[0]
    say(f"    on this machine alone, registry.lab ({at}) is cut off by the firewall; `main` of services has moved")
    move(OWNER, "services", "newer services")
    for how, rule, says in (("refuses the connection", "REJECT --reject-with tcp-reset", "refused"), ("answers nothing (packets dropped)", "DROP", "timeout|deadline|Timeout|canceled")):
        before, own = h.ids(), r.containers()
        h.sh(f"iptables -I OUTPUT -p tcp -d {at} -j {rule}")
        t0 = time.monotonic()
        status, said = h.run(f"timeout 150 {COMMAND} --pull always </dev/null")
        t = time.monotonic() - t0
        h.sh(f"iptables -D OUTPUT -p tcp -d {at} -j {rule}")
        say(f"\n=== (d) the registry {how}: exit {status} after {t:.0f} s\n{last_lines(said, 1)}")
        held("d", status not in (0, 124) and "registry.lab" in said and re.search(says, said.splitlines()[-1]) is not None and before == h.ids() and own == r.containers() and h.healthy() is not None, "the command fails and says why; every container of the stack and the run goes on untouched")
    tag = f"/var/lib/registry/docker/registry/v2/repositories/{OWNER}/claude-sandbox-web-server/_manifests/tags/main"
    subprocess.run(["docker", "exec", "csl2-push", "mv", tag, f"/var/lib/registry/{OWNER}"], check=True)
    before = h.ids()
    t, status, said = h.command()
    subprocess.run(["docker", "exec", "csl2-push", "mv", f"/var/lib/registry/{OWNER}", tag], check=True)
    local = h.sh(f"docker run --rm --network none --entrypoint cat registry.lab/{OWNER}/claude-sandbox-services:main /etc/lab-release").strip()
    say(f"\n=== (d) one image of the four is not to be had, another has moved: exit {status}, {t:.0f} s\n{last_lines(said, 1)}")
    held("d", status != 0 and "web-server" in said and re.search("not found|unknown", said) is not None and before == h.ids(), f"no container is touched; `main` of services leads on this machine to: {local}")
    before = h.ids()
    status, said = h.run(f"{COMMAND} </dev/null")
    say(f"    the same command without --pull then: exit {status}, made anew: {sorted(k for k, v in h.ids().items() if v[0] != before[k][0]) or 'none'}")
    return h


def install():
    """(e): the real install.sh, on today's installation from an archive"""
    move_all(OWNER, "new")
    h = Host(f"075-{PART}")
    lab.today(h)
    now = lambda: TagHost.images(h)  # noqa: E731
    names = " ".join(f"claude-sandbox-{i}" for i in tags.SHORT)

    def installed(*flags):
        t = time.monotonic()
        status, said = h.run(f"export HOME=/home/nina USER=nina; '{CHECKOUT}/install.sh' --yes --no-launchers {' '.join(flags)}", user="nina")
        its = now() if status == 0 else {}
        say(f"    install.sh {' '.join(flags)}: exit {status}, {time.monotonic() - t:.0f} s; {len(its)} containers, of the images: {sorted(set(its.values())) or '-'}" + (f"\n{last_lines(said, 2)}" if status else ""))
        return status, said, its
    say("=== (e) 1. today's installation, from an archive; its containers' images:", sorted(set(now().values())))
    h.sh(f"for i in {names}; do docker pull -q registry.lab/{OWNER}/$i:main >/dev/null && docker tag registry.lab/{OWNER}/$i:main $i; done; systemctl restart claude-sandbox-stack.service")
    say("    the newest images put under the names that today's file has:", sorted(set(now().values())))
    status, said, its = installed("--port", "8788")
    held("e (today)", status == 0 and set(its.values()) == {"real"}, "TODAY a changed option brings the archive's older images back: install.sh hands over images.json, and Stack.fetched puts each name on the archive's digest")

    say("\n=== (e) 2. the file names the images by the tag, install.sh as today")
    h.sh(f"sed -i -E '/^  pull_policy: never$/d; s#^( *image: \"?)(claude-sandbox-[a-z-]+)#\\1registry.lab/{OWNER}/\\2:main#' /etc/claude-sandbox/compose.yml; grep -n 'image:' /etc/claude-sandbox/compose.yml")
    installed("--port", "8789")

    say("\n=== (e) 3. three places of the product changed: no list of digests handed over, a clone known by another sign than the missing list, `--pull missing` in place of `never`")
    h.sh("python3 -I - '" + CHECKOUT + "'", input=r'''
import sys
from pathlib import Path
for file, old, new in (("src/orchestration/host/stack.py", '"images": listed(root)', '"images": {}'),
                       ("src/interfaces/driver/host/installer.py", 'if not options["images"]:', 'if (self.root / "src/orchestration/host/image-contents.json").exists():'),
                       ("src/broker/stack.py", '"--no-build", "--pull", "never"', '"--no-build", "--pull", "missing"')):
    p = Path(sys.argv[1], file)
    t = p.read_text()
    assert t.count(old) == 1, old
    p.write_text(t.replace(old, new))
''')
    h.sh(f"cp '{CHECKOUT}/src/broker/stack.py' /usr/local/lib/claude-sandbox/stack.py; systemctl restart claude-sandbox-broker.service")
    h.sh("systemctl disable --now claude-sandbox-stack.service; rm /etc/systemd/system/claude-sandbox-stack.service; systemctl daemon-reload; systemctl reset-failed")
    say("    claude-sandbox-stack.service is stopped, disabled and deleted from here on")
    status, said, its = installed("--port", "8789")
    held("e", status == 0 and set(its.values()) == {"new"}, "a changed option leaves the tag's images")
    move(OWNER, "runs", "newer")
    move(OWNER, "services", "newer")
    before = h.ids()
    status, said, its = installed("--port", "8790")
    held("e", status == 0 and set(its.values()) == {"new"}, f"with newer ones in the registry it neither fetches them nor brings older ones back; made anew: {sorted(k for k, v in h.ids().items() if v[0] != before[k][0])}")
    h.sh("docker compose -f /etc/claude-sandbox/compose.yml pull -q")  # the first half of the command, by which they are here
    status, said, its = installed("--port", "8791")
    held("e", status == 0 and its["jobs"] == its["sandbox"] == "newer" and its["web"] == "new", "after a fetch the next changed option takes what was fetched")
    h.units("(e), after three times install.sh without the stack's unit")
    there = set(re.findall(r"claude[^\s/]*sandbox[^\s/]*\.(?:service|socket|timer|path|target)", h.sh("systemctl list-units --all --plain --no-legend --full; systemctl list-unit-files --no-legend --full; ls /etc/systemd/system")))
    held("e", there == {"claude-sandbox-broker.socket", "claude-sandbox-broker.service"}, f"install.sh needed no other unit; services, sockets, timers, paths and targets of ours: {sorted(there)}")
    return h


# --- (f) new images against an older compose file ---

def code(path, *changes):
    """{path in the image: a file of the product with these changes}"""
    text = (ROOT / path).read_text()
    for old, new in changes:
        assert text.count(old) == 1, (old, text.count(old))
        text = text.replace(old, new)
    return {f"/opt/claude-sandbox/{path}": text}


KEY = ('KEY = "service.key"', 'KEY = "service-2.key"')
NEW_MOUNT = ('claude-sandbox/service.key", read_only', 'claude-sandbox/service-2.key", read_only')
# The least logic: the image says which version of the file it needs, the file says which it is.
CHECK = ("        os.umask(0o077)\n        try:\n            self.start()\n", '''        os.umask(0o077)
        if (has := int(os.environ.get("CLAUDE_SANDBOX_FILE") or 0)) < NEEDS:
            self.log.error(f"cannot start: this image needs /etc/claude-sandbox/compose.yml of version {NEEDS}, and this machine's is older ({has or 'none'}): run install-host.sh of the newest archive, then the update's command again")
            return 1
        try:
            self.start()
''')
NEEDS = ("class Service:\n", "NEEDS = 12\n\n\nclass Service:\n")
NEW_VERSION = ("environment: {HOME: /home/sandbox, CLAUDE_SANDBOX_LOG:", 'environment: {HOME: /home/sandbox, CLAUDE_SANDBOX_FILE: "12", CLAUDE_SANDBOX_LOG:')


def web(h):
    code, t = h.run("curl -s -m 20 -w ' [%{http_code} after %{time_total} s]' http://127.0.0.1:8787/api/projects")[1], h.run("curl -s -m 20 -o /dev/null -w %{http_code} http://127.0.0.1:8787/")[1]
    return f"GET /api/projects: {' '.join(code.split())[-330:]}; GET / : {t}"


def seen(h, who):
    """What somebody can see of it."""
    say("    $ sudo docker compose -f /etc/claude-sandbox/compose.yml ps -a\n" + "\n".join("      " + x[:150] for x in h.sh("docker compose -f /etc/claude-sandbox/compose.yml ps -a --format '{{.Service}}\t{{.Status}}'").splitlines()))
    for w in who:
        say(f"    $ sudo journalctl -t claude-sandbox-{w}   (last line of {h.sh(f'journalctl -t claude-sandbox-{w} -o cat --no-pager | wc -l').strip()})\n" + "\n".join("      " + x[:420] for x in h.sh(f"journalctl -t claude-sandbox-{w} -o cat --no-pager | tail -1").splitlines()))
    say("    the web UI:", web(h))


def older(what, new, file, who, first=None, edits=(), last="service_started, required: false", long=False, wait=False, later=False, repair=()):
    """`new`: {image: files} of the next release; `file`: the edits of the compose file that it needs; `first`, `edits`: of the release and the file before."""
    move_all(OWNER, "fits the file", first)
    h = begun(last=last, edits=edits)
    enter(h)
    r = Session(h, via="orchestrator").up()
    r.talk("first", until="answer 1")
    say("    before it, the web UI:", web(h))
    before, own = h.ids(), r.containers()
    for image, files in new.items():
        move(OWNER, image, "needs a newer file", files)
    t, status, said = h.command()
    say(f"\n=== (f) {what}. The command: exit {status} after {t:.0f} s; it ends with\n{last_lines(said, 2)}")
    time.sleep(20)
    states = h.states()
    down = sorted(k for k, v in states.items() if v != "running healthy")
    say(f"    20 s later: not well: {down or 'none'}; made anew: {sorted(k for k, v in h.ids().items() if k not in before or v[0] != before[k][0])}\n    the open run's containers: {'as before' if own == r.containers() else 'NOT as before'}")
    seen(h, who)
    if wait:
        t0 = time.monotonic()
        code_, said = h.run(f"timeout 200 {COMMAND} --pull always --wait </dev/null")
        say(f"    the same command with --wait: exit {code_} after {time.monotonic() - t0:.0f} s\n{last_lines(said, 1)}")
    if long:
        time.sleep(150)
        say(f"    3 minutes later: {h.states()}")
        h.reboot()
        h.booted()
        time.sleep(25)
        left = sorted(k for k, v in h.states().items() if v != "running healthy")
        say(f"    after a boot: not well: {left or 'none'}")
        held("f: the old state does not come back by itself", set(down) <= set(left), "neither with time nor by a boot")
    if later:  # as whoever repairs it some minutes after finds it
        t0 = time.monotonic()
        while time.monotonic() - t0 < 240 and h.states()["web"] != "running unhealthy":
            time.sleep(1)
        say(f"    {time.monotonic() - t0:.0f} s later the web driver, which was not made anew, is: {h.states()['web']}")
    h.file(last, file)
    t, status, said = h.command(*repair)
    done = h.healthy(60) if status == 0 else None
    if status:
        say(f"    the newer file on disk and the command: exit {status} after {t:.0f} s\n{last_lines(said, 3)}\n    {h.states()}")
        time.sleep(5)
        t, status, said = h.command(*repair)
        done = h.healthy(60)
        say(f"    the command a second time: exit {status}, healthy {done} s later")
    held("f: a newer file repairs it", status == 0 and done is not None, f"the newer file on disk (as install-host.sh would write it) and the command again: exit {status}, all {len(h.ids())} healthy {done} s later")
    if not long and done is not None:
        r.talk("later", until="answer 2 ", within=20)
        first_, last_, whole = r.ticks()
        say(f"    the run that was open all the while: {'its containers as before' if own == r.containers() else 'OTHER containers'}, output lines {first_} to {last_} {'each once' if whole else 'NOT each once'}")
    return h


WIRE, SERVER, EXECUTOR = "src/services/interface/wire.py", "src/services/interface/server/__init__.py", "src/interfaces/driver/host/executor.py"


def mount():
    return older("a MOUNT is missing: the services look for their key in another file", {"services": code(WIRE, KEY)}, [NEW_MOUNT], ["sandbox", "jobs"], long=True)


def env():
    return older("a VARIABLE is missing: the stack's executor takes the services' addresses from another one", {"runs": code(WIRE, ('ADDRESSES = "CLAUDE_SANDBOX_SERVICES"', 'ADDRESSES = "CLAUDE_SANDBOX_PLACES"'))},
                 [("CLAUDE_SANDBOX_SERVICES: \"sandbox=", "CLAUDE_SANDBOX_PLACES: \"sandbox=sandbox:17810,agent=agent:17811,credentials=credentials:17812,plugin-data=plugin-data:17813,credproxy=credproxy:17814,delegation=delegation:17815,poll=poll:17816\", CLAUDE_SANDBOX_SERVICES: \"sandbox=")], ["jobs"])


def service():
    text = tags.file_of(OWNER)
    block = re.search(r"^  poll:\n(?:    .*\n|\n)+", text, re.M)[0]
    return older("a SERVICE is missing: the file has no `poll`, which the executor and the drivers of the real images want", {"runs": {}, "drivers": {}}, [], ["jobs", "web"],
                 first={"runs": code(EXECUTOR, ('STACKS = ("poll", ', "STACKS = (")),
                        "drivers": {k: v for d in ("web", "orchestrator") for k, v in code(f"drivers/{d}/main.py", ('SERVICES = ("sandbox", "poll")', 'SERVICES = ("sandbox",)')).items()}}, edits=[("poll: {condition: service_started, required: false}, ", ""), (block, ""), (",poll=poll:17816", "")])


def guard():
    return older("the same missing mount, and THE LEAST LOGIC in the services' image", {"services": {**code(WIRE, KEY), **code(SERVER, CHECK, NEEDS)}}, [NEW_MOUNT, NEW_VERSION], ["sandbox", "agent"], wait=True, later=True)


def guard_wait():
    return older("the check in the image, and `--wait` at the end of the command, for the repair too", {"services": {**code(WIRE, KEY), **code(SERVER, CHECK, NEEDS)}}, [NEW_MOUNT, NEW_VERSION], ["sandbox"], wait=True, later=True, repair=("--wait",))


def waits():
    return older("the same with that logic, and the web server's container waits until the others are HEALTHY", {"services": {**code(WIRE, KEY), **code(SERVER, CHECK, NEEDS)}}, [NEW_MOUNT, NEW_VERSION], ["sandbox"], last="service_healthy", later=True)


def waits_optional():
    return older("the same, each of the others marked `required: false`, as --skip needs it", {"services": {**code(WIRE, KEY), **code(SERVER, CHECK, NEEDS)}}, [NEW_MOUNT, NEW_VERSION], ["sandbox"], last="service_healthy, required: false", later=True)


def swapped(h, files, times, rest):
    """Is the exchange of the containers reliable? The two files in turn; of each command that fails: why, whether a second one helps, and what does"""
    failed = 0
    for n in range(1, times + 1):
        for which, (edits, good) in files.items():
            h.file(edits=edits)
            t, status, said = h.command()
            if status:
                failed += 1
                say(f"    {n}. {which} file: exit {status} after {t:.0f} s\n{last_lines(said, 1)}")
                left = [k for k, v in h.states().items() if v.startswith("created")]
                status2 = h.command()[1]
                still = [k for k, v in h.states().items() if v.startswith("created")]
                say(f"    not started: {left}; the command a second time: exit {status2}, not started: {still or 'none'}")
                if still:
                    h.sh("docker rm -f " + " ".join(f"claude-sandbox-{k}-1" for k in still))
                    say(f"    `docker rm -f` of those and the command: exit {h.command()[1]}, healthy {h.healthy(60)} s later")
            if good and h.healthy(60) is None:
                say(f"    {n}. {which} file: NOT healthy")
            if not good:
                time.sleep(rest * n)
    say(f"    {failed} of {2 * times} commands failed, each of which made the seven services' containers anew")


def repeated():
    """The older file and the newer one in turn: the services restart in a loop as they are replaced"""
    move_all(OWNER, "needs a newer file", {"services": {**code(WIRE, KEY), **code(SERVER, CHECK, NEEDS)}})
    new = [NEW_MOUNT, NEW_VERSION]
    h = begun(edits=new)
    swapped(h, {"the older": ([], False), "the newer": (new, True)}, 8, 4)
    return h


def control():
    """Two files that both fit: healthy containers are replaced"""
    move_all(OWNER)
    h = begun()
    swapped(h, {"a": ([(NEW_VERSION[0], NEW_VERSION[1])], True), "b": ([], True)}, 14, 0)
    return h


def ghcr():
    """The real registry, its real tag `main`, no login"""
    h = TagHost(f"075-{PART}", "ssvenb", registry="ghcr.io")
    t, status, said = h.command()
    done = h.healthy(60)
    say(f"=== ghcr.io/ssvenb/…:main, no login on the machine: exit {status} after {t:.0f} s, all {len(h.ids())} healthy {done} s later\n" + h.sh("docker images --digests --format '{{.Repository}}:{{.Tag}} {{.Digest}}'"))
    held("ghcr.io", status == 0 and done is not None, "the command brings up the stack from the tags that CI has moved")
    before = h.ids()
    t, status, _ = h.command()
    held("ghcr.io", status == 0 and before == h.ids(), f"again, nothing new: exit {status}, {t:.1f} s, no container touched")
    return h


lab.log_to(Path(__file__).with_name("results") / f"{PART}.log")
host = {f.__name__: f for f in (update, boot, away, install, mount, env, service, guard, guard_wait, waits, waits_optional, repeated, control, ghcr)}[PART]()
say("\nVERDICTS " + "; ".join(f"({k}) {'confirmed' if v else 'NOT confirmed'}" for k, v in ok.items()))
host.close()
