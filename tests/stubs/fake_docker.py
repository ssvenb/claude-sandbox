#!/usr/bin/env python3
"""A stand-in for `docker`, as LocalDocker (src/contract/host/sandbox_docker.py) calls it: what the
tests' host stages, run.sh and the web server reach through the sandbox API (#156). Its state is
in $FAKE_DOCKER (a directory; tests/support/harness.py's Sandbox.docker sets it up):

  calls.jsonl     every call's argv, a JSON line each (what the tests read back), each `--env NAME`
                  as NAME=VALUE from this process's environment
  containers.json what `create` made: name, image, labels, tty, the create argv
  images.json     [{Id, RepoTags, Config: {Labels}}]: what `images` and `image inspect` know (and
                  what `build` built)
  runtimes        `info`'s runtimes, space-separated (runc); info-fails: `info` fails
  on-start, on-exec, on-build   sh run for an attached start, an exec, a build (their argv as
                  "$@", the container's create argv in $CREATE), its status theirs
"""
import json
import os
import subprocess
import sys

here = os.environ["FAKE_DOCKER"]
args = sys.argv[1:]
# `--env NAME` alone takes its value from docker's own environment, as docker does (#84): the argv
# kept below says it as NAME=VALUE, what the container gets.
args = [f"{a}={os.environ[a]}" if i and args[i - 1] == "--env" and a in os.environ else a for i, a in enumerate(args)]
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


def save():
    with open(path("containers.json"), "w") as f:
        json.dump(containers, f)


def values(flag):
    return [args[i + 1] for i, a in enumerate(args) if a == flag]


def find(ref):
    return next((c for c in containers if ref in (c["Id"], c["Name"].lstrip("/"))), None)


def hook(name, extra_env=None):
    if not os.path.exists(path(name)):
        return 0
    return subprocess.call(["sh", path(name), *args], env={**os.environ, **(extra_env or {})})


def missing(ref):
    print(f"Error response from daemon: No such container: {ref}", file=sys.stderr)
    sys.exit(1)


verb = args[0]
if verb == "create":
    image = args[args.index("--") + 1]
    labels = dict(v.split("=", 1) for v in values("--label"))
    cid = f"{len(containers) + 1:064x}"
    containers.append({"Id": cid, "Name": "/" + values("--name")[0], "Image": image, "create": args,
                       "Config": {"Tty": "--tty" in args, "Labels": labels}, "State": {"Status": "created"},
                       "NetworkSettings": {"Ports": {}}})
    save()
    print(cid)
elif verb == "ps":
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
    c = find(args[-1]) or missing(args[-1])
    c["State"] = {"Status": "running", "Running": True}
    if os.path.exists(path("ports.json")):
        c["NetworkSettings"]["Ports"] = load("ports.json", {})
    save()
    if "--attach" in args:
        sys.exit(hook("on-start", {"CREATE": json.dumps(c["create"])}))
elif verb == "exec":
    sys.exit(hook("on-exec"))
elif verb == "rm":
    if not find(args[-1]):
        missing(args[-1])
    containers = [c for c in containers if c is not find(args[-1])]
    save()
elif verb == "stop":
    find(args[-1]) or missing(args[-1])
elif verb == "images":
    refs = [a for a in args[1:] if not a.startswith("--")]
    for i in images:
        if not refs or any(t == refs[0] or t.startswith(refs[0] + ":") for t in i.get("RepoTags", [])):
            print(i["Id"])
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
        images = [i for i in images if tag not in i.get("RepoTags", [])]
        images.append({"Id": f"sha256:{len(images) + 1:064x}", "RepoTags": [tag],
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
