"""What root's program takes of the drivers' manifests for the stack's compose file (SECURITY.md: SEC-146): from one that would put a container on another's network or in its place, open a network that two share, or hand the
sign-in's files to another, it writes none. By install-host.sh, on a host of stand-ins (installers.py), from a checkout whose drivers are the stand-ins of tests/stubs/drivers: `a-published-driver`, whose program and server share
`pages`, its server and its sign-in `signed`, and whose sign-in is published at `front`; and `a-driver`, with a container of its name. Each case changes one thing."""
import copy
import json
import os
import re
import shutil

import pytest
from support.harness import REPO
from support.standins import A_DRIVER, A_PUBLISHED_DRIVER, DRIVERS

from acceptance.conftest import host  # noqa: F401  the fixture, by name

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the stand-ins make a user that is not root look like root")
BOTH = {name: json.loads((DRIVERS / name / "driver.json").read_text()) for name in (A_DRIVER, A_PUBLISHED_DRIVER)}
INNER, SIGNED, FRONT = "pages", "signed", "front"  # the published driver's networks
IMAGE = "registry.example.com/other:v1@sha256:" + "1" * 64


def beside(network: str, **how):
    """The other driver declares this network, and its container is on it."""
    def change(m):
        m[A_DRIVER]["networks"] = {network: how}
        m[A_DRIVER]["containers"][A_DRIVER]["networks"] = ["services", network]
    return change


def declares(network: str):
    def change(m):
        m[A_DRIVER]["networks"] = {network: {}}
    return change


def named(container: str):
    """The other driver's container has this name."""
    def change(m):
        m[A_DRIVER]["containers"] = {container: m[A_DRIVER]["containers"][A_DRIVER]}
    return change


def on(driver: str, container: str, *networks: str):
    def change(m):
        m[driver]["containers"][container]["networks"] = list(networks)
    return change


def with_ports_at(front: str, signed: str):
    """The published driver's two outer networks are these, and its sign-in is on them."""
    def change(m):
        its = m[A_PUBLISHED_DRIVER]
        its["published"]["network"], its["published"]["signIn"]["network"] = front, signed
        its["containers"]["sign-in"]["networks"] = list(dict.fromkeys((front, signed)))
    return change


def published(where: str, name: str | None):
    """The published driver's `published` has this name at that place (`signIn.network`), None: it leaves it out."""
    def change(m):
        *within, last = where.split(".")
        its = m[A_PUBLISHED_DRIVER]["published"]
        for part in within:
            its = its[part]
        its.pop(last) if name is None else its.update({last: name})
    return change


def another(driver: str, **its):
    """One container more of this driver's, `more`, whose network `herd`, where it is on it, is this driver's own."""
    def change(m):
        m[driver]["containers"]["more"] = its
        if "herd" in its["networks"]:
            m[driver].setdefault("networks", {}).setdefault("herd", {})
    return change


def all_of(*changes):
    def change(m):
        for one in changes:
            one(m)
    return change


def open_(network: str, how=None):
    def change(m):
        m[A_PUBLISHED_DRIVER]["networks"][network] = how or {}
    return change


def published_too(m):
    """The other driver is published as well, by containers and networks of names of its own."""
    its = json.loads(json.dumps(m[A_PUBLISHED_DRIVER]).replace('"a-published-driver', '"second').replace('"a-server"', '"second-server"').replace('"sign-in"', '"second-sign-in"').replace("@PAGES@", "@INNER@"))
    for was, now in ((INNER, "inner"), (SIGNED, "between"), (FRONT, "outer")):
        its = json.loads(json.dumps(its).replace(f'"{was}"', f'"{now}"'))
    m[A_DRIVER] = {**m[A_DRIVER], **{key: its[key] for key in ("containers", "networks", "published")}}


HANDED = {"key": "/run/tls.key", "settings": "/run/settings.cfg", "certificate": "/run/tls.crt"}
# {what is wrong: (the change, what the error names of it)}
WRONG = {
    # a name of another's, or of the stack's own
    **{f"another driver on the network {n}, {what}": (beside(n, **how), n) for n in (INNER, SIGNED, FRONT) for what, how in (("open", {}), ("isolated", {"isolated": True}))},
    **{f"another driver that declares the network {n} alone": (declares(n), n) for n in (INNER, SIGNED)},
    **{f"a network of the name {n}": (declares(n), n) for n in ("services", "uid", "gid", "beside")},  # the last three: what root's program puts into the template stands in it by these names (@UID@, @GID@, @BESIDE@)
    **{f"another driver's container of the name {n}": (named(n), n) for n in (A_PUBLISHED_DRIVER, "a-server", "sign-in")},
    **{f"a container of the name {n}, the stack's own": (named(n), n) for n in ("sandbox", "credentials", "jobs", "sweep")},
    # the networks that a container is on
    "a container on another driver's network that its own does not declare": (on(A_DRIVER, A_DRIVER, "services", INNER), "networks"),
    "a container of the driver's own image on the services' network": (another(A_DRIVER, image=IMAGE, networks=["services"]), "more"),
    "a network that two containers share with a way out": (open_(INNER), INNER), "the sign-in's with a way out": (open_(SIGNED), SIGNED),
    "two containers of another driver on an open network": (all_of(beside("herd"), another(A_DRIVER, command=["main.py"], networks=["services", "herd"])), "herd"),
    # the published driver's three
    "two published drivers": (published_too, "published"),
    "the sign-in on the network of the program and its server": (with_ports_at(FRONT, INNER), INNER), "the ports published at the network of the program and its server": (with_ports_at(INNER, SIGNED), INNER),
    "one network for the ports and for the sign-in": (with_ports_at(SIGNED, SIGNED), SIGNED), "the sign-in's network declared by another driver": (all_of(beside("herd", isolated=True), with_ports_at(FRONT, "herd")), "sign-in"),
    "the program on the sign-in's network too": (on(A_PUBLISHED_DRIVER, A_PUBLISHED_DRIVER, "services", INNER, SIGNED), A_PUBLISHED_DRIVER), "the published container on the ports' network": (on(A_PUBLISHED_DRIVER, "a-server", INNER, FRONT), "a-server"),
    "the sign-in on the program's network too": (on(A_PUBLISHED_DRIVER, "sign-in", FRONT, SIGNED, INNER), "sign-in"),
    **{f"one more container on {n}": (another(A_PUBLISHED_DRIVER, command=["main.py"], networks=["services", n]), n if n == FRONT else "more") for n in (INNER, SIGNED, FRONT)},
    **{f"`published` with a name at {where} that the manifest does not have": (published(where, "nowhere"), "nowhere") for where in ("asks", "container", "network", "signIn.container", "signIn.network")},
    **{f"`published` without {where}": (published(where, None), where.split(".")[-1]) for where in ("asks", "container", "network", "signIn", "signIn.container", "signIn.network")},
    "the published container as its own sign-in": (published("signIn.container", "a-server"), "a-server"),
    # the sign-in's files
    **{f"another driver's container is handed the {what}": (another(A_DRIVER, image=IMAGE, networks=["herd"], handed={what: at}), "more") for what, at in HANDED.items()},
    "the published container is handed the sign-in's key": (lambda m: m[A_PUBLISHED_DRIVER]["containers"]["a-server"].update(handed={"key": HANDED["key"]}), "a-server"),
    "one more container of the published driver's is handed the settings": (another(A_PUBLISHED_DRIVER, image=IMAGE, networks=["herd"], handed={"settings": HANDED["settings"]}), "more"),
}


def installed(host, manifests: dict, name: str):  # noqa: F811
    """install-host.sh run from a checkout with these drivers: how it ended."""
    root = host.checkout(name, **{driver: (its, {}) for driver, its in manifests.items()})
    (root / "src").unlink()  # a link to this checkout's, whose drivers root's program would take
    shutil.copytree(REPO / "src", root / "src", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    return host.install_host("--network-range", "10.77.0.0/16", root=root)


@pytest.mark.parametrize("what", WRONG)
def test_SEC_146_a_manifest_that_opens_what_is_to_be_apart_writes_no_compose_file_and_is_named(host, what):  # noqa: F811
    """SEC-146: install-host.sh stops with exit status 1 and an error that names the manifest and what in it is wrong; the compose file that was there is as it was."""
    change, of_it = WRONG[what]
    host.root()
    first = installed(host, BOTH, "good")
    assert first.returncode == 0, f"the check itself: {first.stdout + first.stderr}"
    file = host.compose / "compose.yml"
    before = file.read_bytes()
    manifests = copy.deepcopy(BOTH)
    change(manifests)
    assert manifests != BOTH, "the check itself: nothing changed"
    done = installed(host, manifests, "wrong")
    said = done.stdout + done.stderr
    assert done.returncode == 1, f"SEC-146: {what}: exit status {done.returncode}:\n{said[-600:]}"
    assert file.read_bytes() == before, f"SEC-146: {what}: the compose file is another"
    assert "Traceback" not in said, f"SEC-146: {what}: no error message but a traceback:\n{said[-900:]}"
    manifest = "|".join(f"drivers/{re.escape(name)}/driver\\.json" for name in manifests)
    assert [line for line in said.splitlines() if re.search(manifest, line) and re.search(rf"(?<![\w-]){re.escape(of_it)}(?![\w-])", re.sub(manifest, "", line))], \
        f"SEC-146: {what}: no line names the manifest and `{of_it}`:\n{said[-900:]}"


def test_SEC_146_the_stand_in_drivers_as_they_are_are_taken(host):  # noqa: F811
    """The check itself: these two manifests, whose names are their own, are in the compose file's template as it was rendered beside root's stack.py (ARCHITECTURE.md, The stack), the sign-in too, which the compose file has with its option alone (STK-35)."""
    host.root()
    done = installed(host, BOTH, "good")
    assert (host.compose / "compose.yml").is_file(), done.stdout + done.stderr
    said = "\n".join(file.read_text() for file in host.broker.glob("*.yml"))
    assert done.returncode == 0 and all(f"\n  {name}:\n" in said for name in (A_DRIVER, A_PUBLISHED_DRIVER, "a-server", "sign-in", INNER, SIGNED, FRONT)), done.stdout + done.stderr


def test_SEC_146_a_first_install_with_such_a_manifest_leaves_no_compose_file(host):  # noqa: F811
    """SEC-146: where there is none yet, there is none afterwards, not an empty one or a part of one either."""
    host.root()
    manifests = copy.deepcopy(BOTH)
    beside(INNER)(manifests)
    done = installed(host, manifests, "wrong")
    assert done.returncode == 1 and not list(host.compose.glob("**/*.yml*")), f"SEC-146: exit status {done.returncode}, {list(host.compose.glob('**/*'))}:\n{(done.stdout + done.stderr)[-600:]}"


def test_SEC_146_the_authorities_to_trust_are_no_file_of_the_sign_ins_alone(host):  # noqa: F811
    """The check itself: SEC-146 names the settings, the certificate and the key; the authorities another container may be handed too."""
    host.root()
    manifests = copy.deepcopy(BOTH)
    another(A_DRIVER, image=IMAGE, networks=["herd"], handed={"authorities": "/run/authorities.crt"})(manifests)
    done = installed(host, manifests, "good")
    assert done.returncode == 0 and "/run/authorities.crt" in (host.compose / "compose.yml").read_text(), done.stdout + done.stderr
