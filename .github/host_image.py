#!/usr/bin/env python3
"""The sandbox's host image, built and pushed to GitHub's container registry (REQUIREMENTS.md, "Tests in CI": CI-32, CI-33, CI-35,
CI-37, CI-40 to CI-42; SECURITY.md: CI-38, CI-39). Run by tests.yml's job host-image alone, on a push to the default branch whose
other jobs have succeeded (CI-34, CI-36), in a checkout of the pushed commit.

    GH_TOKEN     the run's own GITHUB_TOKEN: signs in to the registry and asks GitHub for the branch's head; the build never has it

What the image is made of, its digest and whether that is another than the last one's are install.sh's own code
(src/orchestration/host/stack.py's build), with what is the machine's put aside: the registry stands where the runtime port does, a
user of nobody's for whoever runs this, and no certificate authorities. The standard library alone."""
import json
import os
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
        options = [word for flag, given in (("--build-arg", args["args"]), ("--label", args["labels"])) for k, v in given.items() for word in (flag, f"{k}={v}")]
        status = subprocess.run(["docker", "build", "--platform", "linux/amd64", "--provenance=false", "--tag", f"{IMAGE}:{COMMIT}", *options, args["context"]]).returncode
        self.built = status == 0
        return status


def main() -> None:
    if (there := stack.commit(ROOT)) != COMMIT:
        raise Die(f"the checkout is of {there}, not of the pushed commit {COMMIT}")
    registry = Registry()
    stack.runtime, stack.pwd, stack.STORES = SimpleNamespace(Runtime=lambda: registry), SimpleNamespace(getpwuid=lambda uid: USER), ()
    stack.build(ROOT)
    if not registry.built:
        return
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
