"""What 065 to 070 share besides lab.py: releases X.Y.Z of the product in the form that is decided (decided.py), as CI would make them, and a host that installs them by their own installers.

    tree(owner, commit, edits)      a repository of the lab's own with that commit's files in the decided form: its path. edits {file: [(old, new)]}
    archive(tree, version)          the release's archive, by .github/archive.py of that tree: its path
    release(owner, version, changed, files, base, after)
                                    CI's part at the registry: each image as X.Y.Z, then X.Y moved to it. `changed` {image: label}: these are another image than before, the others the same one
    VHost(name, owner)              a stand-in host (lab.py's)
      .unpack(archive)              in nina's home: the folder claude-sandbox-X.Y.Z
      .root(version, *flags)        sudo ./install-host.sh --user nina of that folder: (seconds, status, what it said)
      .user(version, *flags)        ./install.sh of that folder, as nina: the same
      .command(*more)               THE command, no terminal: the same
      .images()                     {service: the label of its container's image}
      .watch() .watched()           from now on each 0.1 s whether the web UI's pages and its API answer, and Docker's events; a report of what was down, for how long
    begun(name, owner)              a host with 0.1.0 as a first installation; step(…) one update looked at, a run open; runs(h), asked(owner), Held()
    Terminal(h, version)            run.sh on a terminal
    changed(before, after)          the services with a new container"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from lab import HERE, ROOT, Host, enter, say, verdict
from release import AGENT, IMAGES, W, run

SHORT = ("services", "drivers", "runs", "web-server")
OF = {"services": {"sandbox", "agent", "credentials", "plugin-data", "credproxy", "delegation", "poll"}, "drivers": {"sweep", "orchestrator", "web"}, "runs": {"jobs"}, "web-server": {"web-server"}}
ALL = set().union(*OF.values())
HOME = "export HOME=/home/nina USER=nina; "


def tree(owner, commit="3fe72bbc", edits=None, decided=True, name="tree"):
    at = W / "trees" / f"{owner}-{name}"
    shutil.rmtree(at, ignore_errors=True)
    at.parent.mkdir(exist_ok=True)
    run("git", "clone", "-q", "--no-checkout", ROOT, at)
    run("git", "-C", at, "checkout", "-q", "-B", "main", run("git", "-C", ROOT, "rev-parse", commit).strip())
    if decided:
        run(sys.executable, "-I", HERE / "decided.py", at, f"registry.lab/{owner}")
    edit(at, edits or {})
    return at


def edit(at, edits, message="the lab's"):
    for file, pairs in edits.items():
        text = (at / file).read_text()
        for old, new in pairs:
            assert text.count(old) == 1, (file, text.count(old), old)
            text = text.replace(old, new)
        (at / file).write_text(text)
    run("git", "-C", at, "add", "-A")
    run("git", "-C", at, "-c", "user.name=lab", "-c", "user.email=lab@example.com", "commit", "-q", "--allow-empty", "-m", message)


def archive(at, version):
    file = at.parent / f"{at.name}-{version}.tar.gz"
    run(sys.executable, "-I", at / ".github/archive.py", "make", file, json.dumps({"version": version}))
    return file


def push(ref):
    config = W / "docker-ci-versions"
    config.mkdir(exist_ok=True)
    if not (config / "config.json").exists():
        run("docker", "--config", config, "login", "localhost:5443", "-u", "ci", "--password-stdin", input=(W / "password").read_text())
    return re.search(r"digest: (sha256:[0-9a-f]{64})", run("docker", "--config", config, "push", ref))[1]


def release(owner, version, changed, files=None, base=None, after=None):
    """{image: digest}. An image that is not in `changed` is the one that the last release of the minor `after` had, of the same minor without it."""
    minor, at = version.rpartition(".")[0], lambda i, tag: f"localhost:5443/{owner}/claude-sandbox-{i}:{tag}"

    last = f"last-{minor}"

    def one(i):
        if i not in changed and after:
            run("docker", "tag", at(i, f"last-{after}"), at(i, last))
        if i in changed:
            with tempfile.TemporaryDirectory() as d:
                put = {"/etc/lab-release": f"{changed[i]}\n", **({"/opt/claude-sandbox/Dockerfile": AGENT} if i == "services" else {}), **((files or {}).get(i) or {})}
                recipe = [f"FROM ghcr.io/ssvenb/claude-sandbox-{i}@{(base or {}).get(i) or IMAGES[f'claude-sandbox-{i}']}"]
                for n, (path, text) in enumerate(put.items()):
                    Path(d, str(n)).write_text(text)
                    os.chmod(Path(d, str(n)), 0o644)
                    recipe.append(f"COPY {n} {path}")
                Path(d, "Dockerfile").write_text("\n".join(recipe) + "\n")
                run("docker", "build", "-q", "-t", at(i, last), d, env={**os.environ, "DOCKER_BUILDKIT": "0"})
        run("docker", "tag", at(i, last), at(i, version))
        return push(at(i, version))
    with ThreadPoolExecutor(4) as pool:
        digests = dict(zip(SHORT, pool.map(one, SHORT)))
        for i in SHORT:
            run("docker", "tag", at(i, last), at(i, minor))
        list(pool.map(lambda i: push(at(i, minor)), SHORT))
    return digests


WATCH = r'''
import json, time, urllib.request
def ok(url):
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            return r.status == 200
    except Exception:
        return False
with open("/root/watch.log", "w", buffering=1) as f:
    while True:
        t = time.time(); f.write(json.dumps([t, ok("http://127.0.0.1:8787/"), ok("http://127.0.0.1:8787/api/projects")]) + "\n")
        time.sleep(0.1)
'''


class VHost(Host):
    def __init__(self, name, owner):
        super().__init__(name)
        self.owner = owner

    def containers(self):
        for _ in range(20):  # one may be replaced between the list and the look at it
            try:
                return super().containers()
            except RuntimeError as e:
                if "o such" not in str(e):
                    raise
                time.sleep(0.3)
        return super().containers()

    def unpack(self, file, folder=None):
        into = f"/home/nina/{folder}" if folder else "/home/nina"
        with open(file, "rb") as f:
            subprocess.run(["docker", "exec", "-i", "-u", "nina", self.name, "bash", "-c", f"mkdir -p {into} && tar xzf - -C {into}" + (" --strip-components=1" if folder else "")], stdin=f, check=True)

    def timed(self, command, **more):
        t = time.monotonic()
        status, said = self.run(command, **more)
        return time.monotonic() - t, status, said

    def root(self, version, *flags):
        return self.timed(f"cd / && /home/nina/claude-sandbox-{version}/install-host.sh --user nina {' '.join(flags)} </dev/null")

    def user(self, version, *flags):
        return self.timed(f"{HOME}cd && claude-sandbox-{version}/install.sh --yes --no-launchers {' '.join(flags)} </dev/null", user="nina", timeout=1200)

    def command(self, *more):
        return self.update(*more)

    def images(self):
        by = {s: c["Image"] for s, c in self.containers().items()}
        labels = {i: self.sh(f"docker run --rm --pull never --network none --entrypoint cat {i} /etc/lab-release 2>/dev/null || echo real").strip() for i in set(by.values())}
        return {s: labels[i] for s, i in sorted(by.items())}

    def label(self, container):
        return self.sh(f"docker exec {container} cat /etc/lab-release").strip()

    def watch(self):
        self.sh("cat >/root/watch.py; nohup python3 -I /root/watch.py >/dev/null 2>&1 & echo $! >/root/watch.pid; sleep 0.5", input=WATCH)
        self.since = float(self.sh("date +%s.%N"))

    def watched(self):
        self.sh("kill $(cat /root/watch.pid)")
        rows = [json.loads(x) for x in self.sh("cat /root/watch.log").splitlines() if x.endswith("]")]
        out = []
        for n, what in ((1, "the web UI's pages"), (2, "the web UI's API")):
            gaps, since = [], None
            for r in rows:  # from the first look without an answer until the next with one; a look takes 2 s at most
                if not r[n]:
                    since = since or r[0]
                elif since:
                    gaps, since = [*gaps, (since, r[0])], None
            gaps += [(since, rows[-1][0])] if since else []
            out.append(f"    {what}: " + ("answered throughout" if not gaps else "no answer for " + ", ".join(f"{b - a:.1f} s (from {a - self.since:.1f} s on)" for a, b in gaps)))
        said = self.sh(f"docker events --since {self.since} --until $(date +%s.%N) --filter type=container --filter label=com.docker.compose.project=claude-sandbox --format '{{{{json .}}}}'")
        its = {}
        for e in map(json.loads, said.splitlines()):
            s, t = e["Actor"]["Attributes"]["com.docker.compose.service"], e["timeNano"] / 1e9 - self.since
            row = its.setdefault(s, {})
            if e["Action"] == "die":
                row.setdefault("die", t)
            elif e["Action"] == "start":
                row["start"] = t
            elif e["Action"] == "health_status: healthy" and "start" in row:
                row.setdefault("healthy", t)
        for s, r in sorted(its.items(), key=lambda x: x[1].get("die", 0)):
            if "die" in r and "start" in r:
                out.append(f"    {s}: ended at {r['die']:.1f} s, its next started at {r['start']:.1f} s ({r['start'] - r['die']:.1f} s down), healthy at {r.get('healthy', float('nan')):.1f} s")
        return "\n".join(out)


def begun(name, owner, files=None, base=None, **of_the_tree):
    """(a host on which 0.1.0 is installed by its two installers, as a first installation; the tree)"""
    with ThreadPoolExecutor(3) as pool:
        made, _, h = pool.submit(lambda: (at := tree(owner, **of_the_tree), archive(at, "0.1.0"))), pool.submit(release, owner, "0.1.0", {i: "0.1.0" for i in SHORT}, files, base), pool.submit(VHost, name, owner)
        (at, file), _, h = made.result(), _.result(), h.result()
    h.unpack(file)
    t, status, said = h.root("0.1.0")
    say(f"=== a first installation of 0.1.0. sudo ./install-host.sh --user nina: exit {status}, {t:.0f} s; containers of the stack: {len(h.ids())}; it says: {next((x.strip() for x in said.splitlines() if 'not brought up' in x), last_lines(said))}")
    assert status == 0 and not h.ids(), said
    h.units("after the first install-host.sh")
    t, status, said = h.user("0.1.0")
    say(f"    ./install.sh: exit {status}, {t:.0f} s; all {len(h.ids())} healthy {h.healthy()} s later; images: {sorted(set(h.images().values()))}")
    assert status == 0, said[-3000:]
    say(h.sh("ls -l /etc/claude-sandbox; cat /etc/claude-sandbox/compose.yml; grep -n 'image: \\|pull_policy' /etc/claude-sandbox/stack.yml"))
    enter(h)
    return h, at


def runs(h):
    """{container that is no part of the stack: (id, start, whether it runs)}: an open run's"""
    ids = [x.split()[0] for x in h.sh("docker ps -a --no-trunc --format '{{.ID}} {{.Label \"com.docker.compose.project\"}}'").splitlines() if not x.endswith(" claude-sandbox")]
    return {c["Name"].lstrip("/"): (c["Id"][:12], c["State"]["StartedAt"], c["State"]["Running"]) for c in (json.loads(h.sh("docker inspect " + " ".join(ids))) if ids else [])}


def asked(owner):
    """How many requests the registry has had for this owner's images"""
    return int(subprocess.run(f"docker logs csl2-registry 2>&1 | grep -c '/v2/{owner}/'", shell=True, capture_output=True, text=True).stdout)


class Held:
    """The verdicts by part; .end(h) says them and gives the exit status"""

    def __init__(self):
        self.ok = {}

    def __call__(self, part, good, text):
        self.ok[part] = verdict(good, text) and self.ok.get(part, True)

    def end(self, h=None):
        say("\nVERDICTS " + "; ".join(f"({k}) {'confirmed' if v else 'NOT confirmed'}" for k, v in self.ok.items()))
        if h:
            h.close()
        sys.exit(not all(self.ok.values()))


def step(h, held, part, what, do, wanted, terminal=None, n=0):
    """One update with the run open: `do()` gives (seconds, status, said); `wanted`: the services that are to be made anew. True text of what happened is said."""
    before, own = h.ids(), runs(h)
    h.watch()
    t, status, said = do()
    done = h.healthy()
    answer = True
    if terminal:
        terminal.type(f"prompt {n}")
        answer = terminal.until(f"answer {n} to 'prompt {n}'", 30)
    report, after = h.watched(), h.ids()
    anew, touched = changed(before, after), {k for k in after if after[k] != before.get(k)}
    say(f"\n=== {what}: exit {status}, {t:.1f} s, all {len(after)} healthy {done} s later\n    made anew: {sorted(anew) or 'none'}; started again besides: {sorted(touched - anew) or 'none'}; images: {h.images() if len(set(h.images().values())) > 1 else set(h.images().values())}\n{report}")
    good = status == 0 and done is not None and anew == touched == set(wanted)
    if terminal:
        first, last, whole = terminal.ticks()
        same = own == runs(h) and all(x[2] for x in own.values()) and len(own) == 3
        say(f"    the open run: its {len(own)} containers {'the same, never restarted' if same else f'NOT the same: {own} {runs(h)}'}; run.sh's terminal: lines {first} to {last}, {'each once' if whole else 'NOT each once'}, prompt {n} {'answered' if answer else 'NOT answered'}, {'ENDED' if terminal.ended() else 'still open'}")
        good = good and same and whole and answer and not terminal.ended()
    held(part, good, f"{what}: only what differs is made anew" + (", and the run goes on" if terminal else ""))
    held("units", h.units(what), "no unit of ours but the broker's two")
    return said


def changed(before, after):
    return {k for k in {*before, *after} if before.get(k, [None])[0] != after.get(k, [None])[0]}


def last_lines(said, n=3):
    return "\n".join("      " + x[:420] for x in said.strip().splitlines()[-n:])


PTY = r'''
import fcntl, os, pty, select, struct, sys, termios, time
pid, fd = pty.fork()
if not pid:
    time.sleep(0.3)
    os.execvp(sys.argv[2], sys.argv[2:])
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 200, 0, 0))
os.mkfifo(sys.argv[1] + ".in")
typed, out = os.open(sys.argv[1] + ".in", os.O_RDWR), open(sys.argv[1], "wb", buffering=0)
while True:
    for f in select.select([fd, typed], [], [])[0]:
        try:
            data = os.read(f, 65536)
        except OSError:
            data = b""
        if f == fd and not data:
            out.write(b"\n[ended: %d]\n" % os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
            sys.exit()
        out.write(data) if f == fd else os.write(fd, data)
'''


class Terminal:
    """run.sh of the unpacked archive `version` on a terminal that stays open: .type(text) .read() .until(text, within) .ended()"""

    def __init__(self, h, version, *args):
        self.h, self.file = h, f"/home/nina/terminal-{time.monotonic_ns()}"
        h.sh("cat >/home/nina/pty.py", input=PTY, user="nina")
        h.sh(f"{HOME}cd; nohup python3 -I pty.py {self.file} claude-sandbox-{version}/run.sh --project p {' '.join(args)} >/dev/null 2>&1 &", user="nina")

    def type(self, text):
        self.h.sh(f"printf '%s\\r' '{text}' >{self.file}.in", user="nina")

    def read(self):
        return self.h.run(f"cat {self.file}")[1]

    def until(self, text, within=60):
        end = time.monotonic() + within
        while time.monotonic() < end:
            if text in (said := self.read()) or "[ended:" in said:
                break
            time.sleep(0.5)
        return text in self.read()

    def ended(self):
        return "[ended:" in self.read()

    def ticks(self):
        n = [int(x) for x in re.findall(r"tick (\d+)", self.read())]
        return (n[0], n[-1], n == list(range(n[0], n[-1] + 1))) if n else (0, 0, False)
