#!/usr/bin/env python3
"""A stand-in for `docker` for the image build's acceptance tests (test_image_build.py): the shared one
(tests/stubs/fake_docker.py) for containers, plus what it does not model and these tests need, as
Docker does it:

  build           untags the image the tag named before (it stays, dangling) rather than dropping it;
                  each image a fresh id; on-build (sh, the build's argv as "$@") may fail or block it
  pull            recorded, nothing else
  images, image ls, image inspect      with --filter (label, dangling, reference), --quiet, --no-trunc,
                  --format, a reference; short ids and tags as Docker takes them
  rmi, image rm, image remove, image prune (--all, --filter label=…/label!=…)   never an image a
                  container uses (running or stopped: a forced removal untags it, no more); on-remove
                  (sh) runs first, so a test can hold a removal
  ps              --all, --filter label/ancestor/name/status, --quiet, --format
  start --attach  the container's image is the image's id (as Docker's inspect says), and a container
                  created with AutoRemove is gone once it ends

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


def matches(i, filters, images):
    for f in filters:
        key, _, value = f.partition("=")
        labels = (i.get("Config") or {}).get("Labels") or {}
        if key == "label" and not labelled(labels, value):
            return False
        if key == "label!" and labelled(labels, value):
            return False
        if key == "dangling" and (value == "true") != (not i.get("RepoTags")):
            return False
        if key == "reference" and not any(_ref_match(t, value) for t in i.get("RepoTags", [])):
            return False
        if key in ("before", "since"):
            other = resolve(images, value)
            if other is None:
                return False
            a, b = images.index(i), images.index(other)
            if (key == "before" and not a < b) or (key == "since" and not a > b):
                return False
    return True


def _ref_match(tag, pattern):
    import fnmatch
    repo = tag.rsplit(":", 1)[0]
    return fnmatch.fnmatchcase(tag, pattern) or fnmatch.fnmatchcase(repo, pattern)


def fields(i, repo_tag):
    repo, _, tg = repo_tag.rpartition(":") if repo_tag else ("<none>", "", "<none>")
    labels = (i.get("Config") or {}).get("Labels") or {}
    return {"ID": i["Id"], "Repository": repo or "<none>", "Tag": tg or "<none>", "Digest": "<none>",
            "CreatedAt": i.get("Created", ""), "CreatedSince": "", "Size": "1GB", "Containers": "N/A",
            "Labels": ",".join(f"{k}={v}" for k, v in labels.items())}


def render(fmt, data, quiet_id):
    if fmt in ("{{json .}}", "json"):
        return json.dumps(data)
    out = fmt
    for k, v in data.items():
        out = out.replace("{{." + k + "}}", str(v)).replace("{{ ." + k + " }}", str(v))
    if "{{" in out:
        out = out.replace("{{json .Labels}}", json.dumps(data.get("LabelsMap", {})))
    return out if out != fmt or "{{" not in fmt else quiet_id


def images_verb(argv):
    flags, pos = split(argv)
    images = load("images.json", [])
    want = flags.get("--filter", []) + flags.get("-f", [])
    shown = [i for i in images if matches(i, want, images)]
    if pos:
        ref = pos[0]
        shown = [i for i in shown if any(t == ref or t.rsplit(":", 1)[0] == ref or _ref_match(t, ref) for t in i.get("RepoTags", []))]
    rows = []
    for i in shown:
        for t in i.get("RepoTags") or [""]:
            rows.append((i, t))
    quiet = "-q" in flags or "--quiet" in flags
    full = "--no-trunc" in flags
    seen = set()
    for i, t in rows:
        ident = i["Id"] if full else short(i)
        if quiet:
            if ident not in seen:
                print(ident)
                seen.add(ident)
            continue
        data = fields(i, t)
        data["ID"] = ident
        data["LabelsMap"] = (i.get("Config") or {}).get("Labels") or {}
        if "--format" in flags:
            print(render(flags["--format"][0], data, ident))
        else:
            print(f"{data['Repository']}\t{data['Tag']}\t{ident}")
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


def prune(argv):
    flags, _ = split(argv, valued=("--filter",))  # -f: --force
    code = hook("on-remove", args)
    if code:
        return code
    images, containers = load("images.json", []), load("containers.json", [])
    want = flags.get("--filter", [])
    every = "-a" in flags or "--all" in flags
    gone = [i for i in images if (every or not i.get("RepoTags")) and matches(i, want, images)
            and not users(i, containers, images)]
    images = [i for i in images if i not in gone]
    for i in gone:
        print(f"deleted: {i['Id']}")
    dump("images.json", images)
    return 0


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
    containers, images = load("containers.json", []), load("images.json", [])
    every = "-a" in flags or "--all" in flags
    shown = []
    for c in containers:
        state = c.get("State") or {}
        if not every and not state.get("Running"):
            continue
        ok = True
        for f in flags.get("--filter", []) + flags.get("-f", []):
            key, _, value = f.partition("=")
            labels = (c.get("Config") or {}).get("Labels") or {}
            if key == "label" and not labelled(labels, value):
                ok = False
            elif key == "ancestor":
                target = resolve(images, value)
                ok = ok and target is not None and (resolve(images, c.get("Image", "")) or {}).get("Id") == target["Id"]
            elif key == "name" and value not in c["Name"]:
                ok = False
            elif key == "status" and state.get("Status") != value:
                ok = False
            elif key == "id" and not c["Id"].startswith(value):
                ok = False
        if ok:
            shown.append(c)
    full = "--no-trunc" in flags
    for c in shown:
        ident = c["Id"] if full else c["Id"][:12]
        if "--format" in flags:
            data = {"ID": ident, "Image": c.get("Image", ""), "Names": c["Name"].lstrip("/"),
                    "State": (c.get("State") or {}).get("Status", ""), "Status": (c.get("State") or {}).get("Status", "")}
            print(render(flags["--format"][0], data, ident))
        else:
            print(ident)
    return 0


def start():
    """The shared stand-in starts it; before, its image is its image's id, after an attached start of
    a container created with AutoRemove, it is gone."""
    containers, images = load("containers.json", []), load("images.json", [])
    ref = args[-1]
    c = next((c for c in containers if ref in (c["Id"], c["Name"].lstrip("/"))), None)
    if c is not None:
        i = resolve(images, c.get("Image", ""))
        if i is not None:
            c["Image"] = i["Id"]
        dump("containers.json", containers)
    code = shared()
    if c is not None and "--attach" in args and ((c.get("create") or {}).get("HostConfig") or {}).get("AutoRemove"):
        containers = [x for x in load("containers.json", []) if x["Id"] != c["Id"]]
        dump("containers.json", containers)
    else:
        containers = load("containers.json", [])
        for x in containers:
            if c is not None and x["Id"] == c["Id"] and "--attach" in args:
                x["State"] = {"Status": "exited", "Running": False}
        dump("containers.json", containers)
    return code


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
    if verb == "image" and rest[:1] == ["prune"]:
        log()
        return prune(rest[1:])
    if verb == "build" or (verb == "image" and rest[:1] == ["build"]) or (verb == "buildx" and rest[:1] == ["build"]):
        log()
        return build(rest if verb == "build" else rest[1:])
    if verb == "pull" or (verb == "image" and rest[:1] == ["pull"]):
        log()
        return 0
    if verb in ("ps",) or (verb == "container" and rest[:1] in (["ls"], ["list"], ["ps"])):
        log()
        return ps(rest if verb == "ps" else rest[1:])
    if verb == "start":
        return start()
    return shared()


sys.exit(main())
