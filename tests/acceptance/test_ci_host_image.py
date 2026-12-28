"""Acceptance tests of the host image CI pushes to GitHub's container registry (REQUIREMENTS.md, "Tests in CI": CI-32 to CI-37, CI-40
to CI-44, STK-33; SECURITY.md, "Tests in CI": CI-38, CI-39), through the one job of .github/workflows that may write packages, as GitHub runs it:
its `if:` for an event and for how the run's other jobs ended, then its steps, their scripts run for real in a checkout of a repository
of their own (this one's code). `docker` and `gh` are stand-ins (Registry): a registry that is private, as one is before its owner says
otherwise, and GitHub's answer to which commit the branch's head is. What the built image holds the stand-in says too (inside.json), as files that Docker would export. The last two tests are on a real Docker and a registry of their own on this
machine, under the name ghcr.io to the job alone: none reaches GitHub's."""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

from acceptance import real_docker
from acceptance.test_ci_auto_merge import code, section
from acceptance.test_ci_pull_request import block, condition, env_of, interpolate, jobs, mapping, run_script, scalar, steps

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
TOKEN, ACTOR = "the-runs-own-token", "a-person"
IMAGE = "ghcr.io/an-owner/claude-sandbox-host"  # the owner's name is An-Owner: a registry's names have no capitals
LABEL = "claude-sandbox.inputs"  # the digest's (CI-40)
RECIPE = "src/orchestration/host/host-image.Dockerfile"
SOURCE = "src/common/host/__init__.py"  # code of the image's

# docker and gh, by the name they are called under. HERE holds: registry.json {ref: image}, local.json {ref: image}, faults.json (what
# fails: a pattern of its command line, and what it says), head (the default branch's), inside.json (what an image holds, of which `export` makes its files), calls.jsonl (what was asked for, with its environment).
STAND_IN = r'''#!@PYTHON@ -I
import hashlib, json, os, re, sys
from pathlib import Path
HERE, argv = Path("@HERE@"), sys.argv[1:]
read = lambda name: json.loads((HERE / name).read_text())
write = lambda name, what: (HERE / name).write_text(json.dumps(what))
tool, line = Path(sys.argv[0]).name, " ".join(argv)
config = Path(os.environ.get("DOCKER_CONFIG") or Path.home() / ".docker") / "config.json"
signed_in = config.is_file() and "ghcr.io" in json.loads(config.read_text()).get("auths", {})
call = {"tool": tool, "argv": argv, "env": dict(os.environ), "signed_in": signed_in}
def end(status=0, says=""):
    with open(HERE / "calls.jsonl", "a") as f:
        f.write(json.dumps(call) + "\n")
    print(says, file=sys.stderr if status else sys.stdout)
    sys.exit(status)
def end_quietly():
    with open(HERE / "calls.jsonl", "a") as f:
        f.write(json.dumps(call) + "\n")
    sys.exit(0)
def tree(top):
    return {p.relative_to(top).as_posix(): ["link", os.readlink(p)] if p.is_symlink() else [oct(p.stat().st_mode & 0o777), hashlib.sha256(p.read_bytes()).hexdigest(), p.read_text(errors="replace") if p.stat().st_size < 300 else ""]
            for p in sorted(Path(top).rglob("*")) if p.is_symlink() or p.is_file()}
def options(args, flags):
    found, rest, args = {}, [], list(args)
    while args:
        a = args.pop(0)
        if a.startswith("--"):
            name, eq, value = a.partition("=")
            found.setdefault(name, []).append(value if eq else True if name in flags else args.pop(0))
        else:
            rest.append(a)
    return found, rest
for pattern, says in read("faults.json"):
    if re.search(pattern, f"{tool} {line}"):
        end(1, says)
if tool == "gh":
    if argv[:2] != ["api", "repos/An-Owner/r/git/ref/heads/main"] or os.environ.get("GH_TOKEN") != "@TOKEN@":
        end(1, f"gh: unexpected call: {line}")
    end(0, (HERE / "head").read_text())
if argv[0] == "login":
    given, [where] = options(argv[1:], {"--password-stdin"})
    call["login"] = [where, given["--username"][0], sys.stdin.read().strip()]
    if call["login"][2] != "@TOKEN@":
        end(1, "denied")
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps({"auths": {where: {}}}))
    end()
if argv[:3] == ["buildx", "imagetools", "inspect"]:
    given, [ref] = options(argv[3:], set())
    if not signed_in:
        end(1, "ERROR: unauthorized")
    if ref not in read("registry.json"):
        end(1, f"ERROR: {ref}: not found")
    assert given["--format"] == ["{{json .Image}}"], given
    end(0, json.dumps({"architecture": "amd64", "os": "linux", "config": read("registry.json")[ref]["config"]}))
if argv[0] == "build":
    given, [context] = options(argv[1:], {"--pull", "--no-cache", "--quiet"})
    pairs = lambda name: dict(v.split("=", 1) for v in given.get(name, []))
    call["build"] = {"options": given, "args": pairs("--build-arg"), "labels": pairs("--label"), "files": tree(context)}
    write("local.json", {**read("local.json"), **{ref: {"config": {"Labels": call["build"]["labels"]}, "of": call["build"]["files"].get("commit", ["", "", ""])[2].strip()} for ref in given["--tag"]}})
    end()
if argv[:2] == ["image", "inspect"]:
    end(0, json.dumps(["PATH=/opt/venv/bin:/usr/local/bin:/usr/bin"]))
if argv[0] == "create":
    call["looked"] = [ref for ref in read("local.json") if ref in argv]
    end(0, "the-container")
if argv == ["export", "the-container"]:
    import io, tarfile
    its, out = read("inside.json"), tarfile.open(fileobj=sys.stdout.buffer, mode="w|")
    def add(path, text="", mode=0o644):
        entry = tarfile.TarInfo(path.lstrip("/"))
        entry.size, entry.mode = len(text.encode()), mode
        out.addfile(entry, io.BytesIO(text.encode()))
    def folder(path):
        entry = tarfile.TarInfo(path.lstrip("/"))
        entry.type, entry.mode = tarfile.DIRTYPE, 0o755
        out.addfile(entry)
    for path in [*its["programs"].values(), *its["others"], "/usr/bin/git"]:
        add(path, "#!/bin/sh\n", 0o755)
    for name in its["npm"]:
        folder(f"/usr/lib/node_modules/{name}")
    add("/usr/lib/os-release", "ID=debian\nVERSION_CODENAME=trixie\n")
    if its["debian"]:
        add("/var/lib/dpkg/status", "".join(f"Package: {n}\nStatus: install ok installed\nSection: {of}\nVersion: {version[0] if version else '1.0-1'}\nDescription: x\n y\n\n" for n, of, *version in its["debian"]))
        add("/var/lib/dpkg/info/git.list", "/.\n/usr\n/usr/bin\n/usr/bin/git\n")
    if its.get("alpine"):
        add("/lib/apk/db/installed", "".join(f"C:x\nP:{n}\nV:1\nL:{of}\nF:usr/bin\nR:git\na:0:0:755\n\n" for n, of in its["alpine"].items()))
    for n, of in its["python"].items():
        add(f"/opt/venv/lib/python3.13/site-packages/{n}-1.dist-info/METADATA", f"Metadata-Version: 2.4\nName: {n}\n" + (f"License-Expression: {of}\n" if of else "") + "\nLicense: a word of its description\n")
    if its["pages"]:
        add("/opt/claude-sandbox/web/dist/index.html")
    out.close()
    sys.stdout.flush()
    end_quietly()
if argv[0] == "rm":
    end()
if argv[0] == "tag":
    write("local.json", {**read("local.json"), argv[2]: read("local.json")[argv[1]]})
    end()
if argv[0] == "push":
    given, [ref] = options(argv[1:], {"--quiet"})
    if not signed_in:
        end(1, "denied")
    if ref not in read("local.json"):
        end(1, f"An image does not exist locally with the tag: {ref}")
    write("registry.json", {**read("registry.json"), ref: read("local.json")[ref]})
    end()
end(1, f"{tool}: unexpected call: {line}")
'''


# What the job's look into the image finds in one that may be passed on; a package of Debian's may have its version as a third (.github/image_contents.py).
CLEAN = {"programs": {}, "npm": [], "debian": [["git", "vcs"], ["libc6", "libs"]], "python": {"fastapi": "MIT", "cryptography": "Apache-2.0 OR BSD-3-Clause"}, "others": ["/usr/sbin/policy-rc.d"], "pages": False}  # and /usr/bin/git, a program that its package has brought


# --- the workflow -----------------------------------------------------------------------------------------------------

def permissions(lines) -> dict | str | None:
    """What a workflow's or a job's `permissions:` gives; None where it has none, the text of one in a line."""
    keys = mapping(lines)
    if "permissions" not in keys:
        return None
    given = section(lines, "permissions")
    return {k: scalar(given, i).split("#")[0].strip() for k, i in mapping(given).items()} or scalar(lines, keys["permissions"]).split("#")[0].strip()


def every_job() -> list:
    """(workflow's name, job's key, the job's lines under its key) of each job there is."""
    return [(file.name, key, code(job).splitlines()[1:]) for file in sorted(WORKFLOWS.glob("*.y*ml")) for key, job in jobs(code(file.read_text())).items()]


def pushing_job() -> SimpleNamespace:
    """The job that pushes the image: the one whose permissions let it write packages."""
    found = [(name, key, lines) for name, key, lines in every_job() if isinstance(p := permissions(lines), dict) and p.get("packages") == "write"]
    assert len(found) == 1, f"CI-32, CI-38: the jobs that may write packages: {[(name, key) for name, key, _ in found]}, not the one that pushes the host image"
    name, key, lines = found[0]
    keys, text = mapping(lines), code((WORKFLOWS / name).read_text())
    return SimpleNamespace(workflow=name, key=key, lines=lines, text=text, keys=keys, condition=scalar(lines, keys["if"]) if "if" in keys else "",
                           needs=re.findall(r"[\w-]+", scalar(lines, keys["needs"]) or " ".join(section(lines, "needs"))) if "needs" in keys else [])


def event(name="push", ref="refs/heads/main", **more) -> dict:
    kind, short = ("tag", ref.removeprefix("refs/tags/")) if ref.startswith("refs/tags/") else ("branch", ref.removeprefix("refs/heads/"))
    return {"event_name": name, "ref": ref, "ref_name": short, "ref_type": kind, "repository": "An-Owner/r", "repository_owner": "An-Owner", "actor": ACTOR,
            "token": TOKEN, "event": {"repository": {"default_branch": "main"}}, **more}


def starts(github=None, results=None, cancelled=False) -> bool:
    """Whether the job runs, for this event and the results of the run's other jobs (each `success` where not named)."""
    job = pushing_job()
    needs = {key: {"result": (results or {}).get(key, "success"), "outputs": {}} for key in job.needs}
    if not re.search(r"\b(cancelled|always|failure|success)\(\)", job.condition) and any(n["result"] != "success" for n in needs.values()):
        return False  # GitHub's own condition, where the job's names no status
    return condition(job.condition or "true", {"github": github or event(), "needs": needs, "cancelled": cancelled, "matrix": {}, "env": {}, "steps": {}})


# --- a run of the job ---------------------------------------------------------------------------------------------------

def git(root, *args) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITHUB_"))}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args], cwd=root, check=True, capture_output=True, text=True,
                          env={**env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}).stdout.strip()


@pytest.fixture(scope="session")
def template(tmp_path_factory) -> Path:
    """This repository's code as one commit."""
    root = tmp_path_factory.mktemp("host-image") / "template"
    files = subprocess.run(["git", "ls-files", "-coz", "--exclude-standard", "--", ":!lab", ":!research", ":!spec", ":!tests"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    for file in filter(None, files.split("\0")):
        if os.path.lexists(ROOT / file):
            (root / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / file, root / file, follow_symlinks=False)
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root


class Registry:
    """The repository (`.root`, checked out at the default branch's head), the registry (`.images`, {ref: its image}) and what was asked of docker and gh."""

    def __init__(self, tmp_path, template):
        self.root, self.here, self.bin = tmp_path / "checkout", tmp_path / "stand-ins", tmp_path / "bin"
        git(tmp_path, "clone", "-q", str(template), str(self.root))
        self.here.mkdir()
        self.bin.mkdir()
        (tmp_path / "home").mkdir()
        self.home = tmp_path / "home"
        for name in ("docker", "gh"):
            (self.bin / name).write_text(STAND_IN.replace("@PYTHON@", sys.executable).replace("@HERE@", str(self.here)).replace("@TOKEN@", TOKEN))
            (self.bin / name).chmod(0o755)
        for name, what in (("registry.json", {}), ("local.json", {}), ("faults.json", []), ("inside.json", CLEAN)):
            (self.here / name).write_text(json.dumps(what))
        self.head_is(self.commit)

    @property
    def commit(self) -> str:
        return git(self.root, "rev-parse", "HEAD")

    def head_is(self, sha) -> None:
        (self.here / "head").write_text(sha)

    def push(self, change=lambda root: None) -> str:
        """A commit that makes this change, the default branch's head from now on."""
        change(self.root)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "a change")
        self.head_is(self.commit)
        return self.commit

    @property
    def images(self) -> dict:
        return json.loads((self.here / "registry.json").read_text())

    @images.setter
    def images(self, what) -> None:
        (self.here / "registry.json").write_text(json.dumps(what))

    def holds(self, **what) -> None:
        """The image that is built next holds this besides, or in place of, what CLEAN has."""
        (self.here / "inside.json").write_text(json.dumps({**CLEAN, **what}))

    def fails(self, *faults) -> None:
        (self.here / "faults.json").write_text(json.dumps(faults))

    def run(self, image: str = "claude-sandbox-host", **env) -> SimpleNamespace:
        """The job's steps as it runs them for that one of its images (CI-46), for a push of the commit checked out: whether one failed, what they said, and the calls."""
        job, github = pushing_job(), event(sha=self.commit)
        (self.here / "calls.jsonl").write_text("")
        context = {"github": github, "needs": {}, "matrix": {"image": image}, "env": {}, "steps": {}, "secrets": {"GITHUB_TOKEN": TOKEN}}
        said, failed = "", False
        for step in steps("\n".join(job.lines)):
            keys = mapping(step)
            assert "if" not in keys and "continue-on-error" not in keys, step  # none of a step's own: one that fails ends the job
            if "uses" in keys:
                assert scalar(step, keys["uses"]).startswith("actions/checkout@"), f"an action the job does not need: {step}"
                continue
            given = {"LANG": "C.UTF-8"}  # a runner's, nothing of whoever runs this test
            given.update(HOME=str(self.home), PATH=f"{self.bin}:{os.environ['PATH']}", GITHUB_ACTIONS="true", GITHUB_EVENT_NAME="push", GITHUB_SHA=self.commit, GITHUB_REF="refs/heads/main",
                         GITHUB_REF_NAME="main", GITHUB_REPOSITORY="An-Owner/r", GITHUB_REPOSITORY_OWNER="An-Owner", GITHUB_ACTOR=ACTOR, **env)
            given.update({k: v for lines in (job.text.splitlines(), job.lines, step) for k, v in env_of(lines, context).items()})
            done = subprocess.run(["bash", "-e", "-c", interpolate(run_script(step), context)], cwd=self.root, env=given, capture_output=True, text=True)
            said += done.stdout + done.stderr
            if done.returncode:
                failed = True
                break
        calls = [json.loads(line) for line in (self.here / "calls.jsonl").read_text().splitlines()]
        assert "unexpected call" not in said, said
        return SimpleNamespace(failed=failed, said=said, calls=calls, builds=[c["build"] for c in calls if "build" in c],
                               pushed=[c["argv"][-1] for c in calls if c["argv"][0] == "push"])

    def runs(self, image: str = "claude-sandbox-host") -> SimpleNamespace:
        done = self.run(image)
        assert not done.failed, done.said
        return done


@pytest.fixture
def registry(tmp_path, template):
    return Registry(tmp_path, template)


def append(file, text="\n# a change\n"):
    return lambda root: (root / file).write_text((root / file).read_text() + text)


def anew(file):
    """A change of a file, or a file more."""
    def change(root):
        (root / file).parent.mkdir(parents=True, exist_ok=True)
        with (root / file).open("a") as out:
            out.write("\nIt is said here.\n")
    return change


# CMP-13: what lies with a component and is no part of what runs, of each kind that an image has code of.
OF_ITS_COMPONENTS = [anew(f"{c}/{file}") for c in ("src/orchestration", "src/services/sandbox", "src/interfaces/driver", *(min(d.parent for d in (ROOT / kind).glob(f"*/{kind[:-1]}.json")).relative_to(ROOT).as_posix()
                     for kind in ("plugins", "agents", "drivers"))) for file in ("spec/REQUIREMENTS.md", "spec/models/its/its.smt2", "README.md", "tests/unit/test_its.py")]


def digest(registry, ref) -> str:
    return registry.images[f"{IMAGE}:{ref}"]["config"]["Labels"][LABEL]


# --- what is built and pushed -------------------------------------------------------------------------------------------

# What install.sh asks the runtime port to build (STK-05): the program it runs, the port's stand-in noting the build.
INSTALL = """if True:
    import hashlib, json, sys, types
    from pathlib import Path
    sys.path.insert(0, "src")
    from orchestration.host import stack
    class Port:
        def ask(self, op, args):
            return []
        def attached(self, op, args):
            top = Path(args["context"])
            files = {p.relative_to(top).as_posix(): "link" if p.is_symlink() else [oct(p.stat().st_mode & 0o777), hashlib.sha256(p.read_bytes()).hexdigest()] for p in top.rglob("*") if p.is_symlink() or p.is_file()}
            print("BUILT", json.dumps({"files": files, "args": args["args"], "labels": args["labels"]}))
            return 0
    stack.runtime = types.SimpleNamespace(Runtime=Port)
    stack.build(Path("."))
"""


def test_CI_32_the_image_is_built_from_the_pushed_commit_as_install_sh_builds_it_and_pushed_under_the_commit(registry):
    """CI-32: install.sh's recipe, files and build args, but a user `sandbox` of uid and gid 1000 and no certificate authorities; for linux/amd64; the image names its commit."""
    done = registry.runs()
    [built] = done.builds
    assert f"{IMAGE}:{registry.commit}" in registry.images, f"CI-32: in the registry are {list(registry.images)}\n{done.said}"
    assert registry.images[f"{IMAGE}:{registry.commit}"]["of"] == registry.commit, "CI-32: the image names another commit as the one it was built from"
    assert built["options"]["--platform"] == ["linux/amd64"], built["options"]
    said = subprocess.run([sys.executable, "-I", "-c", INSTALL], cwd=registry.root, capture_output=True, text=True, check=True).stdout
    [installs] = [json.loads(line.removeprefix("BUILT ")) for line in said.splitlines() if line.startswith("BUILT ")]
    files = {path: "link" if its[0] == "link" else its[:2] for path, its in built["files"].items()}
    assert files.pop("certificates/host.crt")[1] == hashlib.sha256(b"").hexdigest(), "CI-32: the image has certificate authorities of the runner's"
    installs["files"].pop("certificates/host.crt")
    assert files == installs["files"], f"CI-32: other files than install.sh's: {sorted(p for p in {*files, *installs['files']} if files.get(p) != installs['files'].get(p))[:10]}"
    user = {"USER_NAME": "sandbox", "USER_UID": "1000", "USER_GID": "1000", "USER_HOME": "/home/sandbox"}
    assert built["args"] == {**installs["args"], **user}, "CI-32: other build args than install.sh's"
    assert set(built["labels"]) == set(installs["labels"]), built["labels"]


def test_CI_33_the_tag_main_moves_to_the_image_of_the_branchs_head(registry):
    registry.runs()
    first = registry.commit
    assert registry.images[f"{IMAGE}:main"]["of"] == first, "CI-33"
    second = registry.push(append(SOURCE))
    registry.runs()
    assert {ref: its["of"] for ref, its in registry.images.items()} == {f"{IMAGE}:{first}": first, f"{IMAGE}:{second}": second, f"{IMAGE}:main": second}, "CI-33"


def test_CI_33_the_tag_main_stays_where_the_branch_has_moved_on(registry):
    registry.runs()
    first, second = registry.commit, registry.push(append(SOURCE))
    registry.head_is("f" * 40)
    done = registry.runs()
    assert registry.images[f"{IMAGE}:{second}"]["of"] == second, done.said
    assert registry.images[f"{IMAGE}:main"]["of"] == first, "CI-33: the tag main is on the image of a commit that is not the branch's head any more"


# --- only where what it is built from has changed -------------------------------------------------------------------------

def test_CI_40_CI_41_nothing_is_built_or_pushed_for_a_commit_that_changes_nothing_the_image_is_built_from(registry):
    """CI-40: the digest is the same for two commits that differ in the commit alone, in a file at the root, in a test, or in a component's requirements or README (CMP-13); CI-41: then nothing is built, pushed or moved."""
    registry.runs()
    before = registry.images
    assert re.fullmatch(r"[0-9a-f]{64}", digest(registry, "main")), "CI-40"
    for change in (lambda root: None, append("README.md"), append("src/orchestration/tests/unit/test_stack.py"), *OF_ITS_COMPONENTS):
        registry.push(change)
        done = registry.runs()
        assert not done.builds and not done.pushed and registry.images == before, f"CI-41: {done.said}"


def a_package(root):
    """A Debian package more that a manifest names: the recipe's build arg."""
    file = root / "plugins/ca-certs/plugin.json"
    manifest = json.loads(file.read_text())
    file.write_text(json.dumps({**manifest, "hostPackages": [*manifest.get("hostPackages", []), "tree"]}))


@pytest.mark.parametrize("change", [append(SOURCE), lambda root: (root / SOURCE).chmod(0o755), lambda root: (root / SOURCE).with_name("another.py").write_text(""), append(RECIPE), append("uv.lock"), a_package],
                         ids=["a file's content", "a file's mode", "a file more", "the recipe", "the Python environment", "a build arg"])
def test_CI_40_CI_41_the_digest_is_another_and_the_image_built_for_each_change_of_what_it_is_built_from(registry, change):
    registry.runs()
    was = digest(registry, "main")
    commit = registry.push(change)
    done = registry.runs()
    assert len(done.builds) == 1 and registry.images[f"{IMAGE}:main"]["of"] == commit, f"CI-41: {done.said}"
    assert digest(registry, "main") != was, "CI-40"
    assert change is not a_package or "tree" in done.builds[0]["args"]["HOST_PACKAGES"].split()


def test_CI_41_a_change_whose_image_was_never_pushed_is_built_with_a_later_push_that_changes_none_of_it(registry):
    """CI-41: against the image the tag main names, whichever files the push itself changes: that of the push between failed."""
    registry.runs()
    registry.push(append(SOURCE))
    commit = registry.push(append("README.md"))
    done = registry.runs()
    assert len(done.builds) == 1 and registry.images[f"{IMAGE}:main"]["of"] == commit, done.said


@pytest.mark.parametrize("why", ["there is no tag main", "its image has no such label", "its image has no label", "the registry refuses", "the registry does not answer", "it is not signed in to"])
def test_CI_42_where_the_label_cannot_be_read_the_image_is_built_and_pushed(registry, why):
    """CI-42: the first run of all among them, whose package is not there."""
    registry.runs()
    images = registry.images
    if why == "there is no tag main":
        del images[f"{IMAGE}:main"]
    elif why in ("its image has no such label", "its image has no label"):
        images[f"{IMAGE}:main"]["config"]["Labels"] = {"another": "x"} if "such" in why else None
    elif why == "it is not signed in to":
        registry.fails(["docker login", "Error: 503"])
    else:
        registry.fails(["imagetools inspect", {"the registry refuses": "ERROR: 403 Forbidden", "the registry does not answer": "ERROR: dial tcp: i/o timeout"}[why]])
    registry.images = {ref: its for ref, its in images.items() if ref != f"{IMAGE}:{registry.commit}"}
    done = registry.run()
    assert len(done.builds) == 1, f"CI-42: {done.said}"
    if why == "it is not signed in to":  # nor is it to push: CI-35
        assert done.failed and registry.images[f"{IMAGE}:main"] == images[f"{IMAGE}:main"], done.said
    else:
        assert not done.failed and {f"{IMAGE}:{registry.commit}", f"{IMAGE}:main"} == set(registry.images), f"CI-42: {done.said}"


# --- what may not be passed on (CI-43, STK-33) -----------------------------------------------------------------------------

def licence(file, name, value):
    """The lock file's entry of that package under another licence: None, under none."""
    def change(root):
        lock = json.loads((root / file).read_text())
        entry = lock["packages"][f"node_modules/{name}"]
        assert not entry.get("dev"), "the check itself: the pages do not have it"
        entry.pop("license", None)
        entry.update({"license": value} if value else {})
        (root / file).write_text(json.dumps(lock))
    return change


def a_new_agent(root):
    (root / "agents/another").mkdir()
    (root / "agents/another/agent.json").write_text(json.dumps({"name": "another", "npmPackage": "@another/cli", "signedIn": ["anothers-cli", "status"]}))


# The last two are of an image that has web pages, which today's has not: the look then goes by the pages' lock files.
# {what: (what a look finds besides, a change of the checkout's, what the check names)}
FORBIDDEN = {"an agent's program on the PATH": ({"programs": {"claude": "/usr/local/bin/claude"}}, None, "claude"), "an agent's npm package": ({"npm": ["react", "@anthropic-ai/claude-code"]}, None, "@anthropic-ai/claude-code"),
             "another agent's, whose manifest is new": ({"npm": ["@another/cli"]}, a_new_agent, "@another/cli"),
             "a Debian package of non-free": ({"debian": [["git", "vcs"], ["unrar", "non-free/utils"]]}, None, "unrar"), "one of contrib": ({"debian": [["ttf-x", "contrib/fonts"]]}, None, "ttf-x"), "one of non-free-firmware": ({"debian": [["fw", "non-free-firmware/kernel"]]}, None, "fw"),
             "a Python package under another licence": ({"python": {"fastapi": "MIT", "closed": "Proprietary"}}, None, "closed"), "one under none": ({"python": {"bare": ""}}, None, "bare"), "one of whose two licences one is not in the list": ({"python": {"both": "MIT AND SSPL-1.0"}}, None, "both"),
             "a program that nobody has listed": ({"others": ["/usr/sbin/policy-rc.d", "/usr/local/bin/stranger"]}, None, "/usr/local/bin/stranger"),
             "a package of the pages under another licence": ({"pages": True}, licence("web/package-lock.json", "react", "UNLICENSED"), "react"), "a plugin's package of the pages under none": ({"pages": True}, licence("plugins/mermaid/web/package-lock.json", "mermaid", None), "mermaid")}


@pytest.mark.parametrize("what", FORBIDDEN)
def test_CI_43_STK_33_an_image_that_holds_what_may_not_be_passed_on_is_not_pushed(registry, what):
    """CI-43: the built image is looked at before anything is pushed: the job fails, naming what it found; no image is pushed, and the tag main is on the one of before."""
    registry.runs()
    before = registry.images
    inside, change, named = FORBIDDEN[what]
    registry.push(append(SOURCE))
    registry.push(change or (lambda root: None))
    registry.holds(**inside)
    done = registry.run()
    assert done.failed and len(done.builds) == 1, f"CI-43: the check does not fail: {done.said}"
    assert not done.pushed and registry.images == before, f"CI-43: pushed all the same: {done.pushed}"
    assert re.search(rf"(?<![\w/@-]){re.escape(named)}(?![\w/-])", done.said.split("Error")[0] if "Traceback" in done.said else done.said) and "Traceback" not in done.said, f"CI-43: {named} is not named: {done.said}"


def test_CI_43_every_thing_found_is_named_at_once_and_what_is_allowed_is_not(registry):
    """CI-43 ("naming each thing it found"): several things that may not be passed on: each is named; no package that may be is; a licence that lets one choose counts where one of the two is in the list."""
    registry.holds(npm=["@anthropic-ai/claude-code"], debian=[["git", "vcs"], ["unrar", "non-free/utils"]], python={"closed": "Proprietary", "fastapi": "MIT", "either": "GPL-3.0-only OR MIT"})
    done = registry.run()
    assert done.failed and not done.pushed and all(name in done.said for name in ("@anthropic-ai/claude-code", "unrar", "closed")), f"CI-43: {done.said}"
    assert not re.search(r"\b(fastapi|either|git)\b,? (of|under)", done.said), f"CI-43: {done.said}"


def test_CI_43_the_image_looked_at_is_the_one_that_is_pushed(registry):
    """CI-43: the look is into the very image the job has built, after the build and before the first push."""
    done = registry.runs()
    order = [(c["argv"][0], c.get("looked")) for c in done.calls if c["argv"][0] in ("build", "create", "push")]
    assert [o[0] for o in order] == ["build", "create", "push", "push"] and order[1][1] == [f"{IMAGE}:{registry.commit}"], f"CI-43: {order}"


# --- every unit test before an image is pushed (CI-44) -----------------------------------------------------------------------

def changes() -> SimpleNamespace:
    """The job that says which tests a push runs: its step for the image, its outputs' expressions."""
    lines = jobs(code((WORKFLOWS / pushing_job().workflow).read_text()))["changes"].splitlines()[1:]
    found = [step for step in steps("\n".join(lines)) if "host_image.py" in run_script(step)]
    assert len(found) == 1, f"CI-44: the steps of the job `changes` that ask about the host image: {len(found)}"
    out = block(lines, next(i for i, line in enumerate(lines) if line.strip() == "outputs:"))
    return SimpleNamespace(lines=lines, step=found[0], keys=mapping(found[0]), outputs={key: scalar(out, i) for key, i in mapping(out).items()})


def units_of_a_push(registry, github=None, pushed="src/broker/tests/unit") -> SimpleNamespace:
    """The unit folders that the job `changes` hands on for a push of the commit checked out that by itself runs `pushed`; `.calls` what its step asked docker for, `.failed` whether it failed."""
    its, github = changes(), github or event(sha=registry.commit)
    context = {"github": github, "needs": {}, "matrix": {}, "env": {}, "steps": {"push": {"outputs": {"unit": pushed, "vitest": ""}}}, "secrets": {"GITHUB_TOKEN": TOKEN}}
    assert condition(scalar(its.step, its.keys["if"]), context) is (github["event_name"] == "push" and github["ref"] == "refs/heads/main"), f"CI-44: the step's condition, for {github['event_name']} {github['ref']}"
    (registry.here / "calls.jsonl").write_text("")
    done, output = None, registry.here / "output"
    output.write_text("")
    if condition(scalar(its.step, its.keys["if"]), context):
        env = {"LANG": "C.UTF-8", "HOME": str(registry.home), "PATH": f"{registry.bin}:{os.environ['PATH']}", "GITHUB_ACTIONS": "true", "GITHUB_SHA": registry.commit, "GITHUB_REF_NAME": "main", "GITHUB_REPOSITORY": "An-Owner/r",
               "GITHUB_REPOSITORY_OWNER": "An-Owner", "GITHUB_ACTOR": ACTOR, "GITHUB_OUTPUT": str(output), **env_of(its.step, context)}
        done = subprocess.run(["bash", "-eo", "pipefail", "-c", interpolate(run_script(its.step), context)], cwd=registry.root, env=env, capture_output=True, text=True)
    context["steps"][scalar(its.step, its.keys["id"])] = {"outputs": dict(line.split("=", 1) for line in output.read_text().splitlines() if "=" in line)}
    return SimpleNamespace(unit=interpolate(its.outputs["unit"], context).split(), vitest=interpolate(its.outputs["vitest"], context).split(), failed=done is not None and done.returncode != 0, said=done.stdout + done.stderr if done else "",
                           calls=[json.loads(line) for line in (registry.here / "calls.jsonl").read_text().splitlines()])


def every_unit_folder(registry) -> tuple:
    said = dict(line.split("=", 1) for line in subprocess.run([sys.executable, "-I", ".github/ci.py", "units"], cwd=registry.root, capture_output=True, text=True, check=True).stdout.splitlines())
    return said["unit"].split(), said["vitest"].split()


@pytest.fixture
def pushed(registry):
    """The repository with the tests across components too, its images in the registry (that of the web server where the checkout has one: test_ci_web_image.py says where it has none)."""
    def tests(root):
        (root / "tests/unit").mkdir(parents=True)
        (root / "tests/unit/test_architecture.py").write_text("def test_it():\n    pass\n")
    registry.push(tests)
    registry.runs()
    registry.run("claude-sandbox-web-server")
    return registry


def test_CI_44_a_push_whose_image_is_another_runs_every_unit_test(pushed):
    """CI-44: what the image is built from is another than that of the image the tag main names, by an earlier push whose own run pushed none, and this push changes a document alone: every component's unit tests run, the pages' and those across components among them; nothing is built or pushed for the question."""
    pushed.push(append(SOURCE))
    pushed.push(append("README.md"))
    done = units_of_a_push(pushed, pushed="tests/unit")
    units, vitest = every_unit_folder(pushed)
    assert {"tests/unit", "src/broker/tests/unit", "src/services/interface/tests/unit"} <= set(units) and all(any(u.startswith(kind) for u in units) for kind in ("plugins/", "agents/", "drivers/")) and vitest, f"the check itself: {units}, {vitest}"
    assert not done.failed and (done.unit, done.vitest) == (units, vitest), f"CI-44: the unit tests run are {done.unit}, {done.vitest}\n{done.said}"
    assert not [c["argv"] for c in done.calls if c["argv"][0] in ("build", "push", "tag", "create", "run")], "CI-44, CI-34: something is built or pushed before the tests"


def test_CI_44_CI_08_a_push_whose_image_is_the_same_runs_those_of_what_it_changes(pushed):
    """CI-08, CI-44: the image of the tag main is of the same digest: the push runs what it runs by itself."""
    pushed.push(append("README.md"))
    done = units_of_a_push(pushed)
    assert not done.failed and done.unit == ["src/broker/tests/unit"] and done.vitest == [], f"CI-08: {done.unit}, {done.vitest}\n{done.said}"


@pytest.mark.parametrize("why", ["there is no tag main", "the registry refuses", "it is not signed in to"])
def test_CI_44_CI_42_where_the_label_cannot_be_read_every_unit_test_runs(pushed, why):
    """CI-44, CI-42."""
    if why == "there is no tag main":
        pushed.images = {}
    else:
        pushed.fails({"the registry refuses": ["imagetools inspect", "ERROR: 403 Forbidden"], "it is not signed in to": ["docker login", "Error: 503"]}[why])
    done = units_of_a_push(pushed)
    assert not done.failed and (done.unit, done.vitest) == every_unit_folder(pushed), f"CI-44: {done.unit}\n{done.said}"


@pytest.mark.parametrize("github", [event("push", "refs/heads/feature"), event("pull_request", "refs/pull/1/merge"), event("push", "refs/tags/main")], ids=lambda g: f"{g['event_name']} {g['ref']}")
def test_CI_44_no_other_event_asks_the_registry(pushed, github):
    """CI-44 ("when the default branch is pushed to"), CI-36: another branch's push, a pull request's and a tag's run what they run by themselves; the registry is not asked."""
    pushed.push(append(SOURCE))
    done = units_of_a_push(pushed, {**github, "sha": pushed.commit})
    assert done.unit == ["src/broker/tests/unit"] and done.calls == [], f"CI-44: {done.unit}, {done.calls}"


def test_CI_44_CI_38_the_question_is_asked_with_a_token_that_only_reads(pushed):
    """CI-38, CI-44: the job that asks may read packages and write nothing; the token is on no command line and in no step but the one that asks; and the image waits for the unit tests (CI-34), which that job hands on."""
    given = permissions(changes().lines)
    assert isinstance(given, dict) and given.get("packages") == "read" and set(given.values()) == {"read"}, f"CI-38: {given}"
    pushed.push(append(SOURCE))
    assert not [c["argv"] for c in units_of_a_push(pushed).calls if TOKEN in " ".join(c["argv"])]
    assert {"changes", "unit"} <= set(pushing_job().needs)


# --- when --------------------------------------------------------------------------------------------------------------

def test_CI_34_nothing_is_pushed_unless_every_other_job_of_the_run_has_succeeded_or_was_skipped():
    """CI-34: the tests, the lint, trace and model checks are the other jobs of the run the push starts: the pushing job waits for each, and runs for no one's failure or cancellation (a job past its time is cancelled)."""
    job = pushing_job()
    others = set(jobs(job.text)) - {job.key}
    assert {"unit", "tests", "web", "installers", "image", "lint", "trace", "architecture", "spec", "changes"} <= others, f"CI-34: the tests and checks run in no job beside it: {others}"
    assert set(job.needs) == others, f"CI-34: it does not wait for {others - set(job.needs)}"
    assert starts() and starts(results={key: "skipped" for key in ("unit", "tests", "web", "installers", "image", "spec")}), "CI-34: a job with nothing to test keeps the image back"
    for key in others:
        for result in ("failure", "cancelled"):
            assert not starts(results={key: result}), f"CI-34: the image is pushed though {key} ended as {result}"
    assert not starts(cancelled=True), "CI-19: it runs in a cancelled run"
    soft = [f"{name}: {key}" for name, key, lines in every_job() if name == job.workflow and any("continue-on-error" in line for line in lines)]
    assert not soft, f"CI-34: a failure of these does not show: {soft}"


@pytest.mark.parametrize("fault", ["docker build", "docker push .*:[0-9a-f]{40}$", "docker push .*:main$", "docker tag", "^gh "],
                         ids=["the build", "the push", "the move of the tag", "the tag", "the question for the branch's head"])
def test_CI_35_a_build_a_push_or_a_move_that_fails_fails_the_run_and_leaves_the_tag_main(registry, fault):
    registry.runs()
    first, _ = registry.commit, registry.push(append(SOURCE))
    registry.fails([fault, "it went wrong"])
    done = registry.run()
    assert done.failed, f"CI-35: the job passed: {done.said}"
    assert registry.images[f"{IMAGE}:main"]["of"] == first, "CI-35"
    if fault == "docker build":
        assert not done.pushed, f"CI-35: pushed after a build that failed: {done.pushed}"


@pytest.mark.parametrize("github", [
    event("pull_request", "refs/pull/1/merge"), event("pull_request", "refs/heads/main"), event("pull_request_target"), event("push", "refs/heads/feature"), event("push", "refs/heads/main/x"),
    event("push", "refs/tags/main"), event("workflow_dispatch"), event("schedule"), event("workflow_run"), event("merge_group"),
], ids=lambda g: f"{g['event_name']} {g['ref']}")
def test_CI_36_only_a_push_to_the_default_branch_builds_pushes_or_moves_anything(github):
    assert starts(), "CI-32: a push to the default branch does not start it"
    assert not starts(github), "CI-36"


def test_CI_36_CI_37_nothing_else_in_ci_pushes_an_image(registry):
    """CI-36, CI-37: no other job names a registry or pushes; and the job itself pushes the host image alone where it is that one's turn (the web server's: test_ci_web_image.py)."""
    job = pushing_job()
    pushes = re.compile(r"docker push|push:\s*true|--push|imagetools create|ghcr\.io|docker/login-action|docker login|type=registry")
    found = [f"{name}: {key}: {line.strip()}" for name, key, lines in every_job() if (name, key) != (job.workflow, job.key) for line in lines if pushes.search(line)]
    assert not found, f"CI-36, CI-37: {found}"
    assert set(registry.runs().pushed) == {f"{IMAGE}:{registry.commit}", f"{IMAGE}:main"}, "CI-37"


# --- what it holds --------------------------------------------------------------------------------------------------------

def test_CI_38_no_other_job_may_write_packages_and_the_pushing_one_has_the_runs_own_token_alone(registry):
    """CI-38. A workflow without `permissions:` would have the repository's default ones, whatever these are."""
    job = pushing_job()  # the only job that says so
    for file in sorted(WORKFLOWS.glob("*.y*ml")):
        given = permissions(code(file.read_text()).splitlines())
        assert given == "{}" or isinstance(given, dict) and given.get("packages", "none") != "write", f"CI-38: {file.name}'s jobs have the permissions {given}"
    assert not [(name, key) for name, key, lines in every_job() if permissions(lines) == "write-all"], "CI-38"
    assert permissions(job.lines) == {"contents": "read", "packages": "write"}
    assert "environment" not in job.keys and not re.search(r"\bsecrets\b", "\n".join([*job.lines, *section(job.text.splitlines(), "env")])), "CI-38: the job is handed a secret"
    for step in steps("\n".join(job.lines)):
        if "uses" in mapping(step):
            assert re.search(r"persist-credentials:\s*false\b", "\n".join(step)), "the checkout leaves the token in the repository's configuration"
    logins = [c["login"] for c in registry.runs().calls if "login" in c]
    assert logins and all(login == ["ghcr.io", ACTOR, TOKEN] for login in logins), "CI-38: the registry is signed in to otherwise than with the run's own token"


def test_CI_39_the_build_is_handed_no_token(registry):
    """CI-39: not in its command line, its environment, its context or its labels, nor a registry that its docker is signed in to; and no command line of the job's shows it."""
    done = registry.runs()
    [call] = [c for c in done.calls if "build" in c]
    assert TOKEN not in json.dumps(call), "CI-39: the build is handed the run's token"
    assert not [k for k in call["env"] if re.search("TOKEN|SECRET|PASSWORD", k)] and not call["signed_in"], "CI-39"
    assert not {"--secret", "--ssh"} & set(call["build"]["options"]), "CI-39"
    assert not [c["argv"] for c in done.calls if TOKEN in " ".join(c["argv"])] and TOKEN not in done.said
    assert not (registry.home / ".docker").exists(), "the token is left on the runner"


# --- a real one ----------------------------------------------------------------------------------------------------------

HTPASSWD = "a-person:$2y$05$Y2rrOzBbThAIUcxK7JfbvejKEn5NH7OC473jv2ucIDfZXBaib68lC"  # TOKEN's


class Real(Registry):
    """A registry on this machine that asks for ACTOR's TOKEN; the job's docker is this machine's, to which that registry is ghcr.io."""

    def __init__(self, tmp_path, template):
        super().__init__(tmp_path, template)
        (tmp_path / "htpasswd").write_text(HTPASSWD)
        self.id = real_docker.docker("run", "--detach", "--publish", "127.0.0.1::5000", "--volume", f"{tmp_path / 'htpasswd'}:/htpasswd:ro", "--env", "REGISTRY_AUTH=htpasswd", "--env", "REGISTRY_AUTH_HTPASSWD_REALM=test",
                                     "--env", "REGISTRY_AUTH_HTPASSWD_PATH=/htpasswd", "registry:2").strip()
        self.at = real_docker.docker("port", self.id, "5000/tcp").split()[0]
        (self.bin / "docker").write_text(f'''#!/bin/sh
echo "$1" >>'{self.here}/asked'
for a do
  shift
  case "$a" in ghcr.io) a={self.at} ;; ghcr.io/*) a="{self.at}/${{a#ghcr.io/}}" ;; esac
  set -- "$@" "$a"
done
exec '{shutil.which("docker")}' "$@"
''')
        end = time.monotonic() + 60
        while True:
            try:
                self.ask("/v2/")
                break
            except OSError:
                assert time.monotonic() < end, "the test's registry does not answer"
                time.sleep(0.2)

    def ask(self, path):
        manifests = "application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json"
        basic = base64.b64encode(f"{ACTOR}:{TOKEN}".encode()).decode()
        with urllib.request.urlopen(urllib.request.Request(f"http://{self.at}{path}", headers={"Authorization": f"Basic {basic}", "Accept": manifests}), timeout=30) as answer:
            return answer.headers.get("Docker-Content-Digest"), json.loads(answer.read() or b"null")

    def tags(self, image: str = "claude-sandbox-host") -> dict:
        """Each tag of the image's, and its manifest's digest."""
        return {tag: self.ask(f"/v2/an-owner/{image}/manifests/{tag}")[0] for tag in self.ask(f"/v2/an-owner/{image}/tags/list")[1]["tags"]}

    def asked(self) -> list:
        file = self.here / "asked"
        said = file.read_text().split() if file.is_file() else []
        file.unlink(missing_ok=True)
        return said

    def close(self):
        real_docker.docker("rm", "--force", "--volumes", self.id)
        images = [ref for image in ("claude-sandbox-host", "claude-sandbox-web-server") for ref in real_docker.docker("images", "--format", "{{.Repository}}:{{.Tag}}", f"{self.at}/an-owner/{image}").split()]
        if images:
            real_docker.docker("rmi", "--force", *images, check=False)


PLANTED = r"""
RUN printf '#!/bin/sh\n' >/usr/local/bin/claude && cp /usr/bin/true /usr/local/bin/stranger && chmod 755 /usr/local/bin/claude \
 && mkdir -p /usr/lib/node_modules/@github/copilot /opt/venv/lib/python3.13/site-packages/closed-1.0.dist-info /tmp/d/DEBIAN \
 && printf 'Metadata-Version: 2.1\nName: closed\nVersion: 1.0\nLicense: Proprietary\n' >/opt/venv/lib/python3.13/site-packages/closed-1.0.dist-info/METADATA \
 && printf 'Package: planted\nVersion: 1\nArchitecture: all\nSection: non-free/misc\nMaintainer: x <x@x>\nDescription: x\n' >/tmp/d/DEBIAN/control && dpkg-deb --build /tmp/d /tmp/d.deb >/dev/null && dpkg --install /tmp/d.deb >/dev/null && rm -r /tmp/d /tmp/d.deb
"""


def test_CI_43_STK_33_on_a_real_image_each_thing_that_is_planted_is_found_and_nothing_else(tmp_path, template):
    """CI-43, STK-33: this checkout's recipe with one layer more, which plants an agent's program, an agent's npm package, a Debian package of non-free, a Python package under a licence that is not in the list and a program that nobody has listed: the job names the five and nothing else, so that all the image holds without them may be passed on; the registry has no image."""
    real_docker.needed()
    registry = Real(tmp_path, template)
    try:
        registry.push(append(RECIPE, PLANTED))
        done = registry.run()
        assert done.failed and "push" not in registry.asked(), f"CI-43: {done.said[-3000:]}"
        found = done.said[done.said.index("CI-43"):].splitlines()[1:]
        named = [next((name for name in ("claude", "@github/copilot", "planted", "closed", "/usr/local/bin/stranger") if re.search(rf"(?<![\w/]){re.escape(name)}(?![\w/-])", line)), line) for line in found if line.startswith("   ")]
        assert sorted(set(named)) == sorted(["claude", "@github/copilot", "planted", "closed", "/usr/local/bin/stranger", *[n for n in named if "/usr/local/bin/claude" in n]]), f"CI-43: {found}"
    finally:
        registry.close()


def test_CI_32_CI_33_CI_39_CI_41_on_a_real_docker_and_registry(tmp_path, template):
    """The image built, pushed and found again for real: a first run, whose package is not there; what the image pulled from the registry is; a push that changes none of
    it; and one that does, whose commit is no longer the head."""
    real_docker.needed()
    registry = Real(tmp_path, template)
    try:
        registry.runs()
        first, tags = registry.commit, registry.tags()
        assert set(tags) == {first, "main"} and tags[first] == tags["main"], f"CI-32, CI-33: {tags}"
        image = f"{registry.at}/an-owner/claude-sandbox-host:{first}"
        manifest = registry.ask(f"/v2/an-owner/claude-sandbox-host/manifests/{first}")[1]
        assert "manifests" not in manifest, f"CI-32: for linux/amd64 alone, not a list: {manifest}"
        [is_] = json.loads(real_docker.docker("image", "inspect", image))
        assert (is_["Os"], is_["Architecture"]) == ("linux", "amd64") and re.fullmatch(r"[0-9a-f]{64}", is_["Config"]["Labels"][LABEL]), is_
        shown = json.dumps(is_) + real_docker.docker("history", "--no-trunc", image)
        assert TOKEN not in shown, "CI-39"
        said = real_docker.docker("run", "--rm", "--network", "none", "--user", "0", "--entrypoint", "sh", image, "-ec", f"""
            cat /opt/claude-sandbox.commit
            getent passwd sandbox; getent passwd 1000; getent group 1000
            stat -c '%u:%g %a' /home/sandbox
            sha256sum </etc/ssl/certs/ca-certificates.crt; update-ca-certificates --fresh >/dev/null 2>&1; sha256sum </etc/ssl/certs/ca-certificates.crt
            grep -rlsF '{TOKEN}' / --exclude-dir=proc --exclude-dir=sys --exclude-dir=dev || true
            echo end""").splitlines()
        entry = "sandbox:x:1000:1000::/home/sandbox:/bin/sh"
        assert said[:5] == [first, entry, entry, "sandbox:x:1000:", "1000:1000 700"], f"CI-32: {said}"
        assert said[5] == said[6], "CI-32: it trusts other certificate authorities than Debian's"
        assert said[7:] == ["end"], f"CI-39: the token is in {said[7:-1]}"
        registry.asked()
        registry.push(append("README.md"))
        registry.runs()
        assert "build" not in (asked := registry.asked()) and "push" not in asked and registry.tags() == tags, f"CI-41: {asked}"
        second = registry.push(append(SOURCE))
        registry.head_is(first)
        registry.runs()
        now = registry.tags()
        assert set(now) == {first, second, "main"} and now["main"] == tags["main"] != now[second], f"CI-33, CI-41: {now}"
    finally:
        registry.close()
