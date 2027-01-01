"""What 075 and 076 share besides lab.py: the decided path (mounts from disk, the compose file on disk, the images by ONE moving tag, `main`).

    move(owner, image, label, files)  CI's part: `main` of registry.lab/<owner>/<image> moved to another image: the real one with a label's file more and `files` {path in it: text} in place of its own
    file_of(owner, last, edits)       the compose file as install-host.sh would write it, images by their tag; last: how the web server's container waits for all others (None: not at all)
    TagHost(name, owner)              a host of lab.py's with that file on disk (/etc/claude-sandbox/stack.yml, which compose.yml includes beside host.yml) and no loop for a late address in its broker
      .command(*more)                 THE command, --pull always and no terminal: (seconds, exit status, what it said)

Each host has an owner of its own in the registry, so that those that run side by side move no tag of another's."""
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import release
from lab import HERE, Host

SHORT = ("services", "drivers", "runs", "web-server")
OF = {"services": {"sandbox", "agent", "credentials", "plugin-data", "credproxy", "delegation", "poll"}, "drivers": {"sweep", "orchestrator", "web"}, "runs": {"jobs"}, "web-server": {"web-server"}}
ALL = sorted(set().union(*OF.values()))
NO_LOOP = r'''
import sys
from pathlib import Path
f = Path(sys.argv[1], "src/broker/broker.py"); t = f.read_text()
line = "        threading.Thread(target=broker.follow_stack, daemon=True).start()\n"
assert t.count(line) == 1
f.write_text(t.replace(line, ""))
'''


def move(owner, image, label, files=None):
    name = f"claude-sandbox-{image}"
    recipe, at = [f"FROM ghcr.io/ssvenb/{name}@{release.IMAGES[name]}"], f"localhost:5443/{owner}/{name}:main"
    with tempfile.TemporaryDirectory() as d:
        put = {"/etc/lab-release": f"{label}\n", **({"/opt/claude-sandbox/Dockerfile": release.AGENT} if image == "services" else {}), **(files or {})}
        for n, (path, text) in enumerate(put.items()):
            Path(d, str(n)).write_text(text)
            os.chmod(Path(d, str(n)), 0o644)
            recipe.append(f"COPY {n} {path}")
        Path(d, "Dockerfile").write_text("\n".join(recipe) + "\n")
        release.run("docker", "build", "-q", "-t", at, d, env={**os.environ, "DOCKER_BUILDKIT": "0"})
    config = release.W / f"docker-ci-{owner}"
    config.mkdir(exist_ok=True)
    release.run("docker", "--config", str(config), "login", "localhost:5443", "-u", "ci", "--password-stdin", input=(release.W / "password").read_text())
    release.run("docker", "--config", str(config), "push", "-q", at)


def move_all(owner, label="first", files=None):
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda i: move(owner, i, label, (files or {}).get(i)), SHORT))


def file_of(owner, last="service_started, required: false", edits=(), registry="registry.lab"):
    text = release.published_file({f"claude-sandbox-{i}": f"{registry}/{owner}/claude-sandbox-{i}:main" for i in SHORT})
    text = "".join(line for line in text.splitlines(True) if not line.startswith("x-host-part:"))  # level 2's guard
    if last:
        waits = ", ".join(f"{n}: {{condition: {last}}}" for n in ALL if n != "web-server")
        edits = [("  web-server:\n    <<: *container\n", f"  web-server:\n    <<: *container\n    depends_on: {{{waits}}}\n"), *edits]
    for old, new in edits:
        assert old in text, old
        text = text.replace(old, new)
    return text


class TagHost(Host):
    def __init__(self, name, owner, last="service_started, required: false", edits=(), registry="registry.lab", **options):
        super().__init__(name)
        self.owner = owner
        self.put("patch_product.py", "/root/patch_product.py")
        from lab import CHECKOUT
        self.sh(f"python3 -I /root/patch_product.py '{CHECKOUT}' && python3 -I - '{CHECKOUT}'", input=NO_LOOP)
        self.install_host()
        self.host_part(**options)
        self.sh("printf 'name: claude-sandbox\\ninclude:\\n  - path: [./stack.yml, ./host.yml]\\n' >/etc/claude-sandbox/compose.yml")
        self.file(last, edits, registry)

    def file(self, last="service_started, required: false", edits=(), registry="registry.lab"):
        self.sh("cat >/etc/claude-sandbox/stack.yml", input=file_of(self.owner, last, edits, registry))

    def command(self, *more):
        return self.update("--pull", "always", *more)

    def images(self):
        """{service: the label of the release that its container's image is of}"""
        said = self.sh("for c in $(docker ps -aq --filter label=com.docker.compose.project=claude-sandbox); do docker inspect -f '{{index .Config.Labels \"com.docker.compose.service\"}} {{.Image}}' $c; done").split("\n")
        by = dict(x.split() for x in said if x)
        labels = {i: self.sh(f"docker run --rm --network none --entrypoint cat {i} /etc/lab-release 2>/dev/null || echo real").strip() for i in set(by.values())}
        return {s: labels[i] for s, i in sorted(by.items())}


def last_lines(said, n=3):
    return "\n".join("      " + x[:420] for x in said.strip().splitlines()[-n:])
