"""A host of the test's own (web_stack.py) that installs the sandbox out of a release's archive, with a registry of its own in ghcr.io's place (REQUIREMENTS.md › Installation and running: the versions; › The services' containers: STK-05, STK-47): what CI does for a release is done there, by CI's own archive.py and by the product's own recipes.

    Released()
      .build()               first, while ghcr.io is the real one, from which the recipes take a base: each image built from the clone, under names that the stack does not go by; the clone, `.clone`, is root's from then on
      .registry()            ghcr.io is this host's own from now on: Docker there takes its name for this machine's and trusts its certificate; `.away()` and `.back()`: it does not answer, and does again; `.ghcr(real)`: whether the name leads to the real one, or to this machine
      .release(version, change=None)   CI's release of that version (CI-49): the images as they were built where it is the first, else each with a label more, as a minor's are others; `change`, a shell command run in the clone first; the tags X.Y.Z and X.Y; the archive, unpacked as NAME does it: `.checkout` is its folder, `.folders` {version: folder}
      .bugfix(version, *images)        the tags X.Y.Z and X.Y of a bugfix for which these images alone are others
      .owner                 the registry's part of an image's name; `.id_of(image, tag)`: the ID of the image that the registry has under that tag; `.manifest(image, tag)`: its digest and manifest
    images_run(host)         {container of the stack: the ID of the image that it runs}
    since(host)              {container of the stack: (its ID, when it was started)}: that nothing was made or started anew"""
from __future__ import annotations

import json
import re
import shlex
import time

from acceptance import stack_host
from acceptance.stack_host import NAME
from acceptance.stack_stub import BUILT
from real.acceptance.stack.web_stack import WebHost

REGISTRY = "cs-test-registry"
TRUST = f"""set -e
mkdir -p /root/registry /etc/docker/certs.d/ghcr.io
openssl req -x509 -newkey rsa:2048 -nodes -keyout /root/registry/key -out /root/registry/crt -days 3 -subj /CN=ghcr.io -addext subjectAltName=DNS:ghcr.io 2>/dev/null
cp /root/registry/crt /etc/docker/certs.d/ghcr.io/ca.crt
docker pull --quiet registry:2 >/dev/null
docker run --detach --name {REGISTRY} --publish 127.0.0.1:443:5000 --volume /root/registry:/its:ro --env REGISTRY_HTTP_TLS_CERTIFICATE=/its/crt --env REGISTRY_HTTP_TLS_KEY=/its/key registry:2 >/dev/null
echo 127.0.0.1 ghcr.io >>/etc/hosts
"""
# Each image as install.sh builds it in a clone (STK-39), by the product's own code, with Docker where the runtime port stands: what .github/images.py does in CI.
BUILDS = """import subprocess, sys
from pathlib import Path
from types import SimpleNamespace
root = Path(sys.argv[1])
sys.path.insert(0, str(root / "src"))
from orchestration.host import stack
class Docker:
    def ask(self, op, args):
        return []
    def attached(self, op, args):
        given = [w for flag, its in (("--build-arg", args["args"]), ("--label", args["labels"])) for k, v in its.items() for w in (flag, f"{k}={v}")]
        return subprocess.run(["docker", "build", "--quiet", "--provenance=false", *(["--target", args["target"]] if args.get("target") else []), "--tag", args["name"], *given, args["context"]]).returncode
stack.runtime, stack.STORES = SimpleNamespace(Runtime=Docker), ()
for image in sys.argv[2:]:
    stack.build(root, image)
"""


class Released(WebHost):
    def __init__(self, pages: str = "small"):
        super().__init__(pages)
        try:
            self.clone, self.folders = self.checkout, {}
            owners = set(re.findall(r"ghcr\.io/[a-z0-9-]+", self.sh(f"cat {shlex.quote(self.clone)}/src/broker/compose.yml")))
            assert len(owners) == 1, f"STK-05, SEC-122: the compose file's template names as the images' registry {sorted(owners)}"
            [self.owner] = owners
        except BaseException:
            self.close()
            raise

    def build(self) -> None:
        self.sh(f"mv {shlex.quote(self.clone)} /root/the-clone && chown -R root: /root/the-clone")
        self.clone = "/root/the-clone"
        self.commit = self.sh(f"git -C {self.clone} rev-parse HEAD").strip()
        self.sh(shlex.join(["python3", "-I", "-", self.clone, *BUILT]), input=BUILDS, timeout=1500)
        for image in BUILT:
            self.sh(f"docker tag {image} cs-test-of-ci/{image} && docker image rm {image}")

    def ghcr(self, real: bool) -> None:
        self.sh("sed '/ghcr.io/d' /etc/hosts >/tmp/hosts && cat /tmp/hosts >/etc/hosts" + ("" if real else " && echo 127.0.0.1 ghcr.io >>/etc/hosts"))
        time.sleep(6)  # Docker's daemon keeps what it has read there for 5 s

    def registry(self) -> None:
        self.sh(TRUST, timeout=600)
        # Docker's daemon goes by the /etc/hosts of some seconds ago: nothing is pushed before a pull of an image that nobody has was asked of the test's registry, as that one's log says.
        ours = lambda: self.run(f"docker pull ghcr.io/cs-test/is-it-ours:1; docker logs {REGISTRY} 2>&1 | grep -q cs-test/is-it-ours").status == 0  # noqa: E731
        assert self.until(ours, 60, 1), "the check itself: Docker does not take the test's registry for ghcr.io"

    def away(self) -> None:
        self.docker("stop", "--time", "1", REGISTRY)

    def back(self) -> None:
        self.docker("start", REGISTRY)
        assert self.until(lambda: self.run("curl -fsSk https://ghcr.io/v2/ >/dev/null").status == 0, 30), "the check itself: the test's registry does not answer"

    def pushed(self, what: str, image: str, *tags: str) -> None:
        for tag in tags:
            self.sh(f"docker tag {what} {self.owner}/{image}:{tag} && docker push --quiet {self.owner}/{image}:{tag}", timeout=600)
            self.docker("image", "rm", f"{self.owner}/{image}:{tag}")  # what the machine has it is to have fetched: a tag that the stack runs by is the stack's command's to set anew

    def another(self, image: str, version: str) -> str:
        """An image that is the newest one with a label more: its name there."""
        name = f"cs-test-of-ci/{image}"
        self.sh(f"printf 'FROM {name}\\nLABEL of-the-release={version}\\n' | docker build --quiet --provenance=false --tag {name} -")
        return name

    def bugfix(self, version: str, *images: str) -> None:
        kept = self.kept_tags()
        for image in BUILT:
            self.pushed(self.another(image, version) if image in images else f"cs-test-of-ci/{image}", image, version, version.rpartition(".")[0])
        self.keep_tags(kept)

    def kept_tags(self) -> dict:
        """{the name with a registry's by which this machine has an image: its ID}: what a release made here is not to change: the machine knows of one when it asks."""
        return dict(line.split() for line in self.docker("image", "ls", "--no-trunc", "--filter", f"reference={self.owner}/*", "--format", "{{.Repository}}:{{.Tag}} {{.ID}}").splitlines() if "<none>" not in line)

    def keep_tags(self, kept: dict) -> None:
        for name, its in kept.items():
            self.docker("tag", its, name)

    def release(self, version: str, change: str | None = None) -> str:
        kept = self.kept_tags()
        if change:
            self.sh(f"cd {self.clone} && {change}")
        self.sh(f"cd {self.clone} && git add -A && git -c user.name=n -c user.email=n@x commit -q --allow-empty -m {version}")
        for image in BUILT:
            self.pushed(self.another(image, version) if self.folders else f"cs-test-of-ci/{image}", image, version, version.rpartition(".")[0])
        self.keep_tags(kept)
        self.sh(f"rm -rf /tmp/of-it && mkdir /tmp/of-it && cd {self.clone} && python3 -I .github/archive.py make /tmp/of-it/claude-sandbox.tar.gz {version} && chown -R {NAME} /tmp/of-it")
        self.sh("mkdir -p ~/downloaded && tar -xzf /tmp/of-it/claude-sandbox.tar.gz -C ~/downloaded", user=NAME)
        self.checkout = self.folders[version] = f"{stack_host.HOME}/downloaded/claude-sandbox-{version}"
        return self.checkout

    def manifest(self, image: str, tag: str) -> tuple[str, dict]:
        """(its digest, the manifest) that the registry has under that tag."""
        said = self.sh(f"curl -fsSki -H 'Accept: application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.manifest.v1+json' https://ghcr.io/v2/{self.owner.partition('/')[2]}/{image}/manifests/{tag}")
        head, _, body = said.replace("\r\n", "\n").partition("\n\n")
        return re.search(r"(?im)^docker-content-digest: (\S+)$", head)[1], json.loads(body)

    def id_of(self, image: str, tag: str) -> str:
        return self.manifest(image, tag)[1]["config"]["digest"]


def images_run(host) -> dict:
    return {name: host.service(name)["Image"] for name in host.ids()}


def since(host) -> dict:
    return {name: (its["Id"], its["State"]["StartedAt"]) for name in host.ids() if (its := host.service(name))}
