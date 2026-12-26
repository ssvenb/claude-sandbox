#!/usr/bin/env python3
"""A stand-in for `docker`, as LocalDocker (src/orchestration/host/docker.py) calls it: what the
tests' host stages, run.sh and the web server reach through the sandbox API (#156). Its state is
in $FAKE_DOCKER (a directory; tests/support/harness.py's Sandbox.docker sets it up):

  calls.jsonl     every call's argv, a JSON line each (what the tests read back); a create, which
                  comes through Docker's API (tests/stubs/fake_engine.py's fake_docker_create), is
                  ["create", NAME, BODY]
  containers.json what a create made: name, image, labels, tty, the create's body
  images.json     [{Id, RepoTags, Config: {Labels}}]: what `images` (--filter label=…, dangling=…),
                  `image inspect` and `rmi` know (and what `build` built, its tag's earlier image untagged)
  networks.json   what the API made of networks (fake_engine.py's Networks): `network rm`, `network disconnect`
  runtimes        `info`'s runtimes, space-separated (runc); info-fails: `info` fails
  on-start, on-exec, on-build   sh run for the start of a run's agent container (sandbox-<RUN_ID>, detached: what it does goes on in the
                  engine, fake_engine.py's Containers, with none at all it ends at once), an exec, a build (their argv as
                  "$@"), its status theirs; on-detached: for another's start, whose container has then ended

The runs' own containers, claude-sandbox-run-… and claude-sandbox-executor-… (SBX-32), run what they are asked to, as processes of this machine (own_containers.py).
"""
import contextlib
import fcntl
import json
import os
import re
import subprocess
import sys
import time

here = os.environ["FAKE_DOCKER"]
args = sys.argv[1:]
with open(os.path.join(here, "calls.jsonl"), "a") as f:
    f.write(json.dumps(args) + "\n")


def path(name):
    return os.path.join(here, name)


def load(name, default):
    try:
        with open(path(name)) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


containers = load("containers.json", [])
images = load("images.json", [])


@contextlib.contextmanager
def changing():
    """`containers` as they are now, saved after the change, one caller at a time (fake_docker_create too)."""
    with open(path("containers.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        containers[:] = load("containers.json", [])
        yield
        tmp = path(f"containers.json.{os.getpid()}.tmp")
        with open(tmp, "w") as f:  # whole, or not at all: another session's docker may read it now
            json.dump(containers, f)
        os.replace(tmp, path("containers.json"))


def values(flag):
    return [args[i + 1] for i, a in enumerate(args) if a == flag]


def find(ref):
    c = next((c for c in containers if ref in (c["Id"], c["Name"].lstrip("/"))), None)
    if c is not None and os.path.exists(path(f"exit-{c['Id']}")):  # it ran in the engine, and has ended
        with open(path(f"exit-{c['Id']}")) as f:
            c["State"] = {"Status": "exited", "Running": False, "ExitCode": int(f.read() or 0)}
    return c


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def engine(cid, what, **body):
    """The engine told of the container, where there is one (fake_engine.py)."""
    if os.environ.get("DOCKER_HOST", "").startswith("unix:///"):
        import fake_engine
        fake_engine.ask(os.environ["DOCKER_HOST"], cid, what, **body)


def hook(name):
    if not os.path.exists(path(name)):
        return 0
    return subprocess.call(["sh", path(name), *args])


def missing(ref):
    print(f"Error response from daemon: No such container: {ref}", file=sys.stderr)
    sys.exit(1)


verb = args[0]
if verb == "ps":
    want = [f.split("=", 1)[1].split("=", 1) for f in values("--filter")]
    for c in containers:
        if all(c["Config"]["Labels"].get(k) == v for k, v in want):
            print(c["Id"])
elif verb == "inspect" and args[1] == "--format":
    print("2026-01-01T00:00:00Z" if find(args[-1]) else "")
elif verb == "inspect":
    found = [find(ref) for ref in args[3:]]
    if None in found:
        missing(args[3 + found.index(None)])
    print(json.dumps(found))
elif verb == "start":
    with changing():
        c = find(args[-1]) or missing(args[-1])
        c["State"] = {"Status": "running", "Running": True, "StartedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        if os.path.exists(path("ports.json")):
            c["NetworkSettings"]["Ports"] = load("ports.json", {})
    import own_containers
    if own_containers.is_one(c["Name"]):
        engine(c["Id"], "start", own=own_containers.process(c["create"], dict(os.environ)), tty=False)
        sys.exit(0)
    if "--attach" in args:
        sys.exit(hook("on-start"))
    if re.fullmatch(r"/sandbox-[0-9a-f]{6}", c["Name"]):
        engine(c["Id"], "start", argv=["sh", path("on-start"), *args] if os.path.exists(path("on-start")) else ["true"], env=dict(os.environ),
               tty=bool(c["Config"].get("Tty")))
        sys.exit(0)
    engine(c["Id"], "told", action="start")
    if os.path.exists(path("on-detached")):  # a container that does its work at once, and has ended
        hook("on-detached")
        with changing():
            if c := find(args[-1]):  # none where it was removed meanwhile
                c["State"] = {"Status": "exited", "Running": False}
        engine(c["Id"], "told", action="die") if c else None
elif verb == "exec":
    sys.exit(hook("on-exec"))
elif verb == "rm":
    c = find(args[-1]) or missing(args[-1])
    if c.get("State", {}).get("Running"):
        engine(c["Id"], "kill", signal=9)
    with changing():
        containers.remove(find(args[-1]) or missing(args[-1]))
    engine(c["Id"], "told", action="destroy")
elif verb == "logs":
    c = find(args[-1]) or missing(args[-1])
    lines = []
    if os.path.exists(path(f"log-{c['Id']}")):
        with open(path(f"log-{c['Id']}"), "rb") as f:
            lines = f.read().splitlines(keepends=True)
    [tail] = values("--tail") or [len(lines)]
    sys.stdout.buffer.write(b"".join(lines[max(0, len(lines) - int(tail)):]))
elif verb == "kill":
    c = find(args[-1]) or missing(args[-1])
    [signum] = values("--signal") or [9]
    engine(c["Id"], "kill", signal=int(signum))
elif verb == "network":  # those Docker's API made (fake_engine.py's Networks)
    import fake_engine

    def drop(found):
        ref = args[2] if args[1] == "rm" else args[-2]
        n = next((n for n in found.values() if ref in (n["Id"], n["Name"])), None)
        if n is not None and args[1] == "rm":
            del found[n["Id"]]
        elif n is not None:
            n["Containers"].pop(args[-1], None)
        return n
    if fake_engine.Networks(here).change(drop) is None:
        print(f"Error response from daemon: network {args[2]} not found", file=sys.stderr)
        sys.exit(1)
elif verb == "stop":
    find(args[-1]) or missing(args[-1])
elif verb == "images":
    refs = [a for i, a in enumerate(args[1:], 1) if not a.startswith("--") and args[i - 1] != "--filter"]
    filters = [f.split("=", 1) for f in values("--filter")]

    def wanted(i):
        labels = i.get("Config", {}).get("Labels") or {}
        for key, value in filters:
            if key == "label" and not (value in labels or "=" in value and labels.get(value.split("=", 1)[0]) == value.split("=", 1)[1]):
                return False
            if key == "dangling" and (value == "true") != (not i.get("RepoTags")):
                return False
        return not refs or any(t == refs[0] or t.startswith(refs[0] + ":") for t in i.get("RepoTags", []))
    for i in images:
        if wanted(i):
            print(i["Id"])
elif verb == "rmi":  # as Docker: never an image a container, running or stopped, uses
    for ref in args[1:]:
        i = next((i for i in images if ref in (i["Id"], *i.get("RepoTags", []))), None)
        if i is None or any(c.get("Image") in (i["Id"], *i.get("RepoTags", [])) for c in containers):
            print(f"Error response from daemon: conflict or no such image: {ref}", file=sys.stderr)
            sys.exit(1)
        images.remove(i)
        with open(path("images.json"), "w") as f:
            json.dump(images, f)
elif verb == "image" and args[1] == "inspect":
    found = [next((i for i in images if ref in (i["Id"], *i.get("RepoTags", []))), None) for ref in args[2:]]
    if None in found:
        print(f"Error: No such image: {args[2 + found.index(None)]}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(found))
elif verb == "build":
    data = sys.stdin.buffer.read()
    with open(path("context.tar"), "wb") as f:
        f.write(data)
    code = hook("on-build")
    if code == 0:  # the image is there now, with its tag and labels
        tag = values("--tag")[0]
        for i in images:  # the image the tag named before keeps no tag, as Docker leaves it
            i["RepoTags"] = [t for t in i.get("RepoTags", []) if t != tag]
        images.append({"Id": f"sha256:{max((int(i['Id'].split(':')[-1], 16) for i in images), default=0) + 1:064x}", "RepoTags": [tag],
                       "Config": {"Labels": dict(v.split("=", 1) for v in values("--label"))}})
        with open(path("images.json"), "w") as f:
            json.dump(images, f)
    sys.exit(code)
elif verb == "info":
    if os.path.exists(path("info-fails")):
        print("Cannot connect to the Docker daemon", file=sys.stderr)
        sys.exit(1)
    runtimes = open(path("runtimes")).read().split() if os.path.exists(path("runtimes")) else ["runc"]
    print(json.dumps({"Runtimes": {r: {} for r in runtimes}, "ServerVersion": "27.0"}))
