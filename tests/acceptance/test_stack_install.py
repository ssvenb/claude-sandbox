"""What install.sh does of the services' stack, and in which order (REQUIREMENTS.md › Services › The services' containers: STK-05, STK-06, STK-09, STK-13, STK-15, STK-17, STK-21, STK-30; ›
Service daemons: SVC-04, SVC-05; › Image build: INST-135; › Jobs: JOB-03), for stage 4 and steps 5.3, 5.6 and 5.7 of stage 5, over a host of stand-ins (installers.py) whose Docker broker and services are
stack_stub.py's: every request the broker had is known there, so what is done before it stops is too. What it hands over with the stack: test_stack_options.py. The same on a real Docker: test_stack.py. What moves an installation of the version before over is the migration script's (test_migration.py)."""
import json
import os
import re
import time

import pytest

from acceptance.installers import EXECUTOR_UNIT, SWEEP_UNITS, calls, tree
from acceptance.services import EXECUTORS_LINES, where_to_look
from acceptance.stack_stub import IN_THE_STACK

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")
UNITS = [*(f"claude-sandbox-{n}.service" for n in IN_THE_STACK), EXECUTOR_UNIT, *sorted(SWEEP_UNITS)]  # what no installation registers any more
CHANGES = ("image.build", "image.remove", "stack.up", "stack.restart")
STATE, WORKSPACES, DATA = ".local/state/claude-sandbox", ".agent-workspaces", ".local/share/claude-sandbox"


def built(user) -> dict:
    """The one host image the last install.sh had the broker build."""
    found = host_images(user)
    assert len(found) == 1, f"STK-05: install.sh had {len(found)} host images built: {[b['args'] for b in user.stack.built]}"
    return found[0]


def host_images(user) -> list:
    """Each host image the last install.sh had the broker build; the web server's, beside them, is test_web_options.py's (STK-34)."""
    return [b for b in user.stack.built if b["args"]["tag"].partition(":")[0] == "claude-sandbox-host"]


def ok(done):
    assert done.returncode == 0, f"exit status {done.returncode}\n{done.stdout[-1500:]}{done.stderr[-2500:]}"
    return done


def stops(done, *named) -> str:
    """install.sh stopped with exit status 1 and one message that names all of `named`."""
    assert done.returncode == 1, f"exit status {done.returncode}, not 1\n{done.stdout[-1500:]}{done.stderr[-2500:]}"
    _, mark, said = done.stderr.rpartition("❌ install.sh: ")
    assert mark and all(n in said for n in named), f"no message naming {named}:\n{done.stderr[-2500:]}"
    return said


# --- STK-05, STK-06, STK-30: the order ----------------------------------------------------------------------------------------------------------------

def test_STK_06_STK_05_install_sh_builds_the_host_image_then_brings_the_stack_up(user):
    """STK-05, STK-06: with no host image yet: the broker is asked for one build, of `claude-sandbox-host`, from a context whose recipe is its Dockerfile, and then for `stack.up`, on the stack's own socket (SEC-123), with nothing but the stack's
    options in it (SEC-108, STK-28; test_stack_options.py); what the services keep is in the stack's volume, so in the home install.sh makes the service key and the two tokens and nothing else of it (STK-21). No image of the agent's is built or removed."""
    ok(user.go())
    asked = [a for a in user.stack.asked if a["op"] in CHANGES]
    assert [a["op"] for a in asked if a["args"].get("tag", "").partition(":")[0] != "claude-sandbox-web-server"] == ["image.build", "stack.up"] and asked[-1]["op"] == "stack.up", f"STK-06: {[a['op'] for a in asked]}"
    asked = [asked[0], asked[-1]]
    assert asked[0]["args"]["tag"].partition(":")[0] in ("claude-sandbox-host", "claude-sandbox-web-server") and set(asked[1]["args"]) <= {"without", "web", "mounts", "environment", "flags"} and {"mounts", "environment"} <= set(asked[1]["args"]), f"STK-28: {asked[1]}"
    context = built(user)["context"]
    assert "Dockerfile" in context, context[:20]
    there = sorted(p.name for p in (user.home / STATE).rglob("*"))
    assert there == ["driver.token", "executor.token", "service.key"] and not (user.home / WORKSPACES).exists() and not (user.home / DATA).exists(), f"STK-21: made in the home: {there}"


def test_STK_05_the_image_is_built_from_the_checkout_less_what_no_image_is_to_have(user):
    """STK-05, STK-16: the build context has the checkout's code, the environment's lock and the host's certificates; nothing of .git, no tests of a plugin's, no file of variables, no private key, though they lie in the checkout."""
    (user.root_ / ".git").mkdir()
    (user.root_ / ".git/config").write_text("of-the-repository")
    for name in (".env", "plugins/github/.env.local", "plugins/github/app.private-key.pem"):
        (user.root_ / name).write_text("SECRET=of-the-user")
    (user.root_ / "plugins/github/tests").mkdir()
    (user.root_ / "plugins/github/tests/test_x.py").write_text("SECRET")
    ok(user.go())
    texts = {n: t for n, t in built(user)["files"].items() if t is not None}
    assert [n for n in texts if n.endswith("src/services/agent/host/daemon.py")] and [n for n in texts if n.endswith("uv.lock")], f"STK-05: {sorted(texts)[:20]}"
    assert not [n for n, t in texts.items() if b"of-the-user" in t or b"of-the-repository" in t or n.endswith("tests/test_x.py")], "STK-05: a secret, .git or the tests are in the context"
    [store] = [p for p in ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem", "/etc/ssl/cert.pem") if os.path.isfile(p)][:1]
    with open(store, "rb") as f:
        assert f.read() in texts.values(), f"STK-16: the host's certificates, {store}, are not in the context"


def test_STK_05_an_image_of_the_same_inputs_is_kept_and_one_of_others_is_not(user):
    """STK-05, STK-06, INST-25: run again with nothing changed: no build, though the files are newer; a file of the code, of a driver's among it, a plugin's `hostPackages` or the environment's lock changed: one build each time; a file the image has nothing of
    (a test, the web UI's pages) changed: none. Each run brings the stack up: only root's program knows what of it is to be made anew."""
    ok(user.go())
    assert len(host_images(user)) == 1
    for f in (user.root_ / "src").rglob("*.py"):
        os.utime(f)
    ok(user.go())
    assert user.stack.built == [] and user.stack.ops("stack.up") == ["stack.up"], f"STK-05: built again though nothing changed: {user.stack.ops()}"
    lock = user.root_ / "uv.lock"
    text = lock.read_text()
    lock.unlink()  # a link to the repository's: a copy, for the last step to change
    lock.write_text(text)
    manifest = user.root_ / "plugins/vpn/plugin.json"

    def package():
        found = json.loads(manifest.read_text())
        manifest.write_text(json.dumps({**found, "hostPackages": [*found.get("hostPackages", []), "hello"]}))
    for what, change in (("a service's code", lambda: (user.root_ / "src/services/agent/host/daemon.py").open("a").write("\n# changed\n")),
                         ("a driver's code", lambda: (user.root_ / "drivers/a/main.py").write_text("# new\n")),
                         ("a plugin's hostPackages", package), ("the environment's lock", lambda: lock.write_text(text + "\n# changed\n"))):
        change()
        ok(user.go())
        assert len(host_images(user)) == 1, f"STK-05: {what} changed, and {len(host_images(user))} host images were built"
    (user.root_ / "web").unlink(missing_ok=True)  # a link to the repository's: a directory of its own, to put a file into
    for name in ("src/services/tests/unit/test_new.py", "plugins/vpn/tests/unit/test_new.py", "drivers/a/tests/unit/test_new.py", "web/new.ts"):
        (user.root_ / name).parent.mkdir(parents=True, exist_ok=True)
        (user.root_ / name).write_text("x")
    ok(user.go())
    assert host_images(user) == [], "STK-05: built again for a file it has nothing of"


def test_STK_05_STK_33_the_context_has_the_drivers_code_and_no_web_pages_and_the_recipe_no_agents_program(user):
    """STK-05, STK-33 (ARCHITECTURE.md, The host image): the context has the drivers' code, each file of it, without its tests, and nothing of `web/`, the built pages among it; the recipe and its arguments name no npm package of an agent's, no oauth2-proxy and no image or package of Node's."""
    (user.root_ / "drivers/b/tests/unit").mkdir(parents=True)
    (user.root_ / "drivers/b/tests/unit/test_b.py").write_text("of a test")
    (user.root_ / "web").unlink(missing_ok=True)
    (user.root_ / "web/dist").mkdir(parents=True)
    (user.root_ / "web/dist/index.html").write_text("of the pages")
    ok(user.go())
    image = built(user)
    for wanted in ("drivers/a/serve.sh", "drivers/b/b.sh", "agents/claude/agent.json"):
        assert [n for n in image["context"] if n.endswith("/" + wanted)], f"STK-05: the context has no {wanted}"
    assert b"of a test" not in image["files"].values(), "STK-05: a driver's tests are in the context"
    assert b"of the pages" not in image["files"].values(), "STK-05: the web pages are in the context"
    given = image["files"]["Dockerfile"].decode() + json.dumps(image["args"].get("build_args", {}))
    programs = [p for p in (json.loads(f.read_text()).get("npmPackage") for f in user.root_.glob("agents/*/agent.json")) if p]
    assert programs and not [p for p in programs if p in given], f"STK-33: {programs} in the recipe"
    assert not (named := re.findall(r"(?m)^(?!\s*#).*\b(?:oauth2-proxy|nodejs|npm|node[:@])(?!\w*-).*$", given)), f"STK-05: the recipe has {named}"


def test_STK_05_every_manifests_host_packages_are_named_in_the_images_recipe(user):
    """STK-05: each Debian package a plugin's or an agent's manifest names in `hostPackages` is installed by the image's recipe: openssh-client (gcp-vm), openconnect (vpn), openssl (ca-certs), and one of an agent's."""
    declared = {}
    for file in [*sorted(user.root_.glob("plugins/*/plugin.json")), *sorted(user.root_.glob("agents/*/agent.json"))]:
        declared[file.parent.name] = json.loads(file.read_text()).get("hostPackages", [])
    assert "openssh-client" in declared["gcp-vm"] and "openconnect" in declared["vpn"] and "openssl" in declared["ca-certs"], f"STK-05: {declared}"
    agent = user.root_ / "agents/deepseek/agent.json"
    agent.write_text(json.dumps({**json.loads(agent.read_text()), "hostPackages": ["package-of-an-agent"]}))
    ok(user.go())
    image = built(user)
    recipe = image["files"]["Dockerfile"].decode() + json.dumps(image["args"].get("build_args", {}))
    missing = [p for ps in [*declared.values(), ["package-of-an-agent"]] for p in ps if p not in recipe]
    assert not missing, f"STK-05: the recipe installs no {missing}"


def test_STK_30_INST_25_an_install_registers_no_unit_of_a_service_the_users_executor_or_the_sweep(user):
    """STK-01, STK-30, JOB-03, SVC-63: a fresh installation has no user unit of a service's, the user's executor's or the sweep's, and install.sh registers and starts none."""
    done = ok(user.go())
    named = [c for c in calls(done, "systemctl --user enable", "systemctl --user start", "systemctl --user restart") if set(UNITS) & set(c.split())]
    assert not named and not [p for p in user.user_units().rglob("*") if p.name in UNITS], f"STK-30: {named}"


def test_STK_13_INST_135_earlier_host_images_go_but_one_that_is_used_and_no_other_image(user):
    """STK-13, INST-135: after a new host image is built, each earlier one of the user's that no container uses is removed; one a container of the user's uses stays, and so do the agents' images and one built by hand."""
    user.stack.image(None, **{"claude-sandbox.inputs": "hand"})  # an old one of the run's, untagged
    agents = user.stack.image("claude-agent:claude-1", **{"claude-sandbox.inputs": "1"})
    ok(user.go())
    first = next(i["id"] for i in user.stack.images if "claude-sandbox-host:latest" in i["tags"])
    others = {i["id"] for i in user.stack.images} - {first}
    source = user.root_ / "src/services/agent/host/daemon.py"
    source.write_text(source.read_text() + "\n# one\n")
    ok(user.go())
    second = next(i["id"] for i in user.stack.images if "claude-sandbox-host:latest" in i["tags"])
    there = {i["id"] for i in user.stack.images}
    assert second != first and first not in there, "STK-13: the image of before is there still"
    assert others <= there and agents in there, "INST-135: install.sh removed an image that is no host image"
    user.stack.containers.append({"id": "c1", "name": "x", "image": second})
    source.write_text(source.read_text() + "\n# two\n")
    ok(user.go())
    assert second in {i["id"] for i in user.stack.images}, "STK-13: an image a container uses was removed"


# --- what stops it: STK-09, STK-15, STK-17, STK-06, SVC-04, SVC-05 -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["no-broker", "no-compose-file", "an-older-template", "a-newer-template"])
def test_STK_09_without_a_broker_or_a_compose_file_of_this_checkouts_it_stops_with_the_command_to_run(user, how):
    """STK-09: no Docker broker, no compose file, or one whose template has another version than this checkout's: exit status 1, a message with `sudo DIR/install-host.sh --user NAME`, before an image is built or the stack changed."""
    if how == "no-broker":
        user.stack.env["CLAUDE_SANDBOX_BROKER"] = str(user.tmp / "none.sock")
    else:
        user.stack.template = {"no-compose-file": None, "an-older-template": user.stack.template - 1, "a-newer-template": user.stack.template + 1}[how]
    stops(user.go(), f"sudo {user.root_}/install-host.sh --user ")
    assert not [op for op in user.stack.ops() if op in CHANGES], f"STK-09: {user.stack.ops()}"


def test_STK_15_an_older_engine_stops_it_naming_both_versions_before_anything_is_built(user):
    """STK-15: Docker's version as the broker says it is older than 28.0: exit status 1, naming it and the one needed; nothing built, the stack as it was."""
    user.stack.engine = "27.5.1"
    stops(user.go(), "27.5.1", "28.0")
    assert not [op for op in user.stack.ops() if op in CHANGES], f"STK-15: {user.stack.ops()}"


def test_STK_05_a_build_that_fails_stops_it_and_leaves_the_stack(user):
    """STK-05, STK-06: the host image's build ends with another status than 0: exit status 1, and `stack.up` is not asked for: the services run on with the image of before."""
    user.stack.fails["image.build"] = {"exit": 1}
    stops(user.go())
    assert "stack.up" not in user.stack.ops()


def test_STK_06_SVC_08_containers_that_do_not_answer_within_60_s_are_each_named(user):
    """STK-06: the stack is up, and two services, the user's executor, the web server and the orchestrator driver are not ready (`stack.status`): after 60 s install.sh stops with exit status 1 and a message that names the five, with the commands that say more of each, and no other container."""
    for name in ("poll", "plugin-data", "user-executor", "web-server", "orchestrator"):
        user.stack.silent(name)
    began = time.monotonic()
    said = stops(user.go(), *where_to_look("poll"), *where_to_look("plugin-data"), EXECUTORS_LINES, "sudo journalctl -t claude-sandbox-web-server", "sudo journalctl -t claude-sandbox-orchestrator")
    took = time.monotonic() - began
    assert "claude-sandbox-agent" not in said and "claude-sandbox-credentials" not in said and "claude-sandbox-sweep" not in said and not re.search(r"claude-sandbox-web(?!-)", said), f"STK-06: {said}"
    assert 55 <= took < 150, f"STK-06: it waited {took:.0f} s"


def test_SVC_04_without_lingering_it_stops_before_any_unit_and_the_stack(user):
    """SVC-04: lingering is not on for the user: exit status 1, naming the command; no unit registered, nothing built, the stack as it was."""
    user.linger("no")
    done = user.go()
    stops(done, "sudo loginctl enable-linger")
    assert not [op for op in user.stack.ops() if op in CHANGES] and not calls(done, "systemctl --user enable"), f"SVC-04: {user.stack.ops()} {done.log}"


def test_SVC_05_without_systemd_nothing_of_the_stack_is_touched_and_it_goes_on(user):
    """SVC-05, STK-05, STK-06: systemd does not run: no image is built and no stack brought up, it says that the services need systemd and no run will start without them; exit status 0."""
    user.no_systemd()
    done = ok(user.go())
    said = (done.stdout + done.stderr).lower()
    assert not [op for op in user.stack.ops() if op in CHANGES], f"SVC-05: {user.stack.ops()}"
    assert "no run" in said and [ln for ln in said.splitlines() if "systemd" in ln and "services" in ln], f"SVC-05: {said[-1500:]}"


def test_STK_05_help_builds_nothing(user):
    """INST-103: `./install.sh --help` asks the broker for nothing."""
    before = tree(user.home)
    assert user.run(user.root_ / "install.sh", "--help").returncode == 0
    assert user.stack.ops() == [] and tree(user.home) == before
