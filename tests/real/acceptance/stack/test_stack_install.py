"""What install.sh does of the services' stack, and in which order (REQUIREMENTS.md › Services › The services' containers: STK-05, STK-06, STK-09, STK-15, STK-16, STK-21, STK-28, STK-30, STK-38, STK-39; ›
Service daemons: SVC-05; › Image build: INST-135; › Jobs: JOB-03), for stage 4, steps 5.3, 5.6 and 5.7 of stage 5 and step 6.3 of stage 6, over a host of stand-ins (installers.py) whose Docker broker and services are
stack_stub.py's: every request the broker had is known there, so what is done before it stops is too. From a clone of the repository (`user`), where it builds the images, and out of a release's archive (`unpacked`), whose file
`release`, the version, says that it is one, where it builds none and says nothing of the images: which they are the compose file says. What it hands over besides: test_stack_options.py. The same on a real Docker: test_stack.py, test_stack_archive.py."""
import json
import os
import re
import ssl
import subprocess
import sys
import time

import pytest
from support.harness import REPO

from acceptance.installers import EXECUTOR_UNIT, SWEEP_UNITS, calls, tree
from acceptance.services import EXECUTORS_LINES, where_to_look
from acceptance.stack_stub import DRIVERS_IMAGE, IN_THE_STACK, OF_THE_SANDBOX, RUNS_IMAGE, SERVICES_IMAGE, template_version, texts

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")
UNITS = [*(f"claude-sandbox-{n}.service" for n in IN_THE_STACK), EXECUTOR_UNIT, *sorted(SWEEP_UNITS)]  # what no installation registers
CHANGES = ("image.build", "image.remove", "stack.up", "stack.restart")
STATE, WORKSPACES, DATA = ".local/state/claude-sandbox", ".agent-workspaces", ".local/share/claude-sandbox"


STORES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem", "/etc/ssl/cert.pem")  # where systems keep the authorities they trust (STK-16)


def builds(user) -> list[str]:
    """Which images the last install.sh had the broker build, in their order."""
    return [b["args"]["tag"].partition(":")[0] for b in user.stack.built]


def built(user, image: str) -> dict:
    """The one build of that image the last install.sh had the broker do."""
    found = [b for b in user.stack.built if b["args"]["tag"].partition(":")[0] == image]
    assert len(found) == 1, f"STK-39: install.sh had {image} built {len(found)} times: {builds(user)}"
    return found[0]


CERTIFICATE = re.compile(rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", re.S)


def is_the_store(text: str) -> bool:
    """Whether that is this machine's certificate authorities, as the host's (STK-16): the same text, or, where the store holds some in DER, each of its certificates as PEM (STK-45)."""
    found = next((p for p in STORES if os.path.isfile(p)), None)
    assert found, "the check itself: this machine has no store"
    with open(found, "rb") as file:
        its = file.read()
    if b"\0" not in its:
        return text.strip() == its.decode(errors="replace").strip()
    there, handed = ({ssl.PEM_cert_to_DER_cert(c.decode()) for c in CERTIFICATE.findall(of)} for of in (its, text.encode()))
    left = CERTIFICATE.sub(b"", its)
    for der in handed:
        left = left.replace(der, b"")
    return there <= handed and "\0" not in text and b"\0" not in left


@pytest.fixture
def unpacked(host):
    """The host of `user`, whose checkout is what the archive of a release of this repository is unpacked to."""
    host.session()
    archive, there = host.tmp / "claude-sandbox.tar.gz", host.tmp / "unpacked"
    made = subprocess.run([sys.executable, "-I", REPO / ".github/archive.py", "make", archive, "0.1.3"], capture_output=True, text=True)
    assert made.returncode == 0, f"{made.stderr}"
    there.mkdir()
    subprocess.run(["tar", "-xzf", archive, "-C", there], check=True)
    [host.root_] = there.iterdir()
    (host.root_ / ".venv").symlink_to(REPO / ".venv")
    host.stack.template = template_version(host.root_) or 1

    def go(*args, **env):
        host.stack.asked.clear()
        host.stack.built.clear()
        return host.install(*args, root=host.root_, env=env)
    host.go = go
    return host


def ok(done):
    assert done.returncode == 0, f"exit status {done.returncode}\n{done.stdout[-1500:]}{done.stderr[-2500:]}"
    return done


def stops(done, *named) -> str:
    """install.sh stopped with exit status 1 and one message that names all of `named`."""
    assert done.returncode == 1, f"exit status {done.returncode}, not 1\n{done.stdout[-1500:]}{done.stderr[-2500:]}"
    _, mark, said = done.stderr.rpartition("❌ install.sh: ")
    assert mark and all(n in said for n in named), f"no message naming {named}:\n{done.stderr[-2500:]}"
    return said


# --- STK-05, STK-06: out of the archive ----------------------------------------------------------------------------------------------------------------

def test_STK_06_STK_28_out_of_the_archive_it_builds_nothing_and_says_nothing_of_the_images(unpacked):
    """STK-05, STK-06, STK-28, SEC-122: no image is built and none is asked for; `stack.up` is asked for once, on the stack's own socket (SEC-123), and none of the options says which image a container runs, so that an older archive's brings none back; it ends well, with nothing made in the home (STK-21)."""
    done = ok(unpacked.go())
    asked = [a for a in unpacked.stack.asked if a["op"] in CHANGES]
    assert [a["op"] for a in asked] == ["stack.up"], f"STK-06: {[a['op'] for a in asked]}\n{done.stdout[-1500:]}"
    its = json.dumps({k: v for k, v in asked[0]["args"].items() if k not in ("environment", "flags", "authorities")})
    assert "images" not in asked[0]["args"] and "sha256:" not in its and "ghcr.io" not in its and "0.1.3" not in its, f"STK-28: {its[:1500]}"
    assert not (unpacked.home / STATE).exists(), "STK-21"


def test_STK_06_a_stack_that_does_not_come_up_stops_it_with_what_docker_says(unpacked):
    """STK-06: `stack.up` answers with the kind `failed`, Docker's message in it, here of an image that cannot be fetched: exit status 1 and that message; nothing is built in its place."""
    unpacked.stack.fails["stack.up"] = {"error": f"the image {RUNS_IMAGE} cannot be fetched: dial tcp: i/o timeout"}
    stops(unpacked.go(), RUNS_IMAGE, "i/o timeout")
    assert not unpacked.stack.built, f"STK-06: built were {builds(unpacked)}"


def test_STK_16_STK_28_the_hosts_authorities_are_handed_over(unpacked):
    """STK-16, STK-28: one of the options is what the host's system store holds as install.sh runs."""
    ok(unpacked.go())
    [args] = [a["args"] for a in unpacked.stack.asked if a["op"] == "stack.up"]
    assert [t for t in texts(args) if isinstance(t, str) and is_the_store(t)], f"STK-16: no option has the host's store: {sorted(args)}"


# --- STK-39, STK-06, STK-30: from a clone ----------------------------------------------------------------------------------------------------------------

def test_STK_39_STK_06_in_a_clone_it_builds_the_three_images_then_brings_the_stack_up(user):
    """STK-39, STK-06: with no image yet: the broker is asked for one build of each of the three (this clone's drivers have no image of their own; the web server's: test_web_options.py), each from a context whose recipe is its Dockerfile, and then for `stack.up`, with nothing among the
    options that says which image a container runs (STK-28), and with the host's authorities (STK-16). No image of the agent's is built or removed; in the home install.sh makes nothing of what the services keep (STK-21)."""
    ok(user.go())
    asked = [a for a in user.stack.asked if a["op"] in CHANGES]
    assert sorted(builds(user)) == sorted(OF_THE_SANDBOX) and [a["op"] for a in asked] == [*["image.build"] * 3, "stack.up"], f"STK-39: {[a['op'] for a in asked]}, {builds(user)}"
    assert all("Dockerfile" in built(user, image)["context"] for image in OF_THE_SANDBOX)
    assert "sha256:" not in json.dumps({k: v for k, v in asked[-1]["args"].items() if k not in ("environment", "flags")}), f"STK-28: {sorted(asked[-1]['args'])}"
    assert "images" not in asked[-1]["args"], "STK-28, SEC-122: an option says which image a container runs"
    assert [t for t in texts(asked[-1]["args"]) if isinstance(t, str) and is_the_store(t)], f"STK-16: no option has the host's store: {sorted(asked[-1]['args'])}"
    assert "mounts" not in asked[-1]["args"] and {"certificates", "environment"} <= set(asked[-1]["args"]), f"STK-28: {sorted(asked[-1]['args'])}"
    there = sorted(p.name for p in (user.home / STATE).rglob("*"))
    assert not there and not (user.home / WORKSPACES).exists() and not (user.home / DATA).exists(), f"STK-21: made in the home: {there}"


@pytest.mark.parametrize("image", OF_THE_SANDBOX)
def test_STK_39_STK_40_an_image_is_built_from_the_clone_less_what_no_image_is_to_have(user, image):
    """STK-39, STK-40, STK-16, CMP-13: the build context has the host's certificates, which the recipe copies nowhere: only a RUN that mounts them for itself names them; nothing of .git, no tests, no file of variables, no private key, though they lie in the clone; nothing that names the user or their home."""
    (user.root_ / ".git").mkdir()
    (user.root_ / ".git/config").write_text("of-the-repository")
    for name in (".env", "plugins/github/.env.local", "plugins/github/app.private-key.pem"):
        (user.root_ / name).write_text("SECRET=of-the-user")
    (user.root_ / "plugins/github/tests").mkdir()
    (user.root_ / "plugins/github/tests/test_x.py").write_text("SECRET")
    ok(user.go())
    its = built(user, image)
    texts_ = {n: t for n, t in its["files"].items() if t is not None}
    assert not [n for n, t in texts_.items() if b"of-the-user" in t or b"of-the-repository" in t or n.endswith("tests/test_x.py")], "STK-39: a secret, .git or the tests are in the context"
    held = [n for n, t in texts_.items() if is_the_store(t.decode(errors="replace"))]
    assert held, "STK-39, STK-16: the host's certificates are not in the context: nothing behind a proxy that opens TLS is fetched"
    recipe = re.sub(r"(?m)^\s*#.*\n", "", texts_["Dockerfile"].decode()).replace("\\\n", " ")
    folder = held[0].partition("/")[0]
    whose = re.compile(rf"(?<![\w-]){re.escape(folder)}(?![\w.-])")  # not Debian's own ca-certificates
    named = [line.strip() for line in recipe.splitlines() if whose.search(line)]
    assert named and all(re.match(r"RUN\s+(--\S+\s+)*--mount=type=bind,", line) for line in named), f"STK-39: the certificates may be in a layer: {named}"
    fetching = [line.strip()[:120] for line in recipe.splitlines() if re.match(r"\s*RUN\b", line) and re.search(r"\b(apt-get (update|install)|uv sync|curl|npm ci)\b", line) and not whose.search(line)]
    assert not fetching, f"STK-39: these steps fetch something and check nobody against the host's authorities: {fetching}"
    whole = [line for line in recipe.splitlines() if re.match(r"\s*(COPY|ADD)\s+(--(?!from)\S+\s+)*\.?/?\s", line)]
    assert not whole, f"STK-39: the whole context is copied, the certificates with it: {whole}"
    given = json.dumps(its["args"]).encode() + b"".join(t for n, t in texts_.items() if n not in held)
    assert str(user.home).encode() not in given and str(user.root_).encode() not in given, "STK-40: a directory of the user's is in it"


def change(path: str, text: str = "\n# changed\n"):
    def it(root):
        with (root / path).open("a") as file:
            file.write(text)
    return it


def package(root):
    manifest = root / "plugins/vpn/plugin.json"
    found = json.loads(manifest.read_text())
    manifest.write_text(json.dumps({**found, "hostPackages": [*found.get("hostPackages", []), "hello"]}))


# {what of the clone is changed: (how, the images that are built for it: STK-38)}; the services' image has the plugins' files, as what the agents' images are built from, and the drivers' their manifests.
CHANGED = {"a service's code": (change("src/services/credentials/host/daemon.py"), {SERVICES_IMAGE}), "a job's of the driver interface": (change("src/interfaces/driver/host/executor.py"), {RUNS_IMAGE}), "a driver's code": (change("drivers/a/main.py"), {DRIVERS_IMAGE}), "the code of a driver that has no container": (change("drivers/b/b.sh"), set()),
           "a plugin's code": (change("plugins/vpn/plugin.py"), {SERVICES_IMAGE, RUNS_IMAGE}), "a plugin's hostPackages": (package, set(OF_THE_SANDBOX)), "what all of them share": (change("src/common/host/__init__.py"), set(OF_THE_SANDBOX)),
           "the agent's recipe": (change("Dockerfile"), {SERVICES_IMAGE}), "nothing but the files' times": (lambda root: [os.utime(f) for f in (root / "src").rglob("*.py")], set()),
           "tests and a document": (lambda root: [((root / p).parent.mkdir(parents=True, exist_ok=True), (root / p).write_text("x")) for p in ("src/services/tests/unit/test_new.py", "plugins/vpn/tests/unit/test_new.py", "drivers/a/tests/unit/test_new.py", "src/broker/README.md", "plugins/vpn/README.md")], set()),
           "root's program": (change("src/broker/stack.py"), set())}


@pytest.mark.parametrize("what", CHANGED)
def test_STK_39_STK_38_an_image_of_the_same_inputs_is_kept_and_one_of_others_is_built(user, what):
    """STK-39, STK-38, STK-06, INST-25: run again: each image is built anew where something it is built from has changed, and no other. Each run brings the stack up: only root's program knows what of it is to be made anew."""
    ok(user.go())
    how, wanted = CHANGED[what]
    how(user.root_)
    ok(user.go())
    assert set(builds(user)) == wanted and len(builds(user)) == len(wanted) and user.stack.ops("stack.up") == ["stack.up"], f"STK-39: after a change of {what} built were {builds(user)}"


def test_STK_38_each_manifests_host_packages_are_installed_in_the_runs_image_and_in_no_other(user):
    """STK-38: each Debian package a plugin's or an agent's manifest names in `hostPackages` is in the build of the runs' image: openssh-client (gcp-vm), openconnect (vpn), openssl (ca-certs), and one of an agent's; the last is in no other image's recipe or arguments."""
    declared = {}
    for file in [*sorted(user.root_.glob("plugins/*/plugin.json")), *sorted(user.root_.glob("agents/*/agent.json"))]:
        declared[file.parent.name] = json.loads(file.read_text()).get("hostPackages", [])
    assert "openssh-client" in declared["gcp-vm"] and "openconnect" in declared["vpn"] and "openssl" in declared["ca-certs"], f"the check itself: {declared}"
    agent = user.root_ / "agents/deepseek/agent.json"
    agent.write_text(json.dumps({**json.loads(agent.read_text()), "hostPackages": ["package-of-an-agent"]}))
    ok(user.go())
    given = {image: built(user, image)["files"]["Dockerfile"].decode() + json.dumps(built(user, image)["args"]) for image in OF_THE_SANDBOX}
    missing = [p for ps in [*declared.values(), ["package-of-an-agent"]] for p in ps if p not in given[RUNS_IMAGE]]
    assert not missing, f"STK-38: the runs' image has no {missing}"
    assert not [image for image in (SERVICES_IMAGE, DRIVERS_IMAGE) if "package-of-an-agent" in given[image]], "STK-38: another image has it too"


def test_STK_33_no_recipe_names_an_agents_program(user):
    """STK-33: the recipes and their arguments name no npm package of an agent's, no oauth2-proxy and no image or package of Node's."""
    ok(user.go())
    programs = [p for p in (json.loads(f.read_text()).get("npmPackage") for f in user.root_.glob("agents/*/agent.json")) if p]
    for image in OF_THE_SANDBOX:
        given = built(user, image)["files"]["Dockerfile"].decode() + json.dumps(built(user, image)["args"])
        assert programs and not [p for p in programs if p in given], f"STK-33: {programs} in the recipe of {image}"
        assert not (named := re.findall(r"(?m)^(?!\s*#).*\b(?:oauth2-proxy|nodejs|npm|node[:@])(?!\w*-).*$", given)), f"STK-33: the recipe of {image} has {named}"


def test_STK_30_INST_25_an_install_registers_no_unit_of_a_service_the_stacks_executor_or_the_sweep(user):
    """STK-01, STK-30, JOB-03, SVC-63: a fresh installation has no user unit of a service's, the stack's executor's or the sweep's, and install.sh registers and starts none."""
    done = ok(user.go())
    named = [c for c in calls(done, "systemctl --user enable", "systemctl --user start", "systemctl --user restart") if set(UNITS) & set(c.split())]
    assert not named and not [p for p in user.user_units().rglob("*") if p.name in UNITS], f"STK-30: {named}"


@pytest.mark.parametrize("image, source", [(SERVICES_IMAGE, "src/services/credentials/host/daemon.py"), (RUNS_IMAGE, "src/interfaces/driver/host/executor.py"), (DRIVERS_IMAGE, "drivers/a/main.py")])
def test_INST_135_install_sh_removes_no_image(user, image, source):
    """INST-135: after another of the three images is built the earlier one of it is there still, as are the other two, the agents' images and one built by hand: old ones go by the user's own hand (ARCHITECTURE.md, From the registry)."""
    def now(name: str) -> str:
        return next((i["id"] for i in user.stack.images if f"{name}:latest" in i["tags"]), "")
    user.stack.image(None, **{"claude-sandbox.inputs": "hand"})  # an old one of the run's, untagged
    user.stack.image("claude-agent:claude-1", **{"claude-sandbox.inputs": "1"})
    ok(user.go())
    first, there = now(image), {i["id"] for i in user.stack.images}
    assert first, f"STK-39: there is no {image}"
    change(source)(user.root_)
    ok(user.go())
    assert now(image) != first and there <= {i["id"] for i in user.stack.images} and "image.remove" not in user.stack.ops(), f"INST-135: {user.stack.ops()}"


# --- what stops it: STK-09, STK-15, STK-06, SVC-05 -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["no-broker", "no-compose-file", "an-older-template", "a-newer-template"])
def test_STK_09_without_a_broker_or_a_compose_file_of_this_checkouts_it_stops_with_the_command_to_run(user, how):
    """STK-09: in a clone: no Docker broker, no compose file, or one whose template has another version than this checkout's: exit status 1, a message with `sudo DIR/install-host.sh --user NAME`, before an image is built or the stack changed."""
    if how == "no-broker":
        user.stack.env["CLAUDE_SANDBOX_BROKER"] = str(user.tmp / "none.sock")
    else:
        user.stack.template = {"no-compose-file": None, "an-older-template": user.stack.template - 1, "a-newer-template": user.stack.template + 1}[how]
    stops(user.go(), f"sudo {user.root_}/install-host.sh --user ")
    assert not [op for op in user.stack.ops() if op in CHANGES], f"STK-09: {user.stack.ops()}"


@pytest.mark.parametrize("how", ["no-broker", "no-compose-file"])
def test_STK_09_out_of_an_archive_too_it_stops_without_a_broker_or_a_compose_file(unpacked, how):
    """STK-09: exit status 1, a message with `sudo DIR/install-host.sh --user NAME`, the stack as it was."""
    if how == "no-broker":
        unpacked.stack.env["CLAUDE_SANDBOX_BROKER"] = str(unpacked.tmp / "none.sock")
    else:
        unpacked.stack.template = None
    stops(unpacked.go(), f"sudo {unpacked.root_}/install-host.sh --user ")
    assert not [op for op in unpacked.stack.ops() if op in CHANGES], f"STK-09: {unpacked.stack.ops()}"


@pytest.mark.parametrize("other", [-1, 1], ids=["an older template", "a newer one"])
def test_STK_09_STK_06_out_of_an_archive_the_templates_version_is_no_matter(unpacked, other):
    """STK-09 ("where install.sh is run from a clone"), STK-06: the machine has the stack of another minor than this older, or newer, archive's folder: its install.sh hands its options over and goes on: which images run the compose file says."""
    unpacked.stack.template += other
    ok(unpacked.go())
    assert [op for op in unpacked.stack.ops() if op in CHANGES] == ["stack.up"], f"STK-09: {unpacked.stack.ops()}"


@pytest.mark.parametrize("where", ["user", "unpacked"], ids=["a clone", "the archive"])
def test_STK_15_an_older_engine_stops_it_naming_both_versions_before_anything_is_fetched_or_built(request, where):
    """STK-15: Docker's version as the broker says it is older than 28.0: exit status 1, naming it and the one needed; nothing built or fetched, the stack as it was."""
    its = request.getfixturevalue(where)
    its.stack.engine = "27.5.1"
    stops(its.go(), "27.5.1", "28.0")
    assert not [op for op in its.stack.ops() if op in CHANGES], f"STK-15: {its.stack.ops()}"


@pytest.mark.parametrize("image", OF_THE_SANDBOX)
def test_STK_39_a_build_that_fails_stops_it_and_leaves_the_stack(user, image):
    """STK-39: one image's build ends with another status than 0: exit status 1, naming the image, and `stack.up` is not asked for: the containers run on with the images of before."""
    user.stack.fails[f"image.build {image}"] = {"exit": 1}
    stops(user.go(), image)
    assert "stack.up" not in user.stack.ops()


def test_STK_06_SVC_08_containers_that_do_not_answer_within_60_s_are_each_named(user):
    """STK-06: the stack is up, and two services, the stack's executor, the web server and the orchestrator driver are not ready (`stack.status`): after 60 s install.sh stops with exit status 1 and a message that names the five, with the commands that say more of each, and no other container."""
    for name in ("poll", "plugin-data", "jobs", "web-server", "orchestrator"):
        user.stack.silent(name)
    began = time.monotonic()
    said = stops(user.go(), *where_to_look("poll"), *where_to_look("plugin-data"), EXECUTORS_LINES, "sudo journalctl -t claude-sandbox-web-server", "sudo journalctl -t claude-sandbox-orchestrator")
    took = time.monotonic() - began
    assert "claude-sandbox-agent" not in said and "claude-sandbox-credentials" not in said and "claude-sandbox-sweep" not in said and not re.search(r"claude-sandbox-web(?!-)", said), f"STK-06: {said}"
    assert 55 <= took < 150, f"STK-06: it waited {took:.0f} s"


def test_SVC_05_without_systemd_nothing_of_the_stack_is_touched_and_it_goes_on(user):
    """SVC-05, STK-05, STK-06: systemd does not run: no image is built and no stack brought up, it says that the services need the Docker broker, which needs systemd, and that no run will start without them; exit status 0."""
    user.no_systemd()
    done = ok(user.go())
    said = (done.stdout + done.stderr).lower()
    assert not [op for op in user.stack.ops() if op in CHANGES], f"SVC-05: {user.stack.ops()}"
    assert "no run" in said and [ln for ln in said.splitlines() if "systemd" in ln and "services" in ln and "broker" in ln], f"SVC-05: {said[-1500:]}"


def test_STK_05_help_builds_nothing(user):
    """INST-103, STK-05: `./install.sh --help` asks the broker for nothing."""
    before = tree(user.home)
    assert user.run(user.root_ / "install.sh", "--help").returncode == 0
    assert user.stack.ops() == [] and tree(user.home) == before
