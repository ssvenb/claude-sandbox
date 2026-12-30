#!/usr/bin/env python3
"""A release of level 2, as CI would make it: the stack's compose file, each image named by its digest, as an OCI artifact in the lab's registry.

    release.py TAG [--change IMAGE]... [--edit OLD=NEW]...     --change: that image is another than in the release before (one more file in it)

The file is the product's own: `src/broker/stack.py render` of the checkout writes it (the template and the drivers' manifests), for IDs and blocks of addresses that are then
replaced by variables; what `stack.py up` mounts under /run is named where it lies. Nothing of the product is imported. Prints the artifact's digest."""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

LAB, W = Path(__file__).resolve().parent, Path(os.environ.get("LAB_WORK", "/tmp/cs-level2"))
ROOT = LAB.parents[1]
HERE, THERE = "localhost:5443/ssvenb", "registry.lab/ssvenb"  # the same registry, from this machine's Docker and from a host of the lab's
IMAGES = {f"claude-sandbox-{n}": d for n, d in {
    "services": "sha256:d164ecdcdcc4f0ce036e6ee817e7f83c88e44312eff40e2710eab8f920061ab8", "drivers": "sha256:2ed56a0a98cd2148327565d37f05baf4dccaf7d3ba76d547086299b7eeb5cfdf",
    "runs": "sha256:97753170fbc5389c1b4d7f48fc1f59f46ff700d2e73be305591a870cb73493e8", "web-server": "sha256:cd155ae7beebfbd5d6cfe274c05f03087ef1007cb7209d86f802d714ececc69f"}.items()}
UID, GID = 1999999991, 1999999992  # found again in what was rendered
PLACES = {"sessions": "state/sessions", "runs": "state/runs", "volumes": "state/volumes", "homes": "state/homes", "mirrors": "workspaces", "data": "data", **{n: f"state/{n}" for n in (
    "agent", "credentials", "plugin-data", "credproxy", "delegation")}}  # ARCHITECTURE.md, The stack's volume; `homes` beside `agent` (ASM-65)
AT = "/home/sandbox/.local/state/claude-sandbox"
# The agent's image that a run builds: a small one whose program answers what is typed, counting, and prints a numbered line each half second (its conversation and its output, by which a loss shows).
AGENT = r'''FROM python:3.13-alpine
RUN printf '%s\n' 'import sys, threading, time' 'said = []' 'lock = threading.Lock()' 'def out(x):' '    with lock: print(x, flush=True)' 'def tick():' '    n = 0' '    while True:' '        n += 1; out(f"tick {n}"); time.sleep(0.5)' 'threading.Thread(target=tick, daemon=True).start()' 'for line in sys.stdin:' '    said.append(line.strip()); out(f"answer {len(said)} to {said[-1]!r}, after {said[:-1]}")' >/agent.py
ENTRYPOINT ["python3", "-u", "/agent.py"]
'''


def run(*argv, **more):
    done = subprocess.run(argv, capture_output=True, text=True, **more)
    if done.returncode:
        sys.exit(f"{' '.join(map(str, argv))[:200]}: exit {done.returncode}\n{done.stdout[-1500:]}{done.stderr[-3000:]}")
    return done.stdout


def pushed(name, tag, changed):
    """The image in the lab's registry, by its digest: ghcr.io's own, the services' with the lab's agent recipe in place of the real one (a build of 3.5 GB), a changed one with a file more."""
    recipe, folder = f"FROM ghcr.io/ssvenb/{name}@{IMAGES[name]}\n", tempfile.mkdtemp()
    if name == "claude-sandbox-services":
        Path(folder, "agent.Dockerfile").write_text(AGENT)
        recipe += "COPY agent.Dockerfile /opt/claude-sandbox/Dockerfile\n"
    if changed:
        Path(folder, "release").write_text(f"{tag}\n")
        recipe += "COPY release /etc/lab-release\n"
    Path(folder, "Dockerfile").write_text(recipe)
    config, ref = W / "docker-ci", f"{HERE}/{name}"
    config.mkdir(exist_ok=True)
    if not (config / "config.json").exists():
        run("docker", "--config", str(config), "login", "localhost:5443", "-u", "ci", "--password-stdin", input=(W / "password").read_text())
    run("docker", "build", "-q", "-t", f"{ref}:{tag}", folder, env={**os.environ, "DOCKER_BUILDKIT": "0"})
    out = run("docker", "--config", str(config), "push", f"{ref}:{tag}")
    return f"{THERE}/{name}@{re.search(r'digest: (sha256:[0-9a-f]{64})', out)[1]}"


def published_file(refs, edits=()):
    text = run(sys.executable, "-I", "-B", ROOT / "src/broker/stack.py", "render", ROOT / "src/broker/compose.yml", str(UID), str(GID), "10.213.0.0/16")
    text = "# A release's: the same for every host. What is a host's own comes from the .env beside root's file, which includes this one.\n" + text.split("\n", 1)[1]
    text = text.replace(str(UID), "${CLAUDE_SANDBOX_UID:?}").replace(str(GID), "${CLAUDE_SANDBOX_GID:?}")
    for name, block in (("SERVICES", 240), ("WEB", 224), ("SIGNED", 208), ("FRONT", 192)):
        assert f"10.213.255.{block}/28" in text, name
        text = text.replace(f"10.213.255.{block}/28", f"${{CLAUDE_SANDBOX_NET_{name}:?}}")
    # root's files, read-only, where they lie; the volume's directories by subpath
    text = re.sub(r"/run/claude-sandbox-stack/sign-in\.([a-z]+)", r"${CLAUDE_SANDBOX_KEPT:?}/sign-in/\1", text)

    def place(m):
        name, target = m[1], m[2]
        its = f'{{type: volume, source: stack, target: "{target}", volume: {{subpath: {PLACES[name]}, nocopy: true}}}}'
        if name == "agent":  # its home copies, at the path they have now
            its += f'\n      - {{type: volume, source: stack, target: "{AT}/agent/homes", volume: {{subpath: state/homes, nocopy: true}}}}'
        return its
    text, writable = re.subn(r'\{type: bind, source: /run/claude-sandbox-stack/([a-z-]+), target: "([^"]+)", bind: \{create_host_path: false\}\}', place, text)
    text = re.sub(r"source: /run/claude-sandbox-stack/([a-z.]+)", r'source: "${CLAUDE_SANDBOX_KEPT:?}/\1"', text)
    assert "/run/claude-sandbox-stack" not in text and writable == 11, (writable, re.findall(r".*claude-sandbox-stack.*", text))
    # the images, fetched by Compose where they are not there
    text = text.replace("  pull_policy: never\n", "")
    for name, ref in refs.items():
        text = re.sub(rf'image: "?{name}"?$', f"image: {ref}", text, flags=re.M)
    assert not re.search(r"image: \"?claude-sandbox", text)
    # what an option leaves out is a profile's; the guard against a host part that is too old
    for name, profile in (("orchestrator", "orchestrator"), ("web", "web"), ("web-server", "web"), ("sign-in", "sign-in")):
        text = re.sub(rf"^  {name}:\n    <<: \*container\n", f"  {name}:\n    <<: *container\n    profiles: [{profile}]\n", text, count=1, flags=re.M)
    text = text.replace("name: claude-sandbox\n", 'x-host-part: "${CLAUDE_SANDBOX_HOST_PART_1:?this release needs a newer host part: run install-host.sh of its archive}"\nname: claude-sandbox\n', 1)
    text += 'volumes:\n  stack: {name: "claude-sandbox-${CLAUDE_SANDBOX_UID:?}", external: true}\n'
    for old, new in edits:
        assert old in text, old
        text = text.replace(old, new)
    return text


def publish(text, tag):
    """By `docker compose publish -y` of Compose 5.8.1, in a container that trusts the lab's authority, as `ci`. The variables have to be there, with any value."""
    folder = W / "release"
    folder.mkdir(exist_ok=True)
    (folder / "compose.yml").write_text(text)
    given = "\n".join(f"{n}={'10.0.0.0/28' if '_NET_' in n else '1'}" for n in sorted(set(re.findall(r"\$\{(\w+):\?", text))))
    (folder / ".env").write_text(given + "\n")
    script = f"mkdir /c && cd /c && tar xf - && docker login -u ci --password-stdin push.lab <password 2>/dev/null >&2 && docker compose publish -y push.lab/ssvenb/claude-sandbox-stack:{tag}"
    tar = subprocess.run(["tar", "-cf", "-", "-C", folder, "compose.yml", ".env", "-C", W, "password"], capture_output=True, check=True).stdout
    done = subprocess.run(["docker", "run", "--rm", "-i", "--network", "csl2", "--entrypoint", "sh", "csl2-host", "-c", script], input=tar, capture_output=True)
    said = (done.stdout + done.stderr).decode()
    if done.returncode:
        sys.exit(f"publish: exit {done.returncode}: {said[-2500:]}")
    head = run("curl", "-sSI", "--cacert", W / "ca.crt", "-H", "Accept: application/vnd.oci.image.manifest.v1+json", f"https://localhost:5444/v2/ssvenb/claude-sandbox-stack/manifests/{tag}")
    return re.search(r"(?i)docker-content-digest: (\S+)", head)[1]


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("tag")
    p.add_argument("--change", action="append", default=[])
    p.add_argument("--edit", action="append", default=[])
    p.add_argument("--print", action="store_true")
    a = p.parse_args()
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(4) as pool:
        refs = dict(zip(IMAGES, pool.map(lambda n: pushed(n, a.tag, n.removeprefix("claude-sandbox-") in a.change), IMAGES)))
    text = published_file(refs, [e.split("=", 1) for e in a.edit])
    if a.print:
        print(text)
    print(f"{THERE}/claude-sandbox-stack:{a.tag} {publish(text, a.tag)}")
