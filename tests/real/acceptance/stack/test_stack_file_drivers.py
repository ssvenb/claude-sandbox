"""Two drivers in one stack: no driver gets onto another's networks, or into the place of another's or the stack's own container, by a name that its manifest gives (REQUIREMENTS.md: STK-14, STK-30, CMP-14; of the web driver's NET-10,
NET-11; its SECURITY.md: SEC-127, SEC-133). In the compose file that install-host.sh writes on a host of stand-ins (installers.py), from this checkout's web driver and a second one of the test's, `zebra`; and what
tests/unit/test_architecture.py says of a checkout with such a driver (STK-14). What of any driver's manifest is refused: src/broker/tests/acceptance/test_drivers_manifests.py. The web driver's containers by themselves: test_stack_file_web.py."""
import contextlib
import copy
import json
import os
import re
import shutil

import pytest
import yaml
from support.harness import REPO

from acceptance import architecture as arch

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the stand-ins make a user that is not root look like root")
WEB = json.loads((REPO / "drivers/web/driver.json").read_text())


def zebra(containers=None, networks=None) -> dict:
    """The second driver's manifest: a container of the host image on the services' network, or `containers`, and its own `networks`."""
    return {"name": "zebra", "description": "A second driver of the test's.", "containers": containers or {"zebra": {"command": ["main.py"], "networks": ["services"]}}, **({"networks": networks} if networks else {})}


def on(network: str, **how) -> dict:
    """The second driver, with a network of that name that its container is on."""
    return zebra({"zebra": {"command": ["main.py"], "networks": ["services", network]}}, {network: how})


def web(sign_in=None, published=None) -> dict:
    """The web driver's manifest, whose sign-in's or whose published network is another, its sign-in's container on those that it names."""
    m = copy.deepcopy(WEB)
    m["published"]["signIn"]["network"], m["published"]["network"] = sign_in or m["published"]["signIn"]["network"], published or m["published"]["network"]
    m["containers"]["sign-in"]["networks"] = [m["published"]["network"], m["published"]["signIn"]["network"]]
    return m


# {what: (the web driver's manifest, the second one's or None, what the refusal names)}
TAKEN = {
    "a container on the web UI's network, which it opens": (WEB, on("web"), ("zebra", "web")), "a container on the sign-in's network": (WEB, on("signed"), ("zebra", "signed")),
    "the web UI's network declared alone": (WEB, zebra(networks={"web": {}}), ("zebra", "web")), "a container of the web UI's name": (WEB, zebra({"web": {"command": ["main.py"]}}), ("zebra", "web")),
    "a container of a service's name": (WEB, zebra({"sandbox": {"command": ["main.py"]}}), ("zebra", "sandbox")),
}
JOINED = {
    "the sign-in on the network of the web UI and its server": (web(sign_in="web"), None, ("drivers/web/driver.json", "web")),
    "the ports published at the network of the web UI and its server": (web(published="web"), None, ("drivers/web/driver.json", "web")),
    "the ports published at the network of the server and the sign-in": (web(published="signed"), None, ("drivers/web/driver.json", "signed")),
    "the sign-in on another driver's network": (web(sign_in="herd"), on("herd", isolated=True), ("drivers/web/driver.json", "sign-in")),
}


def installed(host, webs: dict, second: dict | None):
    """install-host.sh run from a checkout with these two drivers: (how it ended, the compose file's template as it was rendered, which has the sign-in too (ARCHITECTURE.md, The stack: beside root's stack.py), None: no compose file was written)."""
    host.root()
    root = host.checkout(web=(webs, {}), **({"zebra": (second, {})} if second else {}))
    (root / "src").unlink()  # a link to this checkout's, whose drivers root's program would take
    shutil.copytree(REPO / "src", root / "src", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    done, file = host.install_host("--network-range", "10.77.0.0/16", root=root), host.compose / "compose.yml"
    if not file.is_file():
        return done, None
    [rendered] = [p for p in host.broker.glob("*.yml") if "\nservices:\n" in p.read_text()] or [file]
    return done, yaml.safe_load(rendered.read_text())


def test_CMP_14_NET_10_a_second_driver_with_names_of_its_own_is_beside_the_web_ui_and_on_none_of_its_networks(host):
    """The check itself, and CMP-14, NET-10, NET-11: such a driver is taken: its container on its own network, and each of the web driver's with the members it had, the shared ones isolated."""
    done, file = installed(host, WEB, on("herd"))
    assert done.returncode == 0, done.stdout + done.stderr
    members = {n: {name for name, its in file["services"].items() if n in its["networks"]} for n in ("web", "signed", "front", "herd")}
    assert members == {"web": {"web", "web-server"}, "signed": {"sign-in"}, "front": {"sign-in"}, "herd": {"zebra"}}, members
    assert file["networks"]["web"].get("internal") and file["networks"]["signed"].get("internal"), file["networks"]


@pytest.mark.parametrize("what", [*TAKEN, *JOINED])
def test_NET_10_NET_11_SEC_127_SEC_133_STK_30_a_name_that_joins_what_is_to_be_apart_is_refused_naming_it(host, what):
    """NET-10, NET-11, SEC-127, SEC-133, STK-30, CMP-14: two drivers that declare one network, or one container, or one that is the stack's own; a sign-in or published ports at a network that others share: install-host.sh stops with an error that
    names the driver and the name, and writes no compose file, in which the one would be on the other's network, or in its place."""
    webs, second, named = (TAKEN | JOINED)[what]
    done, file = installed(host, webs, second)
    said = done.stdout + done.stderr
    assert done.returncode != 0 and file is None, f"{what}: install-host.sh ends with {done.returncode}; on `web`: {[n for n, its in file['services'].items() if 'web' in its['networks']]}, isolated: {bool(file['networks']['web'].get('internal'))}"
    assert [line for line in said.splitlines() if all(re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", line) for name in named)], f"{what}: no line names {named}:\n{said[-1500:]}"


# --- STK-14: the check of the repository -------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def checkout(tmp_path_factory):
    return arch.copy_checkout(tmp_path_factory.mktemp("stk14drivers") / "checkout")


@contextlib.contextmanager
def with_drivers(root, webs: dict, second: dict | None):
    file, folder = root / "drivers/web/driver.json", root / "drivers/zebra"
    kept = file.read_text()
    file.write_text(json.dumps(webs))
    if second:
        folder.mkdir()
        (folder / "driver.json").write_text(json.dumps(second))
        (folder / "main.py").write_text('"""The second driver of the test\'s."""\n')
    try:
        yield
    finally:
        file.write_text(kept)
        shutil.rmtree(folder, ignore_errors=True)


def test_STK_14_the_check_passes_with_a_second_driver_whose_names_are_its_own(checkout):
    with with_drivers(checkout, WEB, on("herd")):
        verdict = arch.run_check(checkout)
    assert verdict.code == 0, f"the check itself:\n{verdict.out[-2500:]}"


@pytest.mark.parametrize("what", ["a container on the web UI's network, which it opens", "the web UI's network declared alone", "a container of the web UI's name", "a container of a service's name",
                                  "the sign-in on the network of the web UI and its server"])
def test_STK_14_the_check_fails_where_two_drivers_share_a_name_or_the_sign_in_is_on_the_web_uis_network(checkout, what):
    """STK-14, CMP-14: tests/unit/test_architecture.py does not hold the file against the manifests merged as root's program merges them, where the last one wins: it fails, naming the network or the container."""
    webs, second, (_, name) = (TAKEN | JOINED)[what]
    with with_drivers(checkout, webs, second):
        verdict = arch.run_check(checkout)
    assert verdict.code != 0, f"STK-14: {what}: the check passes"
    assert [line for line in verdict.out.splitlines() if re.search(r"network|container", line) and re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", line)], f"STK-14: {what}: no line names {name}:\n{verdict.out[-2500:]}"
