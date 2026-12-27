#!/usr/bin/env python3
"""A stand-in for `docker` for the image build's acceptance tests (test_image_build.py): the shared one
(tests/stubs/fake_docker.py) for containers, plus what it does not model and these tests need, as
Docker does it:

  build           untags the image the tag named before (it stays, dangling) rather than dropping it;
                  each image a fresh id; on-build (sh, the build's argv as "$@") may fail or block it
  images, image ls, image inspect      the ids alone, with --filter label, --no-trunc, a reference; short ids and
                  tags as Docker takes them
  rmi, image rm, image remove      never an image a container uses (running or stopped: a forced removal
                  untags it, no more); on-remove (sh) runs first, so a test can hold a removal
  ps              the ids alone, with --all, --filter label, --no-trunc
  start           the container's image is the image's id (as Docker's inspect says)

State in $FAKE_DOCKER, as the shared stand-in keeps it (images.json, containers.json, calls.jsonl).
Everything else goes to the shared stand-in.
"""
import json
import os
import subprocess
import sys

HERE = os.environ["FAKE_DOCKER"]
SHARED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "stubs", "fake_docker.py")
args = sys.argv[1:]


def path(name):
    return os.path.join(HERE, name)


def load(name, default):
    try:
        with open(path(name)) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def dump(name, value):
    tmp = path(name + ".tmp")
    with open(tmp, "w") as f:
        json.dump(value, f)
    os.replace(tmp, path(name))


def log():
    with open(path("calls.jsonl"), "a") as f:
        f.write(json.dumps(args) + "\n")


def hook(name, argv):
    if not os.path.exists(path(name)):
        return 0
    return subprocess.call(["sh", path(name), *argv])


def shared():
    """The shared stand-in, which logs the call itself: its status."""
    return subprocess.call([sys.executable, SHARED, *args])


def split(argv, valued=("--filter", "-f", "--format", "--tag", "-t", "--label", "--build-arg", "--file")):
    """Flags (name → values) and positionals; `-f` is --filter only where the verb takes a filter."""
    flags, pos, i = {}, [], 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--") and "=" in a:
            k, v = a.split("=", 1)
            flags.setdefault(k, []).append(v)
        elif a in valued:
            flags.setdefault(a, []).append(argv[i + 1] if i + 1 < len(argv) else "")
            i += 1
        elif a.startswith("-") and a != "-":
            flags.setdefault(a, []).append("")
        else:
            pos.append(a)
        i += 1
    return flags, pos


def short(i):
    return i["Id"].split(":", 1)[-1][:12]


def resolve(images, ref):
    """The image a reference names: an id (full, `sha256:`-less or short) or a tag (`:latest` implied)."""
    bare = ref.split(":", 1)[1] if ref.startswith("sha256:") else ref
    for i in images:
        if ref in i.get("RepoTags", []) or (":" not in ref and f"{ref}:latest" in i.get("RepoTags", [])):
            return i
    if len(bare) >= 4 and all(c in "0123456789abcdef" for c in bare):
        found = [i for i in images if i["Id"].split(":", 1)[-1].startswith(bare)]
        if len(found) == 1:
            return found[0]
    return None


def users(image, containers, images):
    """The containers that use an image (their Image: its id, or a tag that names it)."""
    return [c for c in containers if (resolve(images, c.get("Image", "")) or {}).get("Id") == image["Id"]]


def labelled(labels, spec):
    k, eq, v = spec.partition("=")
    return k in labels and (not eq or labels[k] == v)


def matches(i, filters):
    labels = (i.get("Config") or {}).get("Labels") or {}
    return all(labelled(labels, f.removeprefix("label=")) for f in filters)


def known(flags):
    """No answer to what this stand-in does not do, rather than a wrong one."""
    other = [k for k in flags if k not in ("--all", "--quiet", "--no-trunc", "--filter")] + [f for f in flags.get("--filter", []) if not f.startswith("label=")]
    if other:
        sys.exit(f"image_docker.py: this stand-in has no {', '.join(other)}: {args}")


def images_verb(argv):
    flags, pos = split(argv)
    known(flags)
    shown = [i for i in load("images.json", []) if matches(i, flags.get("--filter", []))]
    if pos:
        ref = pos[0]
        shown = [i for i in shown if any(ref in (t, t.rsplit(":", 1)[0]) for t in i.get("RepoTags", []))]
    for i in shown:
        print(i["Id"] if "--no-trunc" in flags else short(i))
    return 0


def inspect_images(refs):
    images = load("images.json", [])
    found = [resolve(images, r) for r in refs]
    if None in found or not refs:
        print(f"Error: No such image: {refs[found.index(None)] if None in found else ''}", file=sys.stderr)
        return 1
    print(json.dumps(found))
    return 0


def remove(refs, force):
    code = hook("on-remove", args)
    if code:
        return code
    images, containers = load("images.json", []), load("containers.json", [])
    status = 0
    for ref in refs:
        i = resolve(images, ref)
        if i is None:
            print(f"Error response from daemon: No such image: {ref}", file=sys.stderr)
            status = 1
            continue
        by_tag = ref in i.get("RepoTags", []) or f"{ref}:latest" in i.get("RepoTags", [])
        if by_tag and len(i["RepoTags"]) > 1:  # one of several tags: that tag goes, the image stays
            i["RepoTags"] = [t for t in i["RepoTags"] if t not in (ref, f"{ref}:latest")]
            print(f"Untagged: {ref}")
            continue
        using = users(i, containers, images)
        if using:
            running = [c for c in using if (c.get("State") or {}).get("Running")]
            if force and not running:
                for t in i.get("RepoTags", []):
                    print(f"Untagged: {t}")
                i["RepoTags"] = []
                continue
            print(f"Error response from daemon: conflict: unable to delete {short(i)} - image is being used by "
                  f"{'running' if running else 'stopped'} container {using[0]['Id'][:12]}", file=sys.stderr)
            status = 1
            continue
        images = [x for x in images if x is not i]
        print(f"Deleted: {i['Id']}")
    dump("images.json", images)
    return status


def build(argv):
    flags, _ = split(argv, valued=("--tag", "-t", "--label", "--build-arg", "--file", "-f", "--target", "--platform"))
    data = sys.stdin.buffer.read()
    with open(path("context.tar"), "wb") as f:
        f.write(data)
    code = hook("on-build", argv)
    if code:
        return code
    images = load("images.json", [])
    tags = flags.get("--tag", []) + flags.get("-t", [])
    for i in images:
        i["RepoTags"] = [t for t in i.get("RepoTags", []) if t not in tags]
    n = load("next-id.json", 1000)
    dump("next-id.json", n + 1)
    labels = dict(v.split("=", 1) for v in flags.get("--label", []))
    images.append({"Id": f"sha256:{n:064x}", "RepoTags": tags, "Config": {"Labels": labels}, "Created": f"2026-12-13T00:{n % 60:02d}:00Z"})
    dump("images.json", images)
    return 0


def ps(argv):
    flags, _ = split(argv)
    known(flags)
    for c in load("containers.json", []):
        if ("--all" in flags or (c.get("State") or {}).get("Running")) and matches(c, flags.get("--filter", [])):
            print(c["Id"] if "--no-trunc" in flags else c["Id"][:12])
    return 0


def start():
    """The shared stand-in starts it; before, its image is its image's id."""
    containers, images = load("containers.json", []), load("images.json", [])
    ref = args[-1]
    c = next((c for c in containers if ref in (c["Id"], c["Name"].lstrip("/"))), None)
    if c is not None:
        i = resolve(images, c.get("Image", ""))
        if i is not None:
            c["Image"] = i["Id"]
        dump("containers.json", containers)
    return shared()


def main():
    verb, rest = (args[0] if args else ""), args[1:]
    if verb == "image" and rest[:1] in (["ls"], ["list"]):
        log()
        return images_verb(rest[1:])
    if verb == "images":
        log()
        return images_verb(rest)
    if verb == "image" and rest[:1] == ["inspect"]:
        log()
        return inspect_images([a for a in rest[1:] if not a.startswith("-")])
    if verb == "rmi" or (verb == "image" and rest[:1] in (["rm"], ["remove"])):
        log()
        tail = rest if verb == "rmi" else rest[1:]
        return remove([a for a in tail if not a.startswith("-")], force=any(a in ("-f", "--force") for a in tail))
    if verb == "build" or (verb == "image" and rest[:1] == ["build"]) or (verb == "buildx" and rest[:1] == ["build"]):
        log()
        return build(rest if verb == "build" else rest[1:])
    if verb in ("ps",) or (verb == "container" and rest[:1] in (["ls"], ["list"], ["ps"])):
        log()
        return ps(rest if verb == "ps" else rest[1:])
    if verb == "start":
        return start()
    return shared()


sys.exit(main())
