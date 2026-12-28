"""Acceptance tests of the web server's image, which CI pushes to GitHub's container registry beside the host image, each by itself (REQUIREMENTS.md, "Tests in CI": CI-46, and by it CI-32 to CI-35 and CI-40 to
CI-44; STK-34; SECURITY.md, "Tests in CI": CI-38, CI-39): the same job as test_ci_host_image.py's, run as GitHub runs it for each image its matrix names, with that file's stand-ins of docker, gh and the
registry. What is asked of both images there and here differs in what they are built from and hold. The last test is on a real Docker and a registry of its own, under the name ghcr.io to the job alone.

The function that builds the image as install.sh does is `build_web_server(ROOT)` of src/orchestration/host/stack.py, beside `build(ROOT)`, the host image's; both ask the runtime port alone."""
import hashlib
import json
import re
import subprocess
import sys

import pytest

from acceptance import real_docker
from real.acceptance.repository import test_ci_host_image as of_the_host
from acceptance.test_ci_auto_merge import section
from real.acceptance.repository.test_ci_host_image import ACTOR, IMAGE, INSTALL, LABEL, SOURCE, TOKEN, Real, anew, append, git, pushing_job
from acceptance.test_ci_pull_request import mapping, scalar

registry, template = of_the_host.registry, of_the_host.template  # its fixtures
HOST, WEB = "claude-sandbox-host", "claude-sandbox-web-server"
AT = IMAGE.replace(HOST, WEB)
PAGE = "web/index.html"  # of the pages alone: nothing of the host image's
# What the built image holds, as the stand-in says it (test_ci_host_image.py's CLEAN): nginx's own on Alpine; on Debian, nginx.org's packages among Debian's, whose version names the release they are for.
NOTHING = {"programs": {}, "npm": [], "debian": [], "alpine": {}, "python": {}, "others": ["/docker-entrypoint.sh", "/docker-entrypoint.d/20-envsubst-on-templates.sh"], "pages": False}
ALPINE = {**NOTHING, "alpine": {"musl": "MIT", "busybox": "GPL-2.0-only", "zlib": "Zlib", "nginx": "2-clause BSD-like license", "gettext-envsubst": "GPL-3.0-or-later AND LGPL-2.1-or-later AND MIT"}}
DEBIAN = {**NOTHING, "debian": [["git", "vcs"], ["libc6", "libs", "2.41-12+deb13u1"], ["nginx", "httpd", "1.30.9-1~trixie"], ["nginx-module-njs", "httpd", "1.30.9+1.0.2-1~trixie"]]}


def legs() -> list[str]:
    """The images that the job's matrix has it run for."""
    job = pushing_job()
    assert "strategy" in job.keys, "CI-46: the job that pushes has no matrix: it takes the images together, or one alone"
    strategy = section(job.lines, "strategy")
    assert "fail-fast" in mapping(strategy) and scalar(strategy, mapping(strategy)["fail-fast"]) == "false", "CI-46: one image's failure ends the other's run"
    matrix = section(strategy, "matrix")
    return re.findall(r"[\w-]+", scalar(matrix, mapping(matrix)["image"]))


def whole(registry, holds=None) -> dict:
    """{image: its run} of the whole job, as GitHub runs it for the commit checked out: each by itself, whatever became of the one before; the web server's holds `holds`."""
    done = {}
    for image in legs():
        clean = (registry.here / "inside.json").read_text()
        if image == WEB:
            (registry.here / "inside.json").write_text(json.dumps(holds or ALPINE))
        done[image] = registry.run(image)
        (registry.here / "inside.json").write_text(clean)
    assert set(done) == {HOST, WEB}, f"CI-46: the job runs for {sorted(done)}"
    return done


def pushed(registry, **how) -> dict:
    """The same, where all is to go well; what was pushed: {image: the tags}."""
    done = whole(registry, **how)
    assert not [i for i, d in done.items() if d.failed], "CI-46: " + "\n".join(f"{i}: {d.said[-2500:]}" for i, d in done.items() if d.failed)
    return {image: [ref.rpartition(":")[2] for ref in d.pushed] for image, d in done.items()}


def main_of(registry, at: str = AT) -> str:
    return registry.images[f"{at}:main"]["config"]["Labels"][LABEL]


# --- what is built and pushed -------------------------------------------------------------------------------------------------------------

def test_CI_46_CI_32_CI_33_the_web_servers_image_is_built_as_install_sh_builds_it_and_pushed_under_its_own_name(registry):
    """CI-46, CI-32, CI-33, STK-34: from the pushed commit with install.sh's recipe, files, build args and labels, for linux/amd64, the commit named in what it is built from, but for the certificates of the host's (STK-16), of which CI hands over none and which are no part of the digest, so that it is the image install.sh would take for its own: pushed as claude-sandbox-web-server under that commit and as `main`, and the host image as ever."""
    done = whole(registry)
    assert not [i for i, d in done.items() if d.failed] and {f"{at}:{tag}" for at in (IMAGE, AT) for tag in (registry.commit, "main")} == set(registry.images), f"CI-46: in the registry are {sorted(registry.images)}\n{done[WEB].said[-2500:]}"
    [built] = done[WEB].builds
    assert built["options"]["--platform"] == ["linux/amd64"] and built["options"]["--tag"] == [f"{AT}:{registry.commit}"], built["options"]
    said = subprocess.run([sys.executable, "-I", "-c", INSTALL.replace("stack.build(", "stack.build_web_server(")], cwd=registry.root, capture_output=True, text=True, check=True).stdout
    [installs] = [json.loads(line.removeprefix("BUILT ")) for line in said.splitlines() if line.startswith("BUILT ")]
    files = {path: "link" if its[0] == "link" else its[:2] for path, its in built["files"].items()}
    its, theirs = ({p: x for p, x in all_.items() if p.startswith("certificates/")} for all_ in (files, installs["files"]))
    assert theirs and all(x[1] == hashlib.sha256(b"").hexdigest() for x in its.values()), f"STK-16, CI-46: certificates: install.sh's {theirs}, CI's {its}"
    [files.pop(p) for p in its], [installs["files"].pop(p) for p in theirs]
    assert files == installs["files"], f"CI-46: other files than install.sh's: {sorted(p for p in {*files, *installs['files']} if files.get(p) != installs['files'].get(p))[:10]}"
    assert (built["args"], set(built["labels"])) == (installs["args"], set(installs["labels"])), f"CI-46: {built['args']}, {built['labels']}"
    assert registry.commit in json.dumps([built["args"], built["labels"], [its[2] for its in built["files"].values() if its[0] != "link"]]), "STK-34: nothing it is built from names the commit"
    assert re.fullmatch(r"[0-9a-f]{64}", main_of(registry)) and main_of(registry) != main_of(registry, IMAGE), "CI-40"
    assert main_of(registry) == installs["labels"][LABEL], "STK-34, CI-46: another digest than install.sh's"


def a_plugins_page(root):
    [file, *_] = sorted(p for p in (root / "plugins").glob("*/web/**/*.ts*") if "node_modules" not in p.parts and "tests" not in p.parts)
    file.write_text(file.read_text() + "\n// a change\n")


# {what changes: (the change, whether the host image goes, whether the web server's does)}; None: either, as the images' recipes have it
CHANGES = {"the host's code": (append(SOURCE), True, False), "a page": (append(PAGE), False, True), "the pages' packages": (append("web/package-lock.json", "\n"), False, True), "a plugin's part of a page": (a_plugins_page, None, True),
           "a document": (append("README.md"), False, False), "a test": (append("tests/README.md", ""), False, False), "what the pages are to do": (anew("web/spec/REQUIREMENTS.md"), False, False), "the pages' README": (anew("web/README.md"), False, False), "nothing": (lambda root: None, False, False), "both": (lambda root: (append(SOURCE)(root), append(PAGE)(root)), True, True)}


@pytest.mark.parametrize("what", CHANGES)
def test_CI_46_CI_41_a_push_that_changes_what_one_is_built_from_pushes_that_one_alone(registry, what):
    """CI-46, CI-40, CI-41: each image by the digest of its own inputs, against what its own tag main names: the one that has changed is built, pushed and `main` moved to it; the other neither, and its tag is where it was."""
    pushed(registry)
    before = registry.images
    change, *goes = CHANGES[what]
    (registry.root / "tests").mkdir(exist_ok=True)
    (registry.root / "tests/README.md").touch()
    commit = registry.push(change)
    done = pushed(registry)
    for image, at, its in ((HOST, IMAGE, goes[0]), (WEB, AT, goes[1])):
        if its is None:
            continue
        assert done[image] == ([commit, "main"] if its else []), f"CI-46: after a change of {what}, of {image} was pushed {done[image]}"
        assert (registry.images[f"{at}:main"] != before[f"{at}:main"]) is its, f"CI-46: {image}'s tag main"


def test_CI_46_CI_42_an_image_that_was_never_pushed_is_whatever_the_other_has(registry):
    """CI-46, CI-42: the registry has the host image alone, as before the web server's was first pushed: that one is built and pushed, the host image neither."""
    pushed(registry)
    registry.images = {ref: its for ref, its in registry.images.items() if not ref.startswith(f"{AT}:")}
    done = pushed(registry)
    assert done == {HOST: [], WEB: [registry.commit, "main"]}, f"CI-46: {done}"


def test_CI_46_CI_33_the_tag_main_stays_where_the_branch_has_moved_on(registry):
    """CI-33, CI-46."""
    pushed(registry)
    was, commit = main_of(registry), registry.push(append(PAGE))
    registry.head_is("f" * 40)
    assert pushed(registry)[WEB] == [commit] and main_of(registry) == was, "CI-33"


# --- one does not hold the other back ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fault", ["docker build .*{}:", "docker push .*{}:[0-9a-f]{{40}}$", "docker push .*{}:main$", "docker create .*{}:"], ids=["the build", "the push", "the move of the tag", "the look into it"])
@pytest.mark.parametrize("which, other", [(WEB, HOST), (HOST, WEB)], ids=["the web server's", "the host image"])
def test_CI_46_CI_35_one_that_fails_fails_the_check_and_the_other_is_pushed(registry, which, other, fault):
    """CI-46, CI-35: both have changed, and building, looking into, pushing or moving one of them fails: its run of the job fails, and with it the check; its tag main is where it was; the other is pushed and its tag moved."""
    pushed(registry)
    commit, at = registry.push(CHANGES["both"][0]), {HOST: IMAGE, WEB: AT}
    before = registry.images
    registry.fails([fault.format(which), "it went wrong"])
    done = whole(registry)
    assert done[which].failed, f"CI-35: the run for {which} passed: {done[which].said[-2000:]}"
    assert registry.images[f"{at[which]}:main"] == before[f"{at[which]}:main"], "CI-35: the tag main has moved"
    assert not done[other].failed and [ref.rpartition(":")[2] for ref in done[other].pushed] == [commit, "main"], f"CI-46: {other} was held back: {done[other].said[-2000:]}"


def test_CI_46_CI_43_one_that_may_not_be_pushed_does_not_hold_the_other_back(registry):
    """CI-46, CI-43: what may not be passed on is in the web server's: that is not pushed, its tag main stays, its run fails naming it; the host image is pushed. (The host image by itself: test_ci_host_image.py.)"""
    pushed(registry)
    was, commit = main_of(registry), registry.push(CHANGES["both"][0])
    done = whole(registry, holds={**ALPINE, "alpine": {**ALPINE["alpine"], "secret-sauce": "Proprietary"}})
    assert done[WEB].failed and "secret-sauce" in done[WEB].said and not done[WEB].pushed and main_of(registry) == was, f"CI-43: {done[WEB].said[-2000:]}"
    assert not done[HOST].failed and done[HOST].pushed == [f"{IMAGE}:{commit}", f"{IMAGE}:main"], f"CI-46: {done[HOST].said[-2000:]}"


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


# --- what may not be passed on (CI-43, STK-34) ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("holds", [ALPINE, DEBIAN], ids=["Alpine", "Debian"])
def test_CI_43_STK_34_what_nginxs_official_image_has_may_be_passed_on(registry, holds):
    """CI-43, STK-34: nginx.org's own packages, under a BSD licence, the distribution's and the image's start scripts: nothing is found."""
    assert pushed(registry, holds=holds)[WEB] == [registry.commit, "main"]


# {what: (what it holds in ALPINE's or DEBIAN's place, a change of the checkout's, what the check names)}
FORBIDDEN = {"an agent's program": ({**ALPINE, "programs": {"claude": "/usr/local/bin/claude"}}, None, "claude"), "an agent's npm package": ({**ALPINE, "npm": ["react", "@anthropic-ai/claude-code"]}, None, "@anthropic-ai/claude-code"),
             "the Node that built the pages": ({**ALPINE, "others": [*ALPINE["others"], "/usr/local/bin/node"]}, None, "/usr/local/bin/node"),
             "a package of Alpine's under another licence": ({**ALPINE, "alpine": {"musl": "MIT", "closed": "Proprietary"}}, None, "closed"), "one under none": ({**ALPINE, "alpine": {"bare": ""}}, None, "bare"),
             "one of whose two licences one is not in the list": ({**ALPINE, "alpine": {"both": "GPL-2.0-only AND SSPL-1.0"}}, None, "both"),
             "a Debian package of non-free": ({**DEBIAN, "debian": [*DEBIAN["debian"], ["unrar", "non-free/utils"]]}, None, "unrar"), "a package of its maker's own repository that nobody has listed": ({**DEBIAN, "debian": [*DEBIAN["debian"], ["nginx-plus", "httpd", "36-1~trixie"]]}, None, "nginx-plus"),
             "a Python package under Alpine's additional licences alone": ({**ALPINE, "python": {"copyleft": "GPL-3.0-or-later"}}, None, "copyleft"),
             "a package of the pages under another licence": (ALPINE, licence("web/package-lock.json", "react", "UNLICENSED"), "react"), "a plugin's package of the pages under none": (ALPINE, licence("plugins/mermaid/web/package-lock.json", "mermaid", None), "mermaid")}


@pytest.mark.parametrize("what", FORBIDDEN)
def test_CI_43_CI_46_STK_34_an_image_that_holds_what_may_not_be_passed_on_is_not_pushed(registry, what):
    """CI-43, CI-46, STK-34: the pages' packages by their lock files, whatever the image shows of them; the check fails, naming what it found and nothing that may be; nothing is pushed, and `main` is on the one of before."""
    pushed(registry)
    before = {ref: its for ref, its in registry.images.items() if ref.startswith(f"{AT}:")}
    holds, change, named = FORBIDDEN[what]
    registry.push(append(PAGE))
    registry.push(change or (lambda root: None))
    done = whole(registry, holds=holds)[WEB]
    assert done.failed and len(done.builds) == 1 and "Traceback" not in done.said, f"CI-43: {done.said[-2000:]}"
    assert not done.pushed and {ref: its for ref, its in registry.images.items() if ref.startswith(f"{AT}:")} == before, f"CI-43: pushed all the same: {done.pushed}"
    found = [line for line in done.said[done.said.index("CI-43"):].splitlines()[1:] if line.startswith("   ")]
    assert len(found) == 1 and re.search(rf"(?<![\w/@-]){re.escape(named)}(?![\w/-])", found[0]), f"CI-43: it names {found}, not {named} alone"


# --- every unit test before an image is pushed (CI-44) ----------------------------------------------------------------------------------------------

def units(registry):
    """(what a push of the commit checked out runs, as test_ci_host_image.py asks the job `changes`; every unit folder there is)"""
    assert hasattr(of_the_host, "units_of_a_push"), "CI-44: CI asks no registry before the tests"
    return of_the_host.units_of_a_push(registry), of_the_host.every_unit_folder(registry)


@pytest.fixture
def both(registry):
    """The repository with the tests across components too, both its images in the registry."""
    def tests(root):
        (root / "tests/unit").mkdir(parents=True)
        (root / "tests/unit/test_architecture.py").write_text("def test_it():\n    pass\n")
    registry.push(tests)
    pushed(registry)
    return registry


@pytest.mark.parametrize("what", ["a page", "the host's code", "a document"])
def test_CI_44_CI_46_a_push_for_which_either_image_is_to_be_built_runs_every_unit_test(both, what):
    """CI-44, CI-46: what one of the two is built from is another than what its tag main names: every component's unit tests run on that push, whatever it changes; where neither's is, what the push runs by itself (CI-08). Nothing is built for the question."""
    both.push(CHANGES[what][0])
    done, every = units(both)
    assert not done.failed and (done.unit, done.vitest) == (every if any(CHANGES[what][1:]) else (["src/broker/tests/unit"], [])), f"CI-44: after a change of {what}: {done.unit}, {done.vitest}\n{done.said}"
    assert not [c["argv"] for c in done.calls if c["argv"][0] in ("build", "push", "tag", "create")]


def test_CI_44_CI_42_CI_46_the_web_servers_label_alone_that_cannot_be_read_runs_every_unit_test(both):
    """CI-44, CI-42, CI-46: the registry says what the host image's tag main names, and of the web server's nothing."""
    both.images = {ref: its for ref, its in both.images.items() if not ref.startswith(f"{AT}:")}
    done, every = units(both)
    assert not done.failed and (done.unit, done.vitest) == every, f"CI-44: {done.unit}\n{done.said}"


# --- what it is handed ----------------------------------------------------------------------------------------------------------------------------------

def test_CI_39_CI_38_CI_46_the_web_servers_build_is_handed_no_token(registry):
    """CI-39, CI-38: neither its command line, environment, context or labels have the run's token, nor is its docker signed in to the registry; the registry is signed in to with that token alone."""
    done = whole(registry)[WEB]
    [call] = [c for c in done.calls if "build" in c] or [None]
    assert call, f"CI-46: nothing is built: {done.said[-2000:]}"
    assert TOKEN not in json.dumps(call) and not [k for k in call["env"] if re.search("TOKEN|SECRET|PASSWORD", k)] and not call["signed_in"] and not {"--secret", "--ssh"} & set(call["build"]["options"]), "CI-39"
    assert not [c["argv"] for c in done.calls if TOKEN in " ".join(c["argv"])] and TOKEN not in done.said
    assert all(c["login"] == ["ghcr.io", ACTOR, TOKEN] for c in done.calls if "login" in c), "CI-38"


# --- a real one ----------------------------------------------------------------------------------------------------------------------------------------------

PLANTED = r"""
USER 0
RUN printf '#!/bin/sh\n' >/usr/local/bin/claude && cp /bin/sh /usr/local/bin/stranger && chmod 755 /usr/local/bin/claude && mkdir -p /srv/node_modules/@github/copilot
"""


def test_CI_46_CI_43_on_a_real_docker_and_registry(tmp_path, template):
    """CI-46, CI-32, CI-41, CI-43, STK-34: this checkout's image, built with its real pages, passes the look and is pushed; what the registry has is for linux/amd64 and shows no token; a push that changes none of it builds nothing; and with one layer more, which plants an agent's program, an agent's npm package and a program that
    nobody has listed, it is not pushed, and the check names the three and nothing else."""
    assert WEB in legs()
    real_docker.needed()
    registry = Real(tmp_path, template)
    try:
        done = registry.run(WEB)
        assert not done.failed, done.said[-4000:]
        first, tags = registry.commit, registry.tags(WEB)
        assert set(tags) == {first, "main"} and tags[first] == tags["main"], f"CI-46: {tags}"
        image = f"{registry.at}/an-owner/{WEB}:{first}"
        assert "manifests" not in registry.ask(f"/v2/an-owner/{WEB}/manifests/{first}")[1], "CI-32: for linux/amd64 alone, not a list"
        [is_] = json.loads(real_docker.docker("image", "inspect", image))
        assert (is_["Os"], is_["Architecture"]) == ("linux", "amd64") and re.fullmatch(r"[0-9a-f]{64}", is_["Config"]["Labels"][LABEL]), is_
        assert TOKEN not in json.dumps(is_) + real_docker.docker("history", "--no-trunc", image), "CI-39"
        registry.asked()
        registry.push(append("README.md"))
        registry.runs(WEB)
        assert not {"build", "push"} & set(asked := registry.asked()) and registry.tags(WEB) == tags, f"CI-41: {asked}"
        # The recipe, wherever the checkout has it: the file that is the Dockerfile of what is built.
        said = subprocess.run([sys.executable, "-I", "-c", INSTALL.replace("stack.build(", "stack.build_web_server(")], cwd=registry.root, capture_output=True, text=True, check=True).stdout
        [recipe] = [json.loads(line.removeprefix("BUILT "))["files"]["Dockerfile"][1] for line in said.splitlines() if line.startswith("BUILT ")]
        [file] = [f for f in git(registry.root, "ls-files", "src", "drivers").splitlines() if (registry.root / f).is_file() and hashlib.sha256((registry.root / f).read_bytes()).hexdigest() == recipe]
        registry.push(append(file, PLANTED))
        done = registry.run(WEB)
        assert done.failed and "push" not in registry.asked() and registry.tags(WEB) == tags, f"CI-43: {done.said[-3000:]}"
        found = [line for line in done.said[done.said.index("CI-43"):].splitlines()[1:] if line.startswith("   ")]
        named = {next((name for name in ("claude", "@github/copilot", "/usr/local/bin/stranger") if re.search(rf"(?<![\w/]){re.escape(name)}(?![\w/-])", line)), "/usr/local/bin/claude" if "/usr/local/bin/claude" in line else line) for line in found}
        assert named - {"/usr/local/bin/claude"} == {"claude", "@github/copilot", "/usr/local/bin/stranger"}, f"CI-43: {found}"
    finally:
        registry.close()
