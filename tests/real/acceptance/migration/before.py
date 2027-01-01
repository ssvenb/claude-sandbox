"""A host of the test's own (released.py) with the version before on it, as its users have it, for the tests of the migration script: the release `archive` of the sandbox's own repository and its images from ghcr.io, installed by its own two installers; and the version that it is to be moved to.

    Before()
      .archived()            the version before out of its archive, brought up with OPTIONS; its images have the small agent's image of the tests to build and the plugin `probe` (stack_runs.py) besides, and come from the test's own registry, by the digests that images.json then has; `.folder` where it was unpacked to
      .cloned()              the same from a clone of that commit, with small pages: it builds its images itself; `.pull()`: the clone is this checkout from now on
      .stamped()             the stamp of the timer that the version before the stack left in the home
      .migrate(*args, user=) the migration script of `.checkout`; `.cut(when)`: the same, killed with all it started in the moment in which the shell command `when` says yes: whether that came
    has_copies(host, at)     whether there are home copies at that place
    snapshot(host)           all that the script may change, for a run that is to change nothing"""
from __future__ import annotations

import json
import re
import shlex

from acceptance import stack_host
from acceptance.stack_host import HOME, KEPT, NAME, UID
from acceptance.stack_stub import BUILT, DRIVERS_IMAGE, RUNS_IMAGE, SERVICES_IMAGE
from real.acceptance.stack.released import Released
from real.acceptance.stack.stack_runs import PLUGIN, PROBE, RECIPE, lay_out
from real.acceptance.stack.web_stack import SMALL

ARCHIVE = "https://github.com/ssvenb/claude-sandbox/releases/download/archive/claude-sandbox.tar.gz"
SOURCE = "https://github.com/ssvenb/claude-sandbox/archive/{commit}.tar.gz"
SCRIPT = "migrate-to-0.1.py"  # MIG-21
UNIT = "claude-sandbox-stack.service"
UNITS_FILE = f"/etc/systemd/system/{UNIT}"
STAGED = "/run/claude-sandbox-stack"
HOMES_BEFORE, HOMES_NOW = f"{KEPT}/state/agent/homes", f"{KEPT}/state/homes"
STAMP = f"{HOME}/.local/share/systemd/timers/stamp-claude-sandbox-sweep-runs.timer"
OPTIONS = (("--port", "9443", "--env", "MY_SECRET"), {"MY_SECRET": "of-nina-alone"})

CUT = r"""import os, signal, subprocess, sys
when, command = sys.argv[1], sys.argv[2:]
with open("/root/cut.said", "w") as said:
    work = subprocess.Popen(command, cwd="/", stdin=subprocess.DEVNULL, stdout=said, stderr=said, start_new_session=True)
while work.poll() is None:
    if subprocess.run(["bash", "-c", when], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
        os.killpg(work.pid, signal.SIGKILL)
        work.wait()
        sys.exit(0)
sys.exit(1)
"""


class Before(Released):
    def archived(self) -> None:
        lay_out(self)  # what NAME is to have entered, and in the clone, of which the new version is made
        self.sh(f"mkdir -p ~/before && curl -fsSL {ARCHIVE} | tar -xz -C ~/before", user=NAME)
        self.folder = self.sh(f"ls -d {HOME}/before/*").strip()
        assert "x-claude-sandbox-version: 11\n" in self.sh(f"cat {self.folder}/src/broker/compose.yml"), "the check itself: the release `archive` is not of the version before"
        digests = json.loads(self.sh(f"cat {self.folder}/images.json"))
        self.sh(" && ".join(f"docker pull --quiet {self.owner}/{image}@{digests[image]}" for image in BUILT), timeout=900)
        self.sh("mkdir -p /root/small/probe && cat >/root/small/Dockerfile.agent", input=RECIPE)
        self.sh("cat >/root/small/probe/plugin.py", input=PROBE)
        self.sh("cat >/root/small/probe/plugin.json", input=json.dumps(PLUGIN))
        self.sh(f"mkdir -p {self.folder}/plugins/probe && cat >{self.folder}/plugins/probe/plugin.json", user=NAME, input=json.dumps(PLUGIN))
        its = {SERVICES_IMAGE: "COPY Dockerfile.agent /opt/claude-sandbox/Dockerfile\nCOPY probe /opt/claude-sandbox/plugins/probe\n", RUNS_IMAGE: "COPY probe /opt/claude-sandbox/plugins/probe\n", DRIVERS_IMAGE: "COPY probe/plugin.json /opt/claude-sandbox/plugins/probe/plugin.json\n"}
        for image in BUILT:
            self.sh(f"docker build --quiet --provenance=false --tag cs-test-before/{image} --file - /root/small", input=f"FROM {self.owner}/{image}@{digests[image]}\n{its.get(image, '')}LABEL of-the-test=1\n")
        self.build()
        for image in BUILT:  # in use, or install.sh of the version before would take them for old ones of its own and remove them
            self.docker("create", "--name", f"cs-keeps-{image}", f"cs-test-of-ci/{image}", "nothing")
        self.registry()
        for image in BUILT:
            ref = f"{self.owner}/{image}:main"
            self.sh(f"docker tag cs-test-before/{image} {ref} && docker push --quiet {ref}", timeout=600)
            digests[image] = next(d for d in json.loads(self.docker("image", "inspect", "--format", "{{json .RepoDigests}}", ref)) if d.startswith(f"{self.owner}/{image}@") and digests[image] not in d).partition("@")[2]
        self.sh(f"cat >{self.folder}/images.json", user=NAME, input=json.dumps(digests))
        self.checkout = self.folder
        self.up()

    def cloned(self) -> None:
        self.new = f"{HOME}/what-git-pull-brings"
        place = shlex.quote(self.checkout)
        self.sh(f"mv {place} {self.new} && mkdir {place} /tmp/a && curl -fsSL {ARCHIVE} | tar -xz -C /tmp/a", user=NAME)
        commit = re.fullmatch(r"claude-sandbox-([0-9a-f]{40})", self.sh("ls /tmp/a").strip())[1]
        self.sh(f"curl -fsSL {SOURCE.format(commit=commit)} | tar -xz --strip-components=1 -C {place} && rm -rf {place}/lab {place}/research", user=NAME)
        for name, text in SMALL.items():
            self.sh(f"cat >{shlex.quote(f'{self.checkout}/{name}')}", user=NAME, input=text)
        lay_out(self)
        self.up()

    def pull(self) -> None:
        self.sh(f"rsync -a --delete --exclude /.git --exclude /.venv {self.new}/ {shlex.quote(self.checkout)}/", user=NAME)
        lay_out(self)

    def up(self) -> None:
        self.prepared = self.install_host()
        assert self.prepared.status == 0, f"the check itself: the version before: {self.prepared.said[-3000:]}"
        self.installed = self.install_web(*OPTIONS[0], env=OPTIONS[1])
        assert self.installed.status == 0, f"the check itself: the version before: {self.installed.said[-3000:]}"

    def stamped(self) -> None:
        self.sh(f"mkdir -p {STAMP.rpartition('/')[0]} && touch {STAMP}", user=NAME)

    def migrate(self, *args, user: str = "root", timeout: int = 900) -> stack_host.Done:
        return self.run(f"cd / && {shlex.quote(self.checkout)}/{SCRIPT} {shlex.join(args or ('--user', NAME))}", user=user, timeout=timeout)

    def cut(self, when: str) -> bool:
        done = self.run(shlex.join(["python3", "-I", "-c", CUT, when, f"{self.checkout}/{SCRIPT}", "--user", NAME]), timeout=900)
        assert done.status in (0, 1), f"the check itself: {done.said[-1500:]}"
        return done.status == 0


def has_copies(host, at: str) -> bool:
    """Whether there are home copies at that place; an empty directory there is none: Docker makes one in the agent service's own directory, the place at which it mounts them for its container."""
    return bool(host.run(f"ls -A {at} 2>/dev/null").said.strip())


def snapshot(host) -> dict:
    """The files of root's and of systemd's, what is mounted, the containers with when they were started, where the home copies are."""
    return {"files": host.sh("find /etc/systemd/system /etc/claude-sandbox /usr/local/lib/claude-sandbox /etc/docker /var/lib/claude-sandbox -printf '%p %y %m %u %l\\n' 2>/dev/null | sort; find /etc/systemd/system /etc/claude-sandbox /usr/local/lib/claude-sandbox /etc/docker /var/lib/claude-sandbox -type f -not -path '*__pycache__*' -exec sha256sum {} + | sort"),
            "the unit": host.run(f"systemctl is-active {UNIT}; systemctl is-enabled {UNIT}").said,
            "mounts": host.run("grep -c claude-sandbox-stack /proc/self/mounts").said.strip(), "the stamp": host.run(f"test -e {STAMP}").status,
            "containers": sorted(host.sh("docker ps --all --quiet --no-trunc | xargs docker inspect --format '{{.Name}} {{.Id}} {{.State.StartedAt}} {{.State.Status}}'").splitlines()),
            "the home copies": host.sh(f"find {KEPT}/state -maxdepth 3 -path '*homes*' -printf '%p %y %i %U %l\\n' | sort; true"), "whose": UID}
