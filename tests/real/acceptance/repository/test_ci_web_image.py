"""Acceptance tests of the web server's image, the one of a driver's own that has a recipe (STK-30), which CI pushes to GitHub's container registry beside the sandbox's own, each by itself (REQUIREMENTS.md, "Tests in CI": CI-46, and by it CI-32,
CI-33, CI-41 and CI-43; STK-33, STK-34; SECURITY.md, "Tests in CI": CI-38, CI-39): the job of test_ci_images.py, run for that one, with the same stand-ins (ci_registry.py). What is asked of every image is there; here, what this one is built from and
what it may hold. The last test is on a real Docker and a registry of its own, under the name ghcr.io to the job alone."""
import json
import re

import pytest

from acceptance import real_docker
from real.acceptance.repository.ci_registry import ACTOR, LABEL, OWNER, TOKEN, WEB, Real, anew, append, installs, planted, registry, template

__all__ = ["registry", "template"]  # ci_registry.py's fixtures
AT = f"{OWNER}/{WEB}"
PAGE = "web/index.html"
# What the built image holds, as the stand-in says it (ci_registry.py's CLEAN): nginx's own on Alpine; on Debian, nginx.org's packages among Debian's, whose version names the release they are for.
NOTHING = {"programs": {}, "npm": [], "debian": [], "alpine": {}, "python": {}, "others": ["/docker-entrypoint.sh", "/docker-entrypoint.d/20-envsubst-on-templates.sh"], "pages": False}
ALPINE = {**NOTHING, "alpine": {"musl": "MIT", "busybox": "GPL-2.0-only", "zlib": "Zlib", "nginx": "2-clause BSD-like license", "gettext-envsubst": "GPL-3.0-or-later AND LGPL-2.1-or-later AND MIT"}}
DEBIAN = {**NOTHING, "debian": [["git", "vcs"], ["libc6", "libs", "2.41-12+deb13u1"], ["nginx", "httpd", "1.30.9-1~trixie"], ["nginx-module-njs", "httpd", "1.30.9+1.0.2-1~trixie"]]}


def run(registry, holds=None):
    """The job's run for that image, whatever comes of it; the image holds `holds`."""
    (registry.here / "inside.json").write_text(json.dumps(holds or ALPINE))
    return registry.run(WEB)


def runs(registry, **how):
    """The same, where all is to go well."""
    done = run(registry, **how)
    assert not done.failed, f"CI-46: {done.said[-2500:]}"
    return done


# --- what is built and pushed -------------------------------------------------------------------------------------------------------------

def test_CI_46_CI_32_CI_33_STK_34_the_web_servers_image_is_built_as_install_sh_builds_it_and_pushed_under_its_own_name(registry):
    """CI-46, CI-32, CI-33, STK-34, STK-39: from the pushed commit with install.sh's recipe, files, build args and labels, for linux/amd64, the commit named in what it is built from, but for the certificates of the host's (STK-16), of which CI hands over none and which are no part of the digest: pushed as
    claude-sandbox-web-server under that commit and as `main`."""
    done = runs(registry)
    assert {f"{AT}:{tag}" for tag in (registry.commit, "main")} == set(registry.images), f"CI-46: in the registry are {sorted(registry.images)}\n{done.said[-2500:]}"
    [built] = done.builds
    assert built["options"]["--platform"] == ["linux/amd64"] and built["options"]["--tag"] == [f"{AT}:{registry.commit}"], built["options"]
    its = installs(registry.root, WEB)
    files = {path: "link" if x[0] == "link" else x[:2] for path, x in built["files"].items()}
    differ = sorted(p for p in {*files, *its["files"]} if files.get(p) != its["files"].get(p) and not p.startswith("certificates/"))
    assert not differ, f"CI-46: other files than install.sh's: {differ[:10]}"
    assert (built["args"], built["labels"]) == (its["args"], its["labels"]) and re.fullmatch(r"[0-9a-f]{64}", built["labels"][LABEL]), f"CI-46: {built['args']}, {built['labels']}"
    assert registry.commit in json.dumps([built["args"], built["labels"], [x[2] for x in built["files"].values() if x[0] != "link"]]), "STK-34: nothing it is built from names the commit"


def a_plugins_page(root):
    [file, *_] = sorted(p for p in (root / "plugins").glob("*/web/**/*.ts*") if "node_modules" not in p.parts and "tests" not in p.parts)
    file.write_text(file.read_text() + "\n// a change\n")


# {what changes: (the change, whether the image goes)}
CHANGES = {"a page": (append(PAGE), True), "the pages' packages": (append("web/package-lock.json", "\n"), True), "a plugin's part of a page": (a_plugins_page, True), "a service's code": (append("src/services/credentials/host/daemon.py"), False),
           "what the pages are to do": (anew("web/spec/REQUIREMENTS.md"), False), "the pages' README": (anew("web/README.md"), False)}


@pytest.mark.parametrize("what", CHANGES)
def test_CI_46_CI_41_it_goes_where_what_the_pages_are_built_from_has_changed(registry, what):
    """CI-46, CI-40, CI-41, CMP-13."""
    runs(registry)
    before, (change, goes) = registry.images, CHANGES[what]
    commit = registry.push(change)
    done = runs(registry)
    assert [ref.rpartition(":")[2] for ref in done.pushed] == ([commit, "main"] if goes else []), f"CI-46: after a change of {what} was pushed {done.pushed}"
    assert (registry.images[f"{AT}:main"] != before[f"{AT}:main"]) is goes, "CI-46: the tag main"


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
    assert runs(registry, holds=holds).pushed == [f"{AT}:{registry.commit}", f"{AT}:main"]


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
    runs(registry)
    before = registry.images
    holds, change, named = FORBIDDEN[what]
    registry.push(append(PAGE))
    registry.push(change or (lambda root: None))
    done = run(registry, holds=holds)
    assert done.failed and len(done.builds) == 1 and "Traceback" not in done.said, f"CI-43: {done.said[-2000:]}"
    assert not done.pushed and registry.images == before, f"CI-43: pushed all the same: {done.pushed}"
    found = [line for line in done.said[done.said.index("CI-43"):].splitlines()[1:] if line.startswith("   ")]
    assert len(found) == 1 and re.search(rf"(?<![\w/@-]){re.escape(named)}(?![\w/-])", found[0]), f"CI-43: it names {found}, not {named} alone"


# --- what it is handed ----------------------------------------------------------------------------------------------------------------------------------

def test_CI_39_CI_38_CI_46_the_web_servers_build_is_handed_no_token(registry):
    """CI-39, CI-38: neither its command line, environment, context or labels have the run's token, nor is its docker signed in to the registry; the registry is signed in to with that token alone."""
    done = run(registry)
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
        registry.push(lambda root: planted(root, WEB, PLANTED))
        done = registry.run(WEB)
        assert done.failed and "push" not in registry.asked() and registry.tags(WEB) == tags, f"CI-43: {done.said[-3000:]}"
        found = [line for line in done.said[done.said.index("CI-43"):].splitlines()[1:] if line.startswith("   ")]
        named = {next((name for name in ("claude", "@github/copilot", "/usr/local/bin/stranger") if re.search(rf"(?<![\w/]){re.escape(name)}(?![\w/-])", line)), "/usr/local/bin/claude" if "/usr/local/bin/claude" in line else line) for line in found}
        assert named - {"/usr/local/bin/claude"} == {"claude", "@github/copilot", "/usr/local/bin/stranger"}, f"CI-43: {found}"
    finally:
        registry.close()
