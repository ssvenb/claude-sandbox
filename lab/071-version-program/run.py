"""ASM-101, run.py [every_file|history|cuts]: release.py over a made-up history of this repository's own files. Real: git, docker buildx imagetools, a registry. Stand-ins: gh, and the images (a manifest whose config has the digest of what the image is built from)."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "level2"))
import lab
import versions
from versions import Held, edit, run, say

PARTS = ("every_file", "history", "cuts")
if len(sys.argv) < 2:  # side by side, a log and a registry each
    sys.exit(max(p.wait() for p in [subprocess.Popen([sys.executable, "-B", __file__, part], stdout=subprocess.DEVNULL) for part in PARTS]))
part = sys.argv[1]
lab.log_to(HERE / f"results/{part}.log")
held, W = Held(), versions.W / f"071-{part}"
shutil.rmtree(W, ignore_errors=True)
W.mkdir(parents=True)
PORT, NAME = 5991 + PARTS.index(part), f"csl2-071-{part}"
subprocess.run(["docker", "rm", "-fv", NAME], capture_output=True)
run("docker", "run", "-d", "--name", NAME, "-p", f"127.0.0.1:{PORT}:5000", "registry:2@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373")
IMAGES = ("claude-sandbox-services", "claude-sandbox-runs", "claude-sandbox-drivers", "claude-sandbox-web-server")

GH = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
state, argv = os.environ["LAB_STATE"], sys.argv[1:]
releases = json.load(open(state + "/releases.json"))
if argv[:2] == ["release", "view"]:
    print(releases[-1]["tag"]) if releases else sys.exit("release not found")
elif argv[0] == "api":
    print(open(state + "/head").read().strip())
elif argv[:2] == ["release", "create"]:
    tag, file, target = argv[2], argv[3], argv[argv.index("--target") + 1]
    if any(r["tag"] == tag for r in releases): sys.exit("a release with the same tag name already exists")
    subprocess.run(["git", "-C", os.environ["LAB_ROOT"], "tag", tag, target], check=True)
    import tarfile
    releases.append({"tag": tag, "commit": target, "folder": tarfile.open(file).getnames()[0].split("/")[0]})
    json.dump(releases, open(state + "/releases.json", "w"))
else: sys.exit(f"unexpected: {argv}")
'''
# Each call that writes something counts; the one numbered $LAB_CUT and all after it fail, as in a job that was cut short there
SHIM = r'''#!/bin/bash
real=@REAL@
case "$*" in *"imagetools create"*|"release create"*)
  n=$(($(cat "$LAB_STATE/writes") + 1)); echo $n >"$LAB_STATE/writes"
  [ -z "${LAB_CUT:-}" ] || [ $n -lt "$LAB_CUT" ] || { echo "cut short" >&2; exit 1; };; esac
exec "$real" "$@"
'''
# What an image is built from, by install.sh's own code, as .github/images.py asks it
INPUTS = r'''
import json, sys
from pathlib import Path
from types import SimpleNamespace
root = Path(sys.argv[1]); sys.path.insert(0, str(root / "src"))
from orchestration.host import stack
got = {}
port = SimpleNamespace(ask=lambda op, args: [], attached=lambda op, args: got.update({args["name"]: args["labels"][stack.LABEL]}) or 0)
stack.runtime, stack.STORES, stack.ok, stack.say = SimpleNamespace(Runtime=lambda: port), (), lambda *a: None, lambda *a: None
for i in sys.argv[2:]: stack.build(root, i)
print(json.dumps(got))
'''


def http(method, path, data=None, kind="application/octet-stream"):
    r = urllib.request.Request(path if path.startswith("http") else f"http://localhost:{PORT}/v2/{path}", data, {"Content-Type": kind, "Accept": "application/vnd.docker.distribution.manifest.v2+json"}, method=method)
    return urllib.request.urlopen(r)


class History:
    def __init__(self, name):
        self.name, self.state = name, W / name
        self.root = versions.tree(f"t071-{name}")
        (self.state / "bin").mkdir(parents=True)
        for tool, real in (("gh", self.state / "gh"), ("docker", shutil.which("docker"))):
            (self.state / "bin" / tool).write_text(SHIM.replace("@REAL@", str(real)))
        (self.state / "gh").write_text(GH)
        for f in (self.state / "gh", *(self.state / "bin").iterdir()):
            f.chmod(0o755)
        (self.state / "releases.json").write_text("[]")
        shutil.copy(HERE / "release.py", self.root / ".github/release.py")
        (self.root / "VERSION").write_text("0.1\n")
        (self.root / "src/interfaces/driver/host/kinds.py").write_text("# the jobs' kinds, once they have a file of their own (page 10)\n")
        self.push({})

    def push(self, edits, message="x", built=IMAGES, weekly=""):
        """A commit, and the images' jobs of it: `main` of each image in `built` is of this commit's inputs. weekly: another package in all of them, of the same inputs"""
        for file, text in edits.items():
            p = self.root / file
            if text is None:
                p.unlink()
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(p.read_text() + text if p.exists() and not text.startswith("=") else text.removeprefix("="))
        edit(self.root, {}, message)
        self.head = run("git", "-C", self.root, "rev-parse", "HEAD").strip()
        (self.state / "head").write_text(self.head)
        done = subprocess.run([sys.executable, "-B", "-c", INPUTS, self.root, *built], capture_output=True, text=True)
        assert not done.returncode, done.stderr
        for i, inputs in json.loads(done.stdout.splitlines()[-1]).items():
            config = json.dumps({"architecture": "amd64", "os": "linux", "config": {"Labels": {"claude-sandbox.inputs": inputs, "week": weekly}}, "rootfs": {"type": "layers", "diff_ids": []}}).encode()
            d, repo = "sha256:" + hashlib.sha256(config).hexdigest(), f"{self.name}/{i}"
            http("PUT", http("POST", f"{repo}/blobs/uploads/", b"").headers["Location"] + f"&digest={d}", config)
            m = {"schemaVersion": 2, "mediaType": "application/vnd.docker.distribution.manifest.v2+json", "config": {"mediaType": "application/vnd.docker.container.image.v1+json", "size": len(config), "digest": d}, "layers": []}
            http("PUT", f"{repo}/manifests/main", json.dumps(m).encode(), m["mediaType"])

    def ci(self, cut=None, *flags, sha=None):
        """The release's job: (exit status, its last line)"""
        (self.state / "writes").write_text("0")
        env = {**os.environ, "PATH": f"{self.state}/bin:{os.environ['PATH']}", "LAB_STATE": str(self.state), "LAB_ROOT": str(self.root), "REGISTRY": f"localhost:{PORT}/{self.name}", "GITHUB_SHA": sha or self.head, "GITHUB_REF_NAME": "main",
               "GITHUB_REPOSITORY": "o/r", **({"LAB_CUT": str(cut)} if cut else {})}
        done = subprocess.run([sys.executable, self.root / ".github/release.py", *flags], env=env, capture_output=True, text=True)
        return done.returncode, (done.stdout.strip() or done.stderr.strip()).splitlines()[-1]

    def tags(self):
        """{image: {tag: digest}}"""
        def of(i, tag):
            return http("HEAD", f"{self.name}/{i}/manifests/{tag}").headers["Docker-Content-Digest"][7:15]
        return {i: {t: of(i, t) for t in json.loads(http("GET", f"{self.name}/{i}/tags/list").read())["tags"]} for i in IMAGES}

    def releases(self):
        return json.loads((self.state / "releases.json").read_text())

    def sound(self):
        """Why the registry and the releases do not fit the last release, or nothing"""
        tags, last = self.tags(), self.releases()[-1]["tag"]
        minor = last.rpartition(".")[0]
        return [f"{i}: {t}" for i, t in tags.items() if not t.get(last) == t.get(minor) == t["main"]]


def history():
    h = History("history")
    (h.state / "releases.json").write_text('[{"tag": "archive", "commit": "", "folder": ""}]')
    finished = {}

    def expect(what, wanted, edits=None, cut=None, **more):
        if edits is not None:
            h.push(edits, what, **more)
        status, said = h.ci(cut)
        tags = h.tags()
        moved = [f"{i}:{t}" for i, its in finished.items() for t, d in its.items() if tags[i][t] != d]
        for r in h.releases():
            for i in IMAGES:
                if r["tag"] in tags[i]:
                    finished.setdefault(i, {}).setdefault(r["tag"], tags[i][r["tag"]])
        faults = h.sound() if not cut else []
        held("a history", said.startswith(wanted) and (status == 0) == (cut is None) and not moved and not faults, f"{what}: {said}" + (f", WANTED {wanted}" if not said.startswith(wanted) else "") + (f"; exact tags moved: {moved}" if moved else "") + (f"; not at the release: {faults}" if faults else ""))
    expect("no release but `archive` of before", "0.1.0")
    expect("nothing since", "none", {})
    expect("a page about it and a test", "none", {"README.md": "x\n", "tests/unit/test_x.py": "# x\n", "src/broker/spec/REQUIREMENTS.md": "x\n", "src/broker/tests/unit/test_x.py": "# x\n"})
    expect("CI's own code", "none", {".github/ci.py": "# x\n"})
    for n, file in enumerate(("src/services/sandbox/host/daemon.py", "src/interfaces/driver/host/executor.py", "drivers/web/main.py", "web/src/App.tsx", "install.sh", "drivers/cli/main.py", "src/orchestration/host/stack.py", "uv.lock"), 1):
        expect(f"a bugfix: {file}", f"0.1.{n}", {file: "\n# x\n" if not file.endswith("tsx") else "\n// x\n"})
    y = 2
    for file in ("install-host.sh", "src/broker/compose.yml", "src/broker/broker.py", "src/broker/network_range.py", "src/common/__init__.py", "src/common/host/__init__.py", "src/orchestration/host/configure-build-cache.sh", "src/orchestration/host/image.py",
                 "drivers/web/driver.json", "src/services/poll/service.json", "src/services/agent/host/contract.py", "src/services/interface/wire.py", "src/services/interface/server/ready.py", "src/interfaces/driver/host/kinds.py"):
        expect(f"the list: {file}", f"0.{y}.0", {file: "\n# x\n" if not file.endswith("json") else "\n"})
        y += 1
    expect("the weekly build: newer packages, nothing pushed since", f"0.{y - 1}.1", {}, weekly="2027-01-04")
    expect("a file that the archive has is deleted, a plugin's manifest", f"0.{y - 1}.2", {"plugins/mermaid/plugin.json": None}, weekly="2027-01-04")
    text = (h.root / "src/services/delegation/host/contract.py").read_text()
    expect("a contract moved to a place that is not in the list, unchanged", f"0.{y}.0", {"src/services/delegation/host/contract.py": None, "src/services/delegation/host/ops.py": "=" + text}, weekly="2027-01-04", built=())
    (h.root / "src/services/delegation/host/ops.py").unlink()
    expect("and back", f"0.{y + 1}.0", {"src/services/delegation/host/contract.py": "=" + text}, weekly="2027-01-04")
    expect("VERSION raises the minor by hand, beside a bugfix's change", f"0.{y + 5}.0", {"VERSION": f"=0.{y + 5}\n", "drivers/web/main.py": "# y\n"})
    expect("a bugfix after it", f"0.{y + 5}.1", {"drivers/web/main.py": "# z\n"})
    expect("VERSION raises the major", "1.0.0", {"VERSION": "=1.0\n", "src/broker/compose.yml": "# y\n"})
    expect("a minor after it", "1.1.0", {"src/broker/compose.yml": "# z\n"})
    expect("a release that fails (its first write), of a change of the list", "", {"src/broker/broker.py": "# q\n"}, cut=1)
    expect("the next push has a bugfix's change alone: the failed one's is still counted", "1.2.0", {"drivers/web/main.py": "# q\n"})
    old = h.head
    h.push({"drivers/web/main.py": "# r\n"})
    status, said = h.ci(sha=old)
    held("a history", said.startswith("none"), f"a run of an older commit, the branch being on: {said}")
    expect("and that of the newest", "1.2.1")
    say("    the releases:", " ".join(r["tag"] for r in h.releases()), "; the last one's folder:", h.releases()[-1]["folder"])
    say("    the tags of claude-sandbox-drivers:", len(h.tags()["claude-sandbox-drivers"]))


def every_file():
    """decide() for a change of each file of the repository alone, against page 10's list written down here once more, and against what the archive and the images have by the product's own code"""
    h = History("files")
    listed = [r"install-host\.sh", r"src/broker/.+", r"src/common/__init__\.py", r"src/common/host/__init__\.py", r"src/orchestration/host/configure-build-cache\.sh", r"src/orchestration/host/image\.py", r"drivers/[^/]*/driver\.json",
              r"src/services/[^/]*/service\.json", r"src/services/[^/]*/host/contract\.py", r"src/services/interface/.+", r"src/interfaces/driver/host/kinds\.py"]
    files = run("git", "-C", h.root, "ls-files").split("\n")[:-1]
    archive = set(run(sys.executable, "-I", h.root / ".github/archive.py", "list").split("\n"))
    said = run(sys.executable, "-B", "-c", "import sys, json; from pathlib import Path; root = Path(sys.argv[1]); sys.path.insert(0, str(root / 'src'))\nfrom orchestration.host import contents, stack\n"
               "import tempfile\nfound = {'pyproject.toml', 'uv.lock', 'src/orchestration/host/images.Dockerfile'}\nfor i in stack.OF_THE_SANDBOX: found |= {str(f) for f in contents.files(root, i)}\n"
               "with tempfile.TemporaryDirectory() as d:\n    stack.lay_out_pages(root, Path(d), 'claude-sandbox-web-server')\n    found |= {str(p.relative_to(Path(d) / 'checkout')) for p in (Path(d) / 'checkout').rglob('*') if p.is_file()} | {f'drivers/web/server/{p.name}' for p in Path(d).iterdir() if p.is_file()}\nprint(json.dumps(sorted(found)))", h.root)
    image = set(json.loads(said))
    env = {"REGISTRY": "x", "GITHUB_SHA": "x", "GITHUB_REF_NAME": "main"}
    os.environ.update(env)
    import importlib.util
    spec = importlib.util.spec_from_file_location("its_release", HERE / "release.py")
    its = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(its)
    count, wrong = {"a minor": 0, "a bugfix": 0, "none": 0}, []
    for f in files:
        about = {"tests", "spec"} & set(f.split("/")[:-1]) or f.endswith("README.md")
        wanted = "a minor" if any(re.fullmatch(p, f) for p in listed) and not about else "a bugfix" if f in archive | image else "none"
        got = {None: "none", (0, 3, 0): "a minor", (0, 2, 5): "a bugfix"}[its.decide((0, 2, 4), (0, 1), [f], lambda f=f: f in archive | image)]
        count[wanted] += 1
        if got != wanted:
            wrong.append((f, wanted, got))
    held("each file alone", not wrong, f"{len(files)} files: {count}; wrong: {wrong[:5] or 'none'}")
    inside = [f for f in archive | image if {"tests", "spec"} & set(f.split("/")[:-1])]
    say("    files of tests or specifications that an image or the archive has:", inside or "none")


def cuts():
    """Cut short before each of the nine writes of a bugfix and of a minor; then the same commit's job again, or the next push"""
    def one(case):
        kind, cut, then = case
        h = History(f"cut-{kind}-{cut}-{then}")
        assert h.ci()[1] == "0.1.0"
        old = h.tags()
        h.push({"src/broker/broker.py": "# x\n", "drivers/web/main.py": "# x\n"} if kind == "minor" else {"drivers/web/main.py": "# x\n"})
        status, _ = h.ci(cut)
        between, first = h.tags(), [r["tag"] for r in h.releases()]
        if then == "push":
            h.push({"src/services/poll/host/daemon.py": "# y\n"})
        status2, said = h.ci()
        after, names = h.tags(), [r["tag"] for r in h.releases()]
        finished = [(t, i) for t in first for i in IMAGES if between[i][t] != after[i][t] or t in old[i] and old[i][t] != after[i][t]]
        return kind, cut, then, status != 0 and status2 == 0 and not h.sound() and not finished, f"cut at write {cut} of 9 of a {kind}, then {'the next push' if then == 'push' else 'the job again'}: releases {names[1:]}, tags {'fit' if not h.sound() else h.sound()}{', an exact tag of a finished release moved: ' + str(finished) if finished else ''}"
    with ThreadPoolExecutor(6) as pool:
        for kind, cut, then, good, text in pool.map(one, [(k, c, t) for k in ("bugfix", "minor") for c in range(1, 10) for t in ("again", "push")]):
            held("cut short", good, text)


t0 = time.monotonic()
f = globals()[part]
say(f"=== {part}: {(f.__doc__ or 'a made-up history, a push each, with the job that makes the release after it').splitlines()[0]}")
f()
say(f"    ({time.monotonic() - t0:.0f} s)")
subprocess.run(["docker", "rm", "-fv", NAME], capture_output=True)
held.end()
