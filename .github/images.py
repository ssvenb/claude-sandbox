#!/usr/bin/env python3
"""The sandbox's images, one for each trust boundary and each of a driver's own that has a recipe, built and pushed to GitHub's container registry (REQUIREMENTS.md, "Tests in CI": CI-32,
CI-33, CI-35, CI-37, CI-40 to CI-44, CI-46 to CI-48; SECURITY.md: CI-38, CI-39). Run by tests.yml on a push to the default branch and once a week alone, in a checkout of that branch's commit.

    images.py names          every image's name, a JSON list: the matrix of the job `images`
    images.py changed        prints `true` where one of them is to be built, or where nobody can say, else `false`: before them, for the unit tests they then run (CI-44); once a week always (CI-47)
    images.py push IMAGE     builds IMAGE, looks at what is in it and pushes it, where what it is built from has changed, once the other jobs have succeeded (CI-34, CI-36)
    images.py weekly IMAGE   the same whatever has changed, without a build cache, and where a package of it is of another version than in the one that the tag `main` names (CI-47)

    images.py unpushed       every image whose tag `main` is not of what this commit has it built from, or of which nobody without a login can say that, a JSON list: for archive.py, which makes no archive then (CI-56)

    GH_TOKEN     the run's own GITHUB_TOKEN: signs in to the registry and asks GitHub for the branch's head; the build never has it; `names` and `unpushed` need none

What an image is made of and its digest are install.sh's own code, for a clone (STK-39): `build(ROOT, IMAGE)` of src/orchestration/host/stack.py asks the runtime port for the image there is and, unless
that has the same inputs, for its build. The registry stands where the port does, and there are no certificate authorities of this machine's. What an image holds: image_contents.py beside this; what it may
hold (CI-43): licences.json, the licences that let anybody pass on what is under them, those that Alpine's own packages may be under besides, as Debian's of `main` are, those of packages that do not say
their own, and of each program that is no package's. The standard library alone."""
import contextlib
import inspect
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / ".github")]
from common.host import Die, ok, refuse, say  # noqa: E402
from image_contents import contents  # noqa: E402
from orchestration.host import stack  # noqa: E402

REGISTRY = "ghcr.io"
OWNERS = f"{REGISTRY}/{os.environ['GITHUB_REPOSITORY_OWNER'].lower()}"  # a registry's names have no capitals
OF_THE_SANDBOX = ("claude-sandbox-services", "claude-sandbox-runs", "claude-sandbox-drivers")  # STK-38; a driver's own are in its manifest (CMP-14)
COMMIT, BRANCH = os.environ["GITHUB_SHA"], os.environ["GITHUB_REF_NAME"]
TOKEN = os.environ.pop("GH_TOKEN", "")  # so that no program started here has it but those handed it
MAY = json.loads(Path(__file__).with_name("licences.json").read_text())


def run(*command, **more) -> str:
    """What a command prints; Die with what it says where it fails or takes longer than `timeout`."""
    try:
        return subprocess.run(command, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **more).stdout
    except subprocess.CalledProcessError as e:
        raise Die(f"{' '.join(command[:3])} failed (exit status {e.returncode}): {e.stderr.strip()[-2000:]}") from None
    except subprocess.TimeoutExpired as e:
        raise Die(f"{' '.join(command[:3])} did not end within {e.timeout:.0f} s") from None


def signed_in(*commands, **more) -> str:
    """What the last of these docker commands prints, signed in to the registry for them alone: the build's docker is not."""
    with tempfile.TemporaryDirectory() as config:
        env = {**os.environ, "DOCKER_CONFIG": config}
        run("docker", "login", REGISTRY, "--username", os.environ["GITHUB_ACTOR"], "--password-stdin", env=env, input=TOKEN, **more)
        return [run("docker", *command, env=env, **more) for command in commands][-1]


def without_a_login(*commands, **more) -> str:
    """The same as whoever has no login."""
    with tempfile.TemporaryDirectory() as config:
        return [run("docker", *command, env={**os.environ, "DOCKER_CONFIG": config}, **more) for command in commands][-1]


class Registry:
    """The runtime port as stack.py's build of the image `name` asks it: the image there is, is the one the tag `main` names; one it has built is `.built`, under the tag `.tag`."""
    built = False

    def __init__(self, name: str, asked: bool = False, weekly: bool = False, by=signed_in):
        self.name, self.at, self.asked, self.weekly, self.by = name, f"{OWNERS}/{name}", asked, weekly, by  # asked: whether alone it is to be known if there is something to build
        self.tag = f"{self.at}:{COMMIT}" + (time.strftime("-%Y%m%d", time.gmtime()) if weekly else "")

    def ask(self, op, args) -> list:
        assert (op, args["name"]) == ("image.list", self.name), (op, args)
        if self.weekly:
            return []  # built anew, whatever there is (CI-47)
        try:
            image = json.loads(self.by(("buildx", "imagetools", "inspect", "--format", "{{json .Image}}", f"{self.at}:main"), timeout=60))
            return [{"names": [f"{self.name}:latest"], "labels": image["config"]["Labels"] or {}}]
        except (Die, ValueError, KeyError, TypeError) as e:  # CI-42
            say(f"  no label to read of {self.at}:main, so the image is built: {e!r}")
            return []

    def attached(self, op, args) -> int:
        assert (op, args["name"]) == ("image.build", self.name), (op, args)
        if self.asked:
            self.built = True
            return 0
        options = [word for flag, given in (("--build-arg", args["args"]), ("--label", args["labels"])) for k, v in given.items() for word in (flag, f"{k}={v}")]
        status = subprocess.run(["docker", "build", "--platform", "linux/amd64", "--provenance=false", *(["--no-cache"] if self.weekly else []), *(["--target", args["target"]] if args.get("target") else []), "--tag", self.tag, *options, args["context"]]).returncode
        self.built = status == 0
        return status


def names() -> list[str]:
    """Every image that is pushed (CI-37): the sandbox's, and each of a driver's own for which its manifest names a recipe."""
    containers = [c for file in sorted(ROOT.glob("drivers/*/driver.json")) for c in json.loads(file.read_text()).get("containers", {}).values()]
    return list(dict.fromkeys([*OF_THE_SANDBOX, *(c["image"] for c in containers if "recipe" in c)]))


def asked_to_build(name: str, **how) -> Registry:
    """The image built as install.sh builds it in a clone, where what it is made of is another than the last one's."""
    if len(inspect.signature(stack.build).parameters) < 2:
        raise Die(f"this checkout does not build {name}: src/orchestration/host/stack.py has no build(ROOT, IMAGE), which builds an image by its name (STK-39)")
    registry = Registry(name, **how)
    stack.runtime, stack.STORES = SimpleNamespace(Runtime=lambda: registry), ()
    stack.build(ROOT, name)
    return registry


def changed(name: str, **how) -> bool:
    """Whether there is something to build; also where that cannot be said: more tests, never fewer, and the other images wait for none of it (CI-46)."""
    try:
        return asked_to_build(name, asked=True, **how).built
    except (Die, OSError, ValueError) as e:
        say(f"  whether {name} is to be built cannot be said: {e}")
        return True


def passed_on(licence: str, besides=()) -> bool:
    """Whether a licence, an SPDX expression or a name alone, is among those of licences.json, or `besides`: of `OR` one, of `AND` each."""
    may = {*MAY["licences"], *besides}
    if licence in may:
        return True
    words = re.findall(r"\(|\)|[^\s()]+", licence)
    if not {"AND", "OR", "WITH", "("} & set(words):
        return False

    def one() -> bool:
        word = words.pop(0) if words else ""
        if word == "(":
            found = either()
            return (words.pop(0) if words else "") == ")" and found
        if words[:1] == ["WITH"]:
            word = " ".join([word, words.pop(0), words.pop(0) if words else ""])
        return word in may

    def each() -> bool:
        found = one()
        while words[:1] == ["AND"]:
            words.pop(0)
            found = one() and found
        return found

    def either() -> bool:
        found = each()
        while words[:1] == ["OR"]:
            words.pop(0)
            found = each() or found
        return found
    return either() and not words


def of_the_pages() -> dict:
    """{package: its licence} of what the web pages are built from: what each lock file has beside what the build alone needs."""
    found = {}
    for file in [*sorted(ROOT.glob("*/package-lock.json")), *sorted(ROOT.glob("plugins/*/*/package-lock.json")), *sorted(ROOT.glob("agents/*/*/package-lock.json"))]:
        for path, its in json.loads(file.read_text())["packages"].items():
            if path and not its.get("dev") and not its.get("link"):
                name = path.rpartition("node_modules/")[2]
                found[name] = its.get("license") if isinstance(its.get("license"), str) else MAY["packages"].get(name, "")
    return found


def held_by(image: str, programs=()) -> dict:
    return contents(image, programs, docker=lambda *command: run("docker", *command, timeout=300))


def not_to_be_pushed(name: str, image: str) -> list[str]:
    """CI-43: each thing in the image that is not to be passed on."""
    manifests = [json.loads(file.read_text()) for file in sorted(ROOT.glob("agents/*/agent.json"))]
    programs = sorted({manifest[key][0] for manifest in manifests for key in ("signIn", "signedIn") if manifest.get(key)})
    has = held_by(image, programs)

    def under(names, own=None) -> dict:
        """{name: its licence}: its own word on it, unless that is none or no licence's name, else licences.json's."""
        said = {n: (own or {}).get(n, "") for n in names}
        return {n: its if its and (passed_on(its) or n not in MAY["packages"]) else MAY["packages"].get(n, "") for n, its in said.items()}
    found = [f"the agent's program {program} ({path})" for program, path in has["programs"].items()]
    found += [f"the agent's package {package}" for package in sorted({m["npmPackage"] for m in manifests if m.get("npmPackage")} & set(has["npm"]))]
    found += [f"the Debian package {package}, of the section {section}" for package, section in has["debian"] if "/" in section and not section.startswith("main/")]
    for kind, of, besides in (("Python package", under(has["python"], has["python"]), ()), ("package of the web pages", of_the_pages() if has["pages"] or name not in OF_THE_SANDBOX else {}, ()),
                              ("package that is not Debian's own", under(has["vendors"]), ()), ("Alpine package", under(has["alpine"], has["alpine"]), MAY["alpine"]),
                              ("program that is no package's", {path: MAY["programs"].get(path, "") for path in has["others"] if path not in has["programs"].values()}, ())):
        found += [f"the {kind} {one}, under {licence or 'no licence that it or licences.json names'}" for one, licence in sorted(of.items()) if not passed_on(licence, besides)]
    return found


def nothing_newer(registry: Registry) -> bool:
    """CI-47: whether every package of the image just built has the version that it has in the one that the tag `main` names; not where nobody can say."""
    try:
        signed_in(("pull", "--quiet", "--platform", "linux/amd64", f"{registry.at}:main"), timeout=600)
        before = held_by(f"{registry.at}:main")["versions"]
    except (Die, OSError, ValueError) as e:
        say(f"  {registry.at}:main cannot be looked into, so the new one is pushed: {e}")
        return False
    newer = {package: version for package, version in held_by(registry.tag)["versions"].items() if before.get(package) != version}
    for package, version in sorted(newer.items()):
        say(f"  {package}: {version} (before: {before.get(package) or 'none'})")
    return not newer


def push(name: str, weekly: bool = False) -> None:
    if (there := stack.commit(ROOT)) != COMMIT:
        raise Die(f"the checkout is of {there}, not of the branch's commit {COMMIT}")
    registry = asked_to_build(name, weekly=weekly)
    if not registry.built:
        return
    if found := not_to_be_pushed(name, registry.tag):
        raise Die("the image is not pushed, for it holds what may not be passed on (STK-33, CI-43):" + "".join(f"\n   {one}" for one in found))
    if weekly and nothing_newer(registry):
        ok(f"{registry.at}:main (left where it is: no package of it has a newer version)")
        return
    signed_in(("push", registry.tag))
    ok(f"{registry.tag} (pushed)")
    head = run("gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/git/ref/heads/{BRANCH}", "--jq", ".object.sha", env={**os.environ, "GH_TOKEN": TOKEN}).strip()
    if head != COMMIT:  # CI-33
        ok(f"{registry.at}:main (left where it is: {BRANCH} is at {head} by now)")
        return
    run("docker", "tag", registry.tag, f"{registry.at}:main")
    signed_in(("push", f"{registry.at}:main"))
    ok(f"{registry.at}:main (moved to {registry.tag.rpartition(':')[2]})")


def main(argv: list[str]) -> None:
    if argv == ["names"]:
        print(json.dumps(names()))
    elif argv == ["changed"]:
        with contextlib.redirect_stdout(sys.stderr):
            found = os.environ.get("GITHUB_EVENT_NAME") == "schedule" or any([changed(name) for name in names()])
        print(json.dumps(found))
    elif argv == ["unpushed"]:
        with contextlib.redirect_stdout(sys.stderr):
            found = [name for name in names() if changed(name, by=without_a_login)]
        print(json.dumps(found))
    elif len(argv) == 2 and argv[0] in ("push", "weekly") and argv[1] in names():
        push(argv[1], weekly=argv[0] == "weekly")
    else:
        raise Die(f"{' '.join(argv) or 'nothing'} is not what it does: names, changed, unpushed, or push or weekly with one of {', '.join(names())}")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Die as e:
        sys.exit(refuse(e, "images.py"))
