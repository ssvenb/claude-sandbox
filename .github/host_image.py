#!/usr/bin/env python3
"""The sandbox's two images of its own, the host image and the web server's, built and pushed to GitHub's container registry (REQUIREMENTS.md, "Tests in CI": CI-32,
CI-33, CI-35, CI-37, CI-40 to CI-44, CI-46; SECURITY.md: CI-38, CI-39). Run by tests.yml on a push to the default branch alone, in a checkout of the pushed commit.

    host_image.py IMAGE      builds IMAGE (claude-sandbox-host, which it is without one, or claude-sandbox-web-server), looks at what is in it and pushes it, where what it
                             is built from has changed: the job host-image, for each by itself, once the other jobs have succeeded (CI-34, CI-36)
    host_image.py changed    prints `true` where it has for one of them, or where nobody can say, else `false`: before them, for the unit tests they then run (CI-44)

    GH_TOKEN     the run's own GITHUB_TOKEN: signs in to the registry and asks GitHub for the branch's head; the build never has it

What an image is made of, its digest and whether that is another than the last one's are install.sh's own code
(src/orchestration/host/stack.py's build and build_web_server), with what is the machine's put aside: the registry stands where the runtime port does, a
user of nobody's for whoever runs this, and no certificate authorities. What an image holds: image_contents.py beside this; what it may hold (CI-43): licences.json,
the licences that let anybody pass on what is under them, those that Alpine's own packages may be under besides, as Debian's of `main` are, those of packages that do not say
their own, and of each program that is no package's. The standard library alone."""
import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / ".github")]
from common.host import Die, ok, refuse, say  # noqa: E402
from image_contents import contents  # noqa: E402
from orchestration.host import stack  # noqa: E402

REGISTRY = "ghcr.io"
OWNERS = f"{REGISTRY}/{os.environ['GITHUB_REPOSITORY_OWNER'].lower()}"  # a registry's names have no capitals
WEB_SERVER = "claude-sandbox-web-server"
BUILDS = {stack.HOST_REPOSITORY: "build", WEB_SERVER: "build_web_server"}  # each image's name, and stack.py's function that builds it
COMMIT, BRANCH = os.environ["GITHUB_SHA"], os.environ["GITHUB_REF_NAME"]
TOKEN = os.environ.pop("GH_TOKEN")  # so that no program started here has it but those handed it
MAY = json.loads(Path(__file__).with_name("licences.json").read_text())
USER = SimpleNamespace(pw_name="sandbox", pw_uid=1000, pw_gid=1000, pw_dir="/home/sandbox")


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


class Registry:
    """The runtime port as stack.py's build of the image `name` asks it: the image there is, is the one the tag `main` names; one it has built is `.built`."""
    built = False

    def __init__(self, name: str, asked: bool = False):
        self.name, self.at, self.asked = name, f"{OWNERS}/{name}", asked  # asked: whether alone it is to be known if there is something to build

    def ask(self, op, args) -> list:
        assert (op, args["name"]) == ("image.list", self.name), (op, args)
        try:
            image = json.loads(signed_in(("buildx", "imagetools", "inspect", "--format", "{{json .Image}}", f"{self.at}:main"), timeout=60))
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
        status = subprocess.run(["docker", "build", "--platform", "linux/amd64", "--provenance=false", "--tag", f"{self.at}:{COMMIT}", *options, args["context"]]).returncode
        self.built = status == 0
        return status


def asked_to_build(name: str, asked: bool = False) -> Registry:
    """The image built as install.sh builds it, where what it is made of is another than the last one's."""
    if (build := getattr(stack, BUILDS[name], None)) is None:
        raise Die(f"this checkout has no {BUILDS[name]}() in src/orchestration/host/stack.py, which builds {name}")
    registry = Registry(name, asked)
    stack.runtime, stack.pwd, stack.STORES = SimpleNamespace(Runtime=lambda: registry), SimpleNamespace(getpwuid=lambda uid: USER), ()
    build(ROOT)
    return registry


def changed(name: str) -> bool:
    """Whether there is something to build; also where that cannot be said: more tests, never fewer, and the other image waits for none of it (CI-46)."""
    try:
        return asked_to_build(name, asked=True).built
    except (Die, OSError, ValueError) as e:
        say(f"  whether {name} is to be built cannot be said: {e}")
        return hasattr(stack, BUILDS[name])  # a checkout without such an image has none to push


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


def not_to_be_pushed(name: str, image: str) -> list[str]:
    """CI-43: each thing in the image that is not to be passed on."""
    manifests = [json.loads(file.read_text()) for file in sorted(ROOT.glob("agents/*/agent.json"))]
    programs = sorted({manifest[key][0] for manifest in manifests for key in ("signIn", "signedIn") if manifest.get(key)})
    has = contents(image, programs, docker=lambda *command: run("docker", *command, timeout=300))

    def under(names, own=None) -> dict:
        """{name: its licence}: its own word on it, unless that is none or no licence's name, else licences.json's."""
        said = {n: (own or {}).get(n, "") for n in names}
        return {n: its if its and (passed_on(its) or n not in MAY["packages"]) else MAY["packages"].get(n, "") for n, its in said.items()}
    found = [f"the agent's program {program} ({path})" for program, path in has["programs"].items()]
    found += [f"the agent's package {package}" for package in sorted({m["npmPackage"] for m in manifests if m.get("npmPackage")} & set(has["npm"]))]
    found += [f"the Debian package {package}, of the section {section}" for package, section in has["debian"] if "/" in section and not section.startswith("main/")]
    for kind, of, besides in (("Python package", under(has["python"], has["python"]), ()), ("package of the web pages", of_the_pages() if has["pages"] or name == WEB_SERVER else {}, ()),
                              ("package that is not Debian's own", under(has["vendors"]), ()), ("Alpine package", under(has["alpine"], has["alpine"]), MAY["alpine"]),
                              ("program that is no package's", {path: MAY["programs"].get(path, "") for path in has["others"] if path not in has["programs"].values()}, ())):
        found += [f"the {kind} {one}, under {licence or 'no licence that it or licences.json names'}" for one, licence in sorted(of.items()) if not passed_on(licence, besides)]
    return found


def push(name: str) -> None:
    if (there := stack.commit(ROOT)) != COMMIT:
        raise Die(f"the checkout is of {there}, not of the pushed commit {COMMIT}")
    registry = asked_to_build(name)
    if not registry.built:
        return
    image = registry.at
    if found := not_to_be_pushed(name, f"{image}:{COMMIT}"):
        raise Die("the image is not pushed, for it holds what may not be passed on (STK-33, STK-34, CI-43):" + "".join(f"\n   {one}" for one in found))
    signed_in(("push", f"{image}:{COMMIT}"))
    ok(f"{image}:{COMMIT} (pushed)")
    head = run("gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/git/ref/heads/{BRANCH}", "--jq", ".object.sha", env={**os.environ, "GH_TOKEN": TOKEN}).strip()
    if head != COMMIT:  # CI-33
        ok(f"{image}:main (left where it is: {BRANCH} is at {head} by now)")
        return
    run("docker", "tag", f"{image}:{COMMIT}", f"{image}:main")
    signed_in(("push", f"{image}:main"))
    ok(f"{image}:main (moved to {COMMIT})")


def main(argv: list[str]) -> None:
    [what] = argv or [stack.HOST_REPOSITORY]
    if what == "changed":
        with contextlib.redirect_stdout(sys.stderr):
            found = [changed(name) for name in BUILDS]
        print(json.dumps(any(found)))
    elif what in BUILDS:
        push(what)
    else:
        raise Die(f"{what} is none of the images it builds: {', '.join(BUILDS)}")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Die as e:
        sys.exit(refuse(e, "host_image.py"))
