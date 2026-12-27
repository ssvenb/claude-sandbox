#!/usr/bin/env python3
"""The sandbox's host image, built and pushed to GitHub's container registry (REQUIREMENTS.md, "Tests in CI": CI-32, CI-33, CI-35,
CI-37, CI-40 to CI-44; SECURITY.md: CI-38, CI-39). Run by tests.yml on a push to the default branch alone, in a checkout of the pushed commit.

    host_image.py            builds the image, looks at what is in it and pushes it, where what it is built from has changed: the job host-image, once
                             the other jobs have succeeded (CI-34, CI-36)
    host_image.py changed    prints `true` where it has, or where nobody can say, else `false`: before them, for the unit tests they then run (CI-44)

    GH_TOKEN     the run's own GITHUB_TOKEN: signs in to the registry and asks GitHub for the branch's head; the build never has it

What the image is made of, its digest and whether that is another than the last one's are install.sh's own code
(src/orchestration/host/stack.py's build), with what is the machine's put aside: the registry stands where the runtime port does, a
user of nobody's for whoever runs this, and no certificate authorities. What the image may hold (CI-43): licences.json beside this
file, the licences that let anybody pass on what is under them, those of packages that do not say their own, and of each program the recipe fetches. The standard library alone."""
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
sys.path.insert(0, str(ROOT / "src"))
from common.host import Die, ok, refuse, say  # noqa: E402
from orchestration.host import stack  # noqa: E402

REGISTRY = "ghcr.io"
IMAGE = f"{REGISTRY}/{os.environ['GITHUB_REPOSITORY_OWNER'].lower()}/{stack.HOST_REPOSITORY}"  # a registry's names have no capitals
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
    """The runtime port as stack.build asks it: the image there is, is the one the tag `main` names; one it has built is `.built`."""
    built = False

    def __init__(self, asked=False):
        self.asked = asked  # whether alone it is to be known if there is something to build

    def ask(self, op, args) -> list:
        assert op == "image.list", op
        try:
            image = json.loads(signed_in(("buildx", "imagetools", "inspect", "--format", "{{json .Image}}", f"{IMAGE}:main"), timeout=60))
            return [{"names": [f"{stack.HOST_REPOSITORY}:latest"], "labels": image["config"]["Labels"] or {}}]
        except (Die, ValueError, KeyError, TypeError) as e:  # CI-42
            say(f"  no label to read of {IMAGE}:main, so the image is built: {e!r}")
            return []

    def attached(self, op, args) -> int:
        assert op == "image.build", op
        if self.asked:
            self.built = True
            return 0
        options = [word for flag, given in (("--build-arg", args["args"]), ("--label", args["labels"])) for k, v in given.items() for word in (flag, f"{k}={v}")]
        status = subprocess.run(["docker", "build", "--platform", "linux/amd64", "--provenance=false", "--tag", f"{IMAGE}:{COMMIT}", *options, args["context"]]).returncode
        self.built = status == 0
        return status


# Run in a container of the image, by its own Python, as root: what is in it, as JSON on its output.
INSIDE = r"""
import importlib.metadata, json, os, shutil, stat, subprocess, sys
def licence(d):
    said = [d.metadata.get("License-Expression"), (d.metadata.get("License") or "").strip()]
    said += [c.rpartition(" :: ")[2] for c in d.metadata.get_all("Classifier") or [] if c.startswith("License ::")]
    return next((s for s in said if s and len(s) < 80 and "\n" not in s), "")
packages = subprocess.run(["dpkg-query", "-W", "-f", "${Package}\t${Section}\n"], check=True, capture_output=True, text=True).stdout
listed = {}
for at, _, files in os.walk("/var/lib/dpkg/info"):
    for f in files:
        if f.endswith(".list"):
            for line in open(os.path.join(at, f), errors="replace"):
                path = line.rstrip("\n")
                listed[os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))] = True
own, seen, npm, others = ("/opt/venv", "/opt/claude-sandbox", "/var/lib/dpkg", "/proc", "/sys", "/dev"), 0, [], []
for at, folders, files in os.walk("/"):
    if os.path.basename(at) == "node_modules":
        for f in folders:
            npm += [f"{f}/{g}" for g in os.listdir(os.path.join(at, f))] if f.startswith("@") else [f]
    if at in ("/proc", "/sys", "/dev", "/var/lib/dpkg"):
        folders[:] = []
        continue
    for f in files:
        path = os.path.join(at, f)
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or path in listed or path.startswith(own) or path == "/.dockerenv":
            continue
        with open(path, "rb") as g:
            elf = g.read(4) == b"\x7fELF"
        if elf or st.st_mode & 0o111:
            others.append(path)
print(json.dumps({"programs": {n: p for n in sys.argv[1:] if (p := shutil.which(n))}, "npm": sorted(set(npm)), "others": others, "pages": os.path.isdir("/opt/claude-sandbox/web/dist"),
                  "debian": [line.split("\t") for line in packages.splitlines()], "python": {d.metadata["Name"]: licence(d) for d in importlib.metadata.distributions()}}))
"""


def passed_on(licence: str) -> bool:
    """Whether a licence, an SPDX expression or a name alone, is among those of licences.json: of `OR` one, of `AND` each."""
    if licence in MAY["licences"]:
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
        return word in MAY["licences"]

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
    for file in [ROOT / "web/package-lock.json", *sorted(ROOT.glob("plugins/*/web/package-lock.json")), *sorted(ROOT.glob("agents/*/web/package-lock.json"))]:
        for path, its in json.loads(file.read_text())["packages"].items():
            if path and not its.get("dev") and not its.get("link"):
                name = path.rpartition("node_modules/")[2]
                found[name] = its.get("license") if isinstance(its.get("license"), str) else MAY["packages"].get(name, "")
    return found


def not_to_be_pushed(image: str) -> list[str]:
    """CI-43: each thing in the image that is not to be passed on."""
    manifests = [json.loads(file.read_text()) for file in sorted(ROOT.glob("agents/*/agent.json"))]
    programs = sorted({manifest[key][0] for manifest in manifests for key in ("signIn", "signedIn") if manifest.get(key)})
    has = json.loads(run("docker", "run", "--rm", "--network", "none", "--user", "0", "--entrypoint", "/opt/venv/bin/python", image, "-I", "-c", INSIDE, *programs, timeout=300))
    found = [f"the agent's program {name} ({path})" for name, path in has["programs"].items()]
    found += [f"the agent's package {name}" for name in sorted({m["npmPackage"] for m in manifests if m.get("npmPackage")} & set(has["npm"]))]
    found += [f"the Debian package {name}, of the section {section}" for name, section in has["debian"] if "/" in section and not section.startswith("main/")]
    for kind, of in (("Python package", {name: licence or MAY["packages"].get(name, "") for name, licence in has["python"].items()}), ("package of the web pages", of_the_pages() if has["pages"] else {}),
                     ("program that is no package's", {path: MAY["programs"].get(path, "") for path in has["others"]})):
        found += [f"the {kind} {name}, under {licence or 'no licence that it or licences.json names'}" for name, licence in sorted(of.items()) if not passed_on(licence)]
    return found


def main() -> None:
    if (there := stack.commit(ROOT)) != COMMIT:
        raise Die(f"the checkout is of {there}, not of the pushed commit {COMMIT}")
    registry = Registry(asked=sys.argv[1:] == ["changed"])
    stack.runtime, stack.pwd, stack.STORES = SimpleNamespace(Runtime=lambda: registry), SimpleNamespace(getpwuid=lambda uid: USER), ()
    with contextlib.redirect_stdout(sys.stderr if registry.asked else sys.stdout):
        stack.build(ROOT)
    if registry.asked:
        print(json.dumps(registry.built))
        return
    if not registry.built:
        return
    if found := not_to_be_pushed(f"{IMAGE}:{COMMIT}"):
        raise Die("the image is not pushed, for it holds what may not be passed on (STK-33, CI-43):" + "".join(f"\n   {one}" for one in found))
    signed_in(("push", f"{IMAGE}:{COMMIT}"))
    ok(f"{IMAGE}:{COMMIT} (pushed)")
    head = run("gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/git/ref/heads/{BRANCH}", "--jq", ".object.sha", env={**os.environ, "GH_TOKEN": TOKEN}).strip()
    if head != COMMIT:  # CI-33
        ok(f"{IMAGE}:main (left where it is: {BRANCH} is at {head} by now)")
        return
    run("docker", "tag", f"{IMAGE}:{COMMIT}", f"{IMAGE}:main")
    signed_in(("push", f"{IMAGE}:main"))
    ok(f"{IMAGE}:main (moved to {COMMIT})")


if __name__ == "__main__":
    try:
        main()
    except Die as e:
        sys.exit(refuse(e, "host_image.py"))
