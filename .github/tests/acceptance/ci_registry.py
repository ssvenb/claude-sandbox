"""What the acceptance tests of CI's images and of its releases share (REQUIREMENTS.md, "Tests in CI": CI-32 to CI-63): the jobs of .github/workflows/deploy.yml that build and push the images and that make a
release, run as GitHub runs them: the workflow's triggers and a job's `if:` for an event and for how the run's other jobs ended, then its steps, their scripts run for real in a checkout of a repository of their own (this one's
code). `docker` and `gh` are stand-ins (Registry): a registry that is private, as one is before its owner says otherwise (`.public`), and GitHub's answers to which commit the branch's head is and which
releases there are. What a built image holds the stand-in says too (inside.json), as files that Docker would export. Real: a real Docker and a registry of the test's own on this machine, under the name ghcr.io to the job
alone. None reaches GitHub's.

The images are built by the product's own code, as `./install.sh` builds them in a clone (STK-39): `build(ROOT, IMAGE)` of src/orchestration/host/stack.py, which asks the runtime port alone (`image.list`, then
`image.build` with `name`, `context`, `args` and `labels`, and a `target` where the recipe has several)."""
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
from fnmatch import fnmatchcase
from pathlib import Path
from types import SimpleNamespace

import pytest

from acceptance import real_docker
from ci_tree import gh_of_runs
from test_ci_auto_merge import code, section, triggers
from test_ci_pull_request import condition, env_of, interpolate, jobs, mapping, run_script, scalar, steps

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github/workflows"
TOKEN, ACTOR = "the-runs-own-token", "a-person"
OWNER = "ghcr.io/an-owner"  # the owner's name is An-Owner: a registry's names have no capitals
SERVICES, RUNS, DRIVERS, WEB = "claude-sandbox-services", "claude-sandbox-runs", "claude-sandbox-drivers", "claude-sandbox-web-server"  # STK-38; the last is a driver's own (STK-34)
EVERY = (SERVICES, RUNS, DRIVERS, WEB)
IMAGE = f"{OWNER}/{SERVICES}"  # the one by which the rules are tried that hold for each
LABEL = "claude-sandbox.inputs"  # the digest's (CI-40)
SHARED = "src/common/host/__init__.py"  # code of each of STK-38
# Code of one of them alone (ARCHITECTURE.md, One image for each trust boundary).
OWN = {SERVICES: "src/services/credentials/host/daemon.py", RUNS: "src/interfaces/driver/host/executor.py", DRIVERS: "drivers/orchestrator/main.py", WEB: "web/index.html"}
SOURCE = OWN[SERVICES]

# docker and gh, by the name they are called under. HERE holds: registry.json {ref: image}, local.json {ref: image}, faults.json (what
# fails: a pattern of its command line, and what it says), head (the default branch's), inside.json (what the next image that is built holds, of which `export` makes its files), public.json (the images that
# anybody may fetch), releases.json (GitHub's, the newest last, each asset's bytes in assets/<id>; the tag of one is made in the checkout, as if it were fetched again), calls.jsonl (what was asked for, with its environment).
STAND_IN = r'''#!@PYTHON@ -I
import hashlib, json, os, re, subprocess, sys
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
name_of = lambda ref: re.split(r"[:@]", ref.rpartition("/")[2])[0]
digest_of = lambda its: "sha256:" + hashlib.sha256(json.dumps(its, sort_keys=True).encode()).hexdigest()
def in_the_registry(ref):
    """The image that this tag or digest names, for whoever may have it."""
    if not signed_in and name_of(ref) not in read("public.json"):
        end(1, "ERROR: unauthorized")
    images = read("registry.json")
    found = images.get(ref) if "@" not in ref else next((i for r, i in images.items() if r.rpartition(":")[0] == ref.partition("@")[0] and digest_of(i) == ref.partition("@")[2]), None)
    return found or end(1, f"ERROR: {ref}: not found")
if tool == "gh":
    if os.environ.get("GH_TOKEN") != "@TOKEN@":
        end(1, "gh: no token")
    releases = read("releases.json")
    if argv[:1] == ["api"]:
        given, [path] = options([{"-f": "--raw-field", "-H": "--header"}.get(a, a) for a in argv[1:]], set())
        path, method = path.removeprefix("repos/An-Owner/r/"), given.get("--method", ["GET"])[0]
        if path == "git/ref/heads/main":
            end(0, (HERE / "head").read_text())
        if path == "releases/latest":
            latest = [r for r in releases if r["latest"] and not r["draft"]]
            end(0, latest[0]["tag_name"]) if latest else end(1, "gh: Not Found (HTTP 404)")
        if path.startswith("releases?"):
            end(0, json.dumps([{k: v for k, v in r.items() if k != "assets"} for r in reversed(releases)]))
        if (m := re.fullmatch(r"releases/(\d+)", path)) and method == "DELETE":
            write("releases.json", [r for r in releases if r["id"] != int(m[1])])
            end()
    if argv[:2] == ["release", "create"]:
        given, [tag, *files] = options(argv[2:], {"--latest", "--draft", "--prerelease"})
        if any(r["tag_name"] == tag for r in releases):
            end(1, f"gh: a release with the same tag name already exists: {tag}")
        made = {"id": 1 + max([r["id"] for r in releases], default=6), "tag_name": tag, "name": given["--title"][0], "draft": False, "latest": "--latest" in given, "commit": given["--target"][0], "assets": []}
        for file in files:
            number = 1 + max([a["id"] for r in [*releases, made] for a in r["assets"]], default=100)
            made["assets"].append({"id": number, "name": Path(file).name, "size": Path(file).stat().st_size})
            (HERE / "assets" / str(number)).write_bytes(Path(file).read_bytes())
        subprocess.run(["git", "-C", HERE.parent / "checkout", "tag", tag, made["commit"]], check=True)
        write("releases.json", [*({**r, "latest": r["latest"] and not made["latest"]} for r in releases), made])
        end()
    end(1, f"gh: unexpected call: {line}")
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
    its = in_the_registry(ref)
    if given["--format"] == ["{{json .Manifest}}"]:
        end(0, json.dumps({"schemaVersion": 2, "digest": digest_of(its), "size": 1}))
    assert given["--format"] == ["{{json .Image}}"], given
    end(0, json.dumps({"architecture": "amd64", "os": "linux", "config": its["config"]}))
if argv[:3] == ["buildx", "imagetools", "create"]:
    given, [source] = options(argv[3:], set())
    if not signed_in:
        end(1, "denied")
    [ref] = given["--tag"]
    assert "@" in source and given["--prefer-index"] == ["false"], line  # else buildx makes a list of the one image, which has another digest
    write("registry.json", {**read("registry.json"), ref: in_the_registry(source)})
    end()
if argv[0] == "pull":
    given, [ref] = options(argv[1:], {"--quiet"})
    write("local.json", {**read("local.json"), ref: in_the_registry(ref)})
    end()
if argv[0] == "build":
    given, [context] = options(argv[1:], {"--pull", "--no-cache", "--quiet"})
    pairs = lambda name: dict(v.split("=", 1) for v in given.get(name, []))
    call["build"] = {"options": given, "args": pairs("--build-arg"), "labels": pairs("--label"), "files": tree(context)}
    write("local.json", {**read("local.json"), **{ref: {"config": {"Labels": call["build"]["labels"]}, "of": call["build"]["files"].get("commit", ["", "", ""])[2].strip(), "inside": read("inside.json")} for ref in given["--tag"]}})
    end()
if argv[:2] == ["image", "inspect"]:
    end(0, json.dumps(["PATH=/opt/venv/bin:/usr/local/bin:/usr/bin"]))
if argv[0] == "create":
    call["looked"] = [ref for ref in read("local.json") if ref in argv]
    write("created.json", read("local.json")[call["looked"][0]]["inside"])
    end(0, "the-container")
if argv == ["export", "the-container"]:
    import io, tarfile
    its, out = read("created.json"), tarfile.open(fileobj=sys.stdout.buffer, mode="w|")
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
    versions = its.get("versions", {})
    if its["debian"]:
        add("/var/lib/dpkg/status", "".join(f"Package: {n}\nStatus: install ok installed\nSection: {of}\nVersion: {versions.get(n) or (version[0] if version else '1.0-1')}\nDescription: x\n y\n\n" for n, of, *version in its["debian"]))
        add("/var/lib/dpkg/info/git.list", "/.\n/usr\n/usr/bin\n/usr/bin/git\n")
    if its.get("alpine"):
        add("/lib/apk/db/installed", "".join(f"C:x\nP:{n}\nV:{versions.get(n, '1')}\nL:{of}\nF:usr/bin\nR:git\na:0:0:755\n\n" for n, of in its["alpine"].items()))
    for n, of in its["python"].items():
        add(f"/opt/venv/lib/python3.13/site-packages/{n}-1.dist-info/METADATA", f"Metadata-Version: 2.4\nName: {n}\nVersion: {versions.get(n, '1')}\n" + (f"License-Expression: {of}\n" if of else "") + "\nLicense: a word of its description\n")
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
CLEAN = {"programs": {}, "npm": [], "debian": [["git", "vcs"], ["libc6", "libs"]], "python": {"fastapi": "MIT", "cryptography": "Apache-2.0 OR BSD-3-Clause"}, "others": ["/usr/sbin/policy-rc.d"], "pages": False}  # its packages' versions, where they are others than the stand-in's: "versions" {package: version}; and /usr/bin/git, a program that its package has brought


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


def job_that_may_write(what: str, but: str = "") -> SimpleNamespace:
    """The one job of deploy.yml's that this permission lets write `what`, and not `but`."""
    found = [(name, key, lines) for name, key, lines in every_job() if name == "deploy.yml" and isinstance(p := permissions(lines), dict) and p.get(what) == "write"]
    found = [its for its in found if permissions(its[2]).get(but, "none") != "write"]
    assert len(found) == 1, f"CI-38, CI-51: the jobs that may write {what}: {[(name, key) for name, key, _ in found]}, not one"
    name, key, lines = found[0]
    keys, text = mapping(lines), code((WORKFLOWS / name).read_text())
    return SimpleNamespace(workflow=name, key=key, lines=lines, text=text, keys=keys, condition=scalar(lines, keys["if"]).strip('"') if "if" in keys else "",
                           needs=re.findall(r"[\w-]+", scalar(lines, keys["needs"]) or " ".join(section(lines, "needs"))) if "needs" in keys else [])


def pushing_job() -> SimpleNamespace:
    """The job that pushes the images."""
    return job_that_may_write("packages", but="contents")


def releasing_job() -> SimpleNamespace:
    """The job that makes a release (CI-49), which may write packages too, for the images' tags (CI-38)."""
    return job_that_may_write("contents")


def event(name="push", ref="refs/heads/main", **more) -> dict:
    kind, short = ("tag", ref.removeprefix("refs/tags/")) if ref.startswith("refs/tags/") else ("branch", ref.removeprefix("refs/heads/"))
    return {"event_name": name, "ref": ref, "ref_name": short, "ref_type": kind, "repository": "An-Owner/r", "repository_owner": "An-Owner", "actor": ACTOR,
            "token": TOKEN, "event": {} if name == "schedule" else {"repository": {"default_branch": "main"}}, **more}  # a schedule's says nothing of the repository


def started_by(github) -> set:
    """The workflows that GitHub starts for this event, by their triggers and the filters of their `push:`."""
    kind, name = {"tag": "tags", "branch": "branches"}[github["ref_type"]], github["ref_name"]
    found = set()
    for file in sorted(WORKFLOWS.glob("*.y*ml")):
        text = code(file.read_text())
        if github["event_name"] not in triggers(text):
            continue
        if github["event_name"] != "push":
            found.add(file.name)
            continue
        on = section(section(text.splitlines(), "on"), "push")
        filters = {key: re.findall(r"[^\s\[\],\"']+", re.sub(r"\s#.*", "", scalar(on, i))) for key, i in mapping(on).items()}
        assert set(filters) <= {"branches", "branches-ignore", "tags", "tags-ignore"}, f"{file.name}: a filter this test does not know: {filters}"
        matches = {key: any(fnmatchcase(name, pattern) for pattern in patterns) for key, patterns in filters.items()}
        if kind in filters:
            runs = matches[kind]
        elif f"{kind}-ignore" in filters:
            runs = not matches[f"{kind}-ignore"]
        else:
            runs = not filters  # one for branches alone leaves every tag out, and the other way round
        found |= {file.name} if runs else set()
    return found


def starts(github=None, results=None, cancelled=False, job=None) -> bool:
    """Whether the job (that which pushes, unless another is given) runs, for this event, which has to start its workflow, and the results of the run's other jobs (each `success` where not named)."""
    job = job or pushing_job()
    if job.workflow not in started_by(github or event()):
        return False
    needs = {key: {"result": (results or {}).get(key, "success"), "outputs": {}} for key in job.needs}
    if not re.search(r"\b(cancelled|always|failure|success)\(\)", job.condition) and any(n["result"] != "success" for n in needs.values()):
        return False  # GitHub's own condition, where the job's names no status
    return condition(job.condition or "true", {"github": github or event(), "needs": needs, "cancelled": cancelled, "matrix": {}, "env": {}, "steps": {}})


# --- a run of the workflow ----------------------------------------------------------------------------------------------

def whole_run(registry, github, finished=None, ends=None) -> SimpleNamespace:
    """The run that this event starts on the commit checked out, of deploy.yml or of tests.yml, as GitHub goes through its jobs, those of a workflow that one of them calls among them: `.changes`, the jobs that work out what runs (each with `outputs:`), run for real
    (`.failed`, `.said`, their `.outputs`, the `.calls` of docker and gh), with GitHub's word on which of the branch's earlier runs finished (`finished`: ci_tree.py's gh_of_runs(); None: it gives none); `.results`, how each job ended: `skipped` by its `if:` and its
    `needs`, else as `ends` says, else `success`; `.ran`, those not skipped."""
    [workflow] = started_by(github) - {"mermaid.yml"}
    (registry.here / "calls.jsonl").write_text("")
    path, output = f"{registry.bin}:{os.environ['PATH']}", registry.here / "output"
    given = {"LANG": "C.UTF-8", "HOME": str(registry.home), "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": github["event_name"], "GITHUB_SHA": registry.commit, "GITHUB_REF": github["ref"], "GITHUB_REF_NAME": github["ref_name"],
             "GITHUB_REPOSITORY": "An-Owner/r", "GITHUB_REPOSITORY_OWNER": "An-Owner", "GITHUB_ACTOR": ACTOR, "GITHUB_OUTPUT": str(output), "GITHUB_WORKFLOW_REF": f"An-Owner/r/.github/workflows/{workflow}@{github['ref']}",
             "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    if finished is not None:
        path = f"{registry.here / 'gh'}:{path}"
        given |= gh_of_runs(registry.here / "gh", finished, workflow, github["ref_name"])
    every, done = {}, SimpleNamespace(failed=False, said="", outputs={}, calls=[])

    def run_of(name) -> str:
        """Goes through that workflow's jobs, and says how it ended."""
        results, outputs = {}, {}
        for key, job in jobs(code((WORKFLOWS / name).read_text())).items():
            lines = job.splitlines()[1:]
            keys = mapping(lines)
            needs = re.findall(r"[\w-]+", scalar(lines, keys["needs"]) or " ".join(section(lines, "needs"))) if "needs" in keys else []
            context = {"github": github, "needs": {n: {"result": results[n], "outputs": outputs.get(n, {})} for n in needs}, "matrix": {}, "env": {}, "steps": {}, "secrets": {"GITHUB_TOKEN": TOKEN}}
            asks = scalar(lines, keys["if"]).strip('"') if "if" in keys else "true"
            if not re.search(r"\b(cancelled|always|failure|success)\(\)", asks) and any(results[n] != "success" for n in needs) or not condition(asks, context):
                results[key] = "skipped"
            elif "uses" in keys:
                results[key] = run_of(scalar(lines, keys["uses"]).removeprefix("./.github/workflows/"))
            else:
                results[key] = (ends or {}).get(key, "success")
                if "outputs" in keys:
                    outputs[key] = chosen(job, lines, context)
                    results[key] = "failure" if done.failed else results[key]
        assert not set(results) & set(every), f"two jobs of one run have the same key: {set(results) & set(every)}"
        every.update(results)
        return next((how for how in ("failure", "cancelled") if how in results.values()), "success")

    def chosen(job, lines, context) -> dict:
        """The outputs of a job whose steps are run for real."""
        for step in steps(job):
            its = mapping(step)
            if "run" not in its or done.failed or "if" in its and not condition(scalar(step, its["if"]), context):
                if "id" in its:
                    context["steps"][scalar(step, its["id"])] = {"outputs": {}}
                continue
            output.write_text("")
            ran = subprocess.run(["bash", "-eo", "pipefail", "-c", interpolate(run_script(step), context)], cwd=registry.root, env={**given, **env_of(step, context), "PATH": path}, capture_output=True, text=True)
            done.said, done.failed = done.said + ran.stdout + ran.stderr, ran.returncode != 0
            if "id" in its:
                context["steps"][scalar(step, its["id"])] = {"outputs": dict(line.split("=", 1) for line in output.read_text().splitlines() if "=" in line)}
        out = section(lines, "outputs")
        its = {name: interpolate(re.sub(r"\s+#.*$", "", scalar(out, i)), context) for name, i in mapping(out).items()}
        done.outputs |= its
        return its
    run_of(workflow)
    done.calls = [json.loads(line) for line in (registry.here / "calls.jsonl").read_text().splitlines()]
    return SimpleNamespace(changes=done, results=every, ran={key for key, how in every.items() if how != "skipped"})


def every_unit_folder(registry) -> tuple:
    """pytest's folders and the page test runner's, of every component and across them (.github/ci.py units)."""
    said = dict(line.split("=", 1) for line in subprocess.run([sys.executable, "-I", ".github/ci.py", "units"], cwd=registry.root, capture_output=True, text=True, check=True).stdout.splitlines())
    return said["unit"].split(), said["vitest"].split()


# --- a run of the job ---------------------------------------------------------------------------------------------------

def git(root, *args) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITHUB_"))}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args], cwd=root, check=True, capture_output=True, text=True,
                          env={**env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}).stdout.strip()


@pytest.fixture(scope="session")
def template(tmp_path_factory) -> Path:
    """This repository's code as one commit."""
    root = tmp_path_factory.mktemp("images") / "template"
    files = subprocess.run(["git", "ls-files", "-coz", "--exclude-standard", "--", ":!lab", ":!research", ":!spec", ":!tests"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    for file in filter(None, files.split("\0")):
        if os.path.lexists(ROOT / file):
            (root / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / file, root / file, follow_symlinks=False)
    (root / "VERSION").write_text("0.1\n")  # CI-62; the tests say what it says
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root


class Registry:
    """The repository (`.root`, checked out at the default branch's head), the registry (`.images`, {ref: its image}), the releases on GitHub (`.releases`) and what was asked of docker and gh."""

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
        for name, what in (("registry.json", {}), ("local.json", {}), ("faults.json", []), ("inside.json", CLEAN), ("public.json", []), ("releases.json", [])):
            (self.here / name).write_text(json.dumps(what))
        (self.here / "assets").mkdir()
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

    @property
    def releases(self) -> list:
        return json.loads((self.here / "releases.json").read_text())

    @releases.setter
    def releases(self, what) -> None:
        (self.here / "releases.json").write_text(json.dumps(what))

    def public(self, *images) -> None:
        """These images' packages are shown to everybody, and no other's (CI-50)."""
        (self.here / "public.json").write_text(json.dumps(images))

    def holds(self, **what) -> None:
        """The image that is built next holds this besides, or in place of, what CLEAN has."""
        (self.here / "inside.json").write_text(json.dumps({**CLEAN, **what}))

    def fails(self, *faults) -> None:
        (self.here / "faults.json").write_text(json.dumps(faults))

    def run(self, image: str = SERVICES, weekly: bool = False) -> SimpleNamespace:
        """The pushing job's steps as it runs them for that one of its images (CI-46), for a push of the commit checked out or once a week: whether one failed, what they said, and the calls."""
        done = self._steps(pushing_job(), weekly, {"image": image})
        done.builds, done.pushed = [c["build"] for c in done.calls if "build" in c], [c["argv"][-1] for c in done.calls if c["argv"][0] == "push"]
        return done

    def runs(self, image: str = SERVICES, weekly: bool = False) -> SimpleNamespace:
        done = self.run(image, weekly)
        assert not done.failed, done.said
        return done

    def releases_it(self, weekly: bool = False) -> SimpleNamespace:
        """The same of the job that makes a release."""
        return self._steps(releasing_job(), weekly, {})

    def _steps(self, job, weekly: bool, matrix: dict) -> SimpleNamespace:
        github = event("schedule" if weekly else "push", sha=self.commit)
        (self.here / "calls.jsonl").write_text("")
        context = {"github": github, "needs": {}, "matrix": matrix, "env": {}, "steps": {}, "secrets": {"GITHUB_TOKEN": TOKEN}}
        said, failed = "", False
        for step in steps("\n".join(job.lines)):
            keys = mapping(step)
            assert "if" not in keys and "continue-on-error" not in keys, step  # none of a step's own: one that fails ends the job
            if "uses" in keys:
                assert scalar(step, keys["uses"]).startswith("actions/checkout@"), f"an action the job does not need: {step}"
                continue
            given = {"LANG": "C.UTF-8"}  # a runner's, nothing of whoever runs this test
            given.update(HOME=str(self.home), PATH=f"{self.bin}:{os.environ['PATH']}", GITHUB_ACTIONS="true", GITHUB_EVENT_NAME=github["event_name"], GITHUB_SHA=self.commit, GITHUB_REF="refs/heads/main",
                         GITHUB_REF_NAME="main", GITHUB_REPOSITORY="An-Owner/r", GITHUB_REPOSITORY_OWNER="An-Owner", GITHUB_ACTOR=ACTOR)
            given.update({k: v for lines in (job.text.splitlines(), job.lines, step) for k, v in env_of(lines, context).items()})
            done = subprocess.run(["bash", "-e", "-c", interpolate(run_script(step), context)], cwd=self.root, env=given, capture_output=True, text=True)
            said += done.stdout + done.stderr
            if done.returncode:
                failed = True
                break
        calls = [json.loads(line) for line in (self.here / "calls.jsonl").read_text().splitlines()]
        assert "unexpected call" not in said, said
        return SimpleNamespace(failed=failed, said=said, calls=calls)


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


def digest(registry, ref, image: str = SERVICES) -> str:
    return registry.images[f"{OWNER}/{image}:{ref}"]["config"]["Labels"][LABEL]


# What install.sh asks the runtime port to build in a clone (STK-39): the program it runs, for the image its argument names, the port's stand-in noting the build.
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
            print("BUILT", json.dumps({"files": files, "args": args["args"], "labels": args["labels"], "target": args.get("target")}))
            return 0
    stack.runtime = types.SimpleNamespace(Runtime=Port)
    stack.build(Path("."), sys.argv[1])
"""


def installs(root: Path, image: str) -> dict:
    """{"files", "args", "labels"} of the build that install.sh has made of that image in the clone `root`."""
    done = subprocess.run([sys.executable, "-I", "-c", INSTALL, image], cwd=root, capture_output=True, text=True)
    assert done.returncode == 0, f"STK-39: install.sh builds no {image} in a clone by stack.py's build(ROOT, IMAGE): {done.stderr[-600:]}"
    built = [json.loads(line.removeprefix("BUILT ")) for line in done.stdout.splitlines() if line.startswith("BUILT ")]
    assert len(built) == 1, f"STK-39: for {image} install.sh asked for {len(built)} builds"
    return built[0]


def planted(root: Path, image: str, layers: str) -> None:
    """These lines more at the end of the image's own stage of its recipe, which may be that of several images."""
    file, target = root / recipe_of(root, image), installs(root, image)["target"]
    stages = re.split(r"(?mi)^(?=FROM\s)", file.read_text())
    n = next((n for n, stage in enumerate(stages) if target and re.match(rf"FROM\s.*\sAS\s+{re.escape(target)}\s*$", stage.splitlines()[0], re.I)), len(stages) - 1)
    stages[n] = stages[n].rstrip("\n") + "\n" + layers.strip("\n") + "\n"
    file.write_text("".join(stages))


def recipe_of(root: Path, image: str) -> str:
    """The recipe of the image, wherever the clone has it: the file that is the Dockerfile of what is built."""
    wanted = installs(root, image)["files"]["Dockerfile"][1]
    return next(f for f in git(root, "ls-files", "src", "drivers").splitlines() if (root / f).is_file() and hashlib.sha256((root / f).read_bytes()).hexdigest() == wanted)


# --- a real one ----------------------------------------------------------------------------------------------------------

HTPASSWD = "a-person:$2y$05$Y2rrOzBbThAIUcxK7JfbvejKEn5NH7OC473jv2ucIDfZXBaib68lC"  # TOKEN's


class Real(Registry):
    """A registry on this machine that asks for ACTOR's TOKEN, unless it is `to_everybody`; the job's docker is this machine's, to which that registry is ghcr.io."""

    def __init__(self, tmp_path, template, to_everybody: bool = False):
        super().__init__(tmp_path, template)
        (tmp_path / "htpasswd").write_text(HTPASSWD)
        asks = () if to_everybody else ("--env", "REGISTRY_AUTH=htpasswd", "--env", "REGISTRY_AUTH_HTPASSWD_REALM=test", "--env", "REGISTRY_AUTH_HTPASSWD_PATH=/htpasswd")
        self.id = real_docker.docker("run", "--detach", "--publish", "127.0.0.1::5000", "--volume", f"{tmp_path / 'htpasswd'}:/htpasswd:ro", *asks, "registry:2").strip()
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

    def tags(self, image: str = SERVICES) -> dict:
        """Each tag of the image's, and its manifest's digest."""
        return {tag: self.ask(f"/v2/an-owner/{image}/manifests/{tag}")[0] for tag in self.ask(f"/v2/an-owner/{image}/tags/list")[1]["tags"]}

    def asked(self) -> list:
        file = self.here / "asked"
        said = file.read_text().split() if file.is_file() else []
        file.unlink(missing_ok=True)
        return said

    def close(self):
        real_docker.docker("rm", "--force", "--volumes", self.id)
        images = [ref for image in EVERY for ref in real_docker.docker("images", "--format", "{{.Repository}}:{{.Tag}}", f"{self.at}/an-owner/{image}").split()]
        if images:
            real_docker.docker("rmi", "--force", *images, check=False)
