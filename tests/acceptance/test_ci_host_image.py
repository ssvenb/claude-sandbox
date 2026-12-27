"""Acceptance tests of the host image CI pushes to GitHub's container registry (REQUIREMENTS.md, "Tests in CI": CI-32 to CI-37, CI-40
to CI-42; SECURITY.md, "Tests in CI": CI-38, CI-39), through the one job of .github/workflows that may write packages, as GitHub runs it:
its `if:` for an event and for how the run's other jobs ended, then its steps, their scripts run for real in a checkout of a repository
of their own (this one's code). `docker` and `gh` are stand-ins (Registry): a registry that is private, as one is before its owner says
otherwise, and GitHub's answer to which commit the branch's head is. The last test is on a real Docker and a registry of its own on this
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
from acceptance.test_ci_pull_request import condition, env_of, interpolate, jobs, mapping, run_script, scalar, steps

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
TOKEN, ACTOR = "the-runs-own-token", "a-person"
IMAGE = "ghcr.io/an-owner/claude-sandbox-host"  # the owner's name is An-Owner: a registry's names have no capitals
LABEL = "claude-sandbox.inputs"  # the digest's (CI-40)
RECIPE = "src/orchestration/host/host-image.Dockerfile"
SOURCE = "src/common/host/__init__.py"  # code of the image's

# docker and gh, by the name they are called under. HERE holds: registry.json {ref: image}, local.json {ref: image}, faults.json (what
# fails: a pattern of its command line, and what it says), head (the default branch's), calls.jsonl (what was asked for, with its environment).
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
        for name, what in (("registry.json", {}), ("local.json", {}), ("faults.json", [])):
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
    """CI-40: the digest is the same for two commits that differ in the commit alone, in a file at the root or in a test; CI-41: then nothing is built, pushed or moved."""
    registry.runs()
    before = registry.images
    assert re.fullmatch(r"[0-9a-f]{64}", digest(registry, "main")), "CI-40"
    for change in (lambda root: None, append("README.md"), append("src/orchestration/tests/unit/test_stack.py")):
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


# --- when --------------------------------------------------------------------------------------------------------------

def test_CI_34_nothing_is_pushed_unless_every_other_job_of_the_run_has_succeeded_or_was_skipped():
    """CI-34: the tests, the lint, trace and model checks are the other jobs of the run the push starts: the pushing job waits for each, and runs for no one's failure or cancellation (a job past its time is cancelled)."""
    job = pushing_job()
    others = set(jobs(job.text)) - {job.key}
    assert {"unit", "core", "plugins-agents", "cross", "web", "image", "lint", "trace", "spec", "changes"} <= others, f"CI-34: the tests and checks run in no job beside it: {others}"
    assert set(job.needs) == others, f"CI-34: it does not wait for {others - set(job.needs)}"
    assert starts() and starts(results={key: "skipped" for key in ("unit", "core", "plugins-agents", "cross", "web", "image", "spec")}), "CI-34: a job with nothing to test keeps the image back"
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
    """CI-36, CI-37: no other job names a registry or pushes; and the job itself pushes the host image alone."""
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
