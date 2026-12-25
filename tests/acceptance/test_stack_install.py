"""What install.sh does of the services' stack, and in which order (REQUIREMENTS.md › Services › The services' containers: STK-05, STK-06, STK-09, STK-12, STK-13, STK-15, STK-17; ›
Service daemons: SVC-04, SVC-05; › Image build: INST-135; › Jobs: JOB-03), for part 4.3a of stage 4, over a host of stand-ins (installers.py) whose Docker broker and services are
stack_stub.py's: every request the broker had is known there, so what is done before it stops is too. The same on a real Docker: test_stack.py."""
import json
import os
import re
import shutil
import time

import pytest

from support.harness import REPO

from acceptance.installers import EXECUTOR_UNIT, calls, drivers, tree
from acceptance.services import SANDBOX_UNIT, where_to_look
from acceptance.stack_stub import IN_THE_STACK, template_version
from acceptance.test_services_install import running_since

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")
OLD_UNITS = [f"claude-sandbox-{n}.service" for n in IN_THE_STACK]  # an earlier version's (STK-12)
CHANGES = ("image.build", "image.remove", "stack.up", "stack.restart")
STATE = ".local/state/claude-sandbox"


@pytest.fixture
def user(host):
    """The host with a user session of systemd, a broker and a stack; `.root` a checkout whose src/ and plugins/ are its own; `.go(**env)` install.sh run there."""
    host.session()
    host.root_ = drivers(host)
    for name in ("src", "agents", "plugins", "Dockerfile", ".dockerignore"):
        (host.root_ / name).unlink()
    ignore = shutil.ignore_patterns("tests", "__pycache__", "node_modules", "web")
    shutil.copytree(REPO / "src", host.root_ / "src", ignore=ignore)
    for name in ("agents", "plugins"):
        shutil.copytree(REPO / name, host.root_ / name, ignore=ignore)
    for name in ("Dockerfile", ".dockerignore"):
        shutil.copy2(REPO / name, host.root_ / name)
    host.stack.template = template_version(host.root_) or 1

    def go(**env):
        host.stack.asked.clear()
        host.stack.built.clear()
        return host.install(root=host.root_, env=env)
    host.go = go
    return host


def built(user) -> dict:
    """The one image the last install.sh had the broker build."""
    found = user.stack.built
    assert len(found) == 1 and found[0]["args"]["tag"].partition(":")[0] == "claude-sandbox-host", f"STK-05: install.sh had {len(found)} images built: {[b['args'] for b in found]}"
    return found[0]


def ok(done):
    assert done.returncode == 0, f"exit status {done.returncode}\n{done.stdout[-1500:]}{done.stderr[-2500:]}"
    return done


def stops(done, *named) -> str:
    """install.sh stopped with exit status 1 and one message that names all of `named`."""
    assert done.returncode == 1, f"exit status {done.returncode}, not 1\n{done.stdout[-1500:]}{done.stderr[-2500:]}"
    _, mark, said = done.stderr.rpartition("❌ install.sh: ")
    assert mark and all(n in said for n in named), f"no message naming {named}:\n{done.stderr[-2500:]}"
    return said


# --- STK-05, STK-06, STK-12: the order ----------------------------------------------------------------------------------------------------------------

def test_STK_06_STK_05_install_sh_builds_the_host_image_then_brings_the_stack_up(user):
    """STK-05, STK-06: with no host image yet: the broker is asked for one build, of `claude-sandbox-host`, from a context whose recipe is its Dockerfile, and then for `stack.up`, with nothing of the
    caller's in it (SEC-108); before that install.sh made each directory the stack mounts, the user's alone. No image of the agent's is built or removed."""
    ok(user.go())
    asked = [a for a in user.stack.asked if a["op"] in CHANGES]
    assert [a["op"] for a in asked] == ["image.build", "stack.up"], f"STK-06: {[a['op'] for a in asked]}"
    assert asked[0]["args"]["tag"].partition(":")[0] == "claude-sandbox-host" and asked[1]["args"] == {}, asked
    context = built(user)["context"]
    assert "Dockerfile" in context, context[:20]
    for name in IN_THE_STACK:
        if name != "poll":
            folder = user.home / STATE / name
            assert folder.is_dir() and folder.stat().st_mode & 0o777 == 0o700, f"STK-06: {folder} was not made"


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
    """STK-05, STK-06, INST-25: run again with nothing changed: no build, though the files are newer; a file of the code, a plugin's `hostPackages` or the environment's lock changed: one build each time; a file the image has nothing of
    (a test, the web UI) changed: none. Each run brings the stack up: only root's program knows what of it is to be made anew."""
    ok(user.go())
    assert len(user.stack.built) == 1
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
                         ("a plugin's hostPackages", package), ("the environment's lock", lambda: lock.write_text(text + "\n# changed\n"))):
        change()
        ok(user.go())
        assert len(user.stack.built) == 1, f"STK-05: {what} changed, and {len(user.stack.built)} images were built"
    for name in ("src/services/tests/unit/test_new.py", "plugins/vpn/tests/unit/test_new.py", "web/new.ts"):
        (user.root_ / name).parent.mkdir(parents=True, exist_ok=True)
        (user.root_ / name).write_text("x")
    ok(user.go())
    assert user.stack.built == [], "STK-05: built again for a file it has nothing of"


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


def test_STK_12_JOB_03_an_earlier_versions_units_are_removed_before_the_stack_comes_up(user):
    """STK-12, JOB-03, SVC-03: the six services' user units of an earlier version are stopped, disabled and removed, before `stack.up`, since they have the ports; the services' directories stay as they are; of the services the
    sandbox service's unit alone is registered, and the user's executor's."""
    units = user.user_units()
    units.mkdir(parents=True)
    for unit in OLD_UNITS:
        (units / unit).write_text("[Service]\nExecStart=/of/an/earlier/version\n")
    kept = user.home / STATE / "agent/homes"
    kept.mkdir(parents=True)
    for folder in (kept.parent, kept.parent.parent):
        folder.chmod(0o700)
    (kept / "file").write_text("kept")
    there = []
    answer = user.stack._answer
    user.stack._answer = lambda op, *a: (there.append([u for u in OLD_UNITS if (units / u).exists()]) if op == "stack.up" else None) or answer(op, *a)
    done = ok(user.go())
    assert there == [[]], f"STK-12: as the stack was brought up, these were there still: {there}"
    assert not [p for p in units.rglob("*") if p.name in OLD_UNITS], "STK-12: a unit's file or link is left"
    for unit in OLD_UNITS:
        ended = [c for c in calls(done, "systemctl --user disable", "systemctl --user stop") if unit in c]
        assert [c for c in ended if "stop" in c or "--now" in c] and [c for c in ended if "disable" in c], f"STK-12: {unit}: {ended}"
        assert not [c for c in calls(done, "systemctl --user enable", "systemctl --user restart", "systemctl --user start") if unit in c], f"SVC-03: {unit}, which is not the sandbox service's, was registered or started"
    assert (kept / "file").read_text() == "kept"
    for unit in (SANDBOX_UNIT, EXECUTOR_UNIT):
        assert (units / unit).is_file() and f"systemctl --user enable --now {unit}" in done.log, f"SVC-03, JOB-03: {unit} is not registered: {calls(done, 'systemctl --user enable')}"


@pytest.mark.parametrize("since", ["an update", "nothing changed"])
def test_STK_12_SVC_06_the_sandbox_services_unit_is_never_stopped_disabled_or_removed(user, since):
    """STK-12, SVC-03, SVC-06, until part 4.3b2: the sandbox service's unit runs, from an earlier version, beside the six that go: at no moment, the ones at which the image is built and the stack comes up among
    them, is its file gone, and no command stops, kills, disables or masks it; what restarts it is an update alone, once, by `restart`."""
    ok(user.go())
    units = user.user_units()
    for unit in OLD_UNITS:
        (units / unit).write_text("[Service]\nExecStart=/of/an/earlier/version\n")
    if since == "an update":
        running_since(user, time.time() - 3600)
        (user.root_ / "src/services/sandbox/host/daemon.py").open("a").write("\n# changed\n")
    else:
        time.sleep(1.1)  # systemd says a unit's start in whole seconds
        running_since(user, time.time())
    there, answer = {}, user.stack._answer
    user.stack._answer = lambda op, *a: there.update({op: (units / SANDBOX_UNIT).is_file()}) or answer(op, *a)
    done = ok(user.go())
    assert "stack.up" in there, f"STK-06: the stack was not brought up: the broker was asked for {sorted(there)}"
    assert all(there.values()) and (units / SANDBOX_UNIT).is_file(), f"STK-12: the sandbox service's unit was removed: {there}"
    named = [c.split() for c in calls(done, "systemctl --user") if SANDBOX_UNIT in c or "claude-sandbox-*" in c]
    ending = [c for c in named if {"stop", "kill", "disable", "mask", "revert", "try-restart", "reload-or-restart"} & set(c)]
    assert not ending, f"STK-12: the sandbox service's unit was ended: {ending}"
    assert len([c for c in named if "restart" in c]) == (since == "an update"), f"SVC-06: {named}"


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
    """STK-09: no Docker broker, no compose file, or one whose template has another version than this checkout's: exit status 1, a message with `sudo DIR/install-host.sh --user NAME`, before an image is built or the stack changed, and
    before the units of an earlier version, whose services still serve, are touched."""
    units = user.user_units()
    units.mkdir(parents=True)
    (units / OLD_UNITS[0]).write_text("[Service]\n")
    if how == "no-broker":
        user.stack.env["CLAUDE_SANDBOX_BROKER"] = str(user.tmp / "none.sock")
    else:
        user.stack.template = {"no-compose-file": None, "an-older-template": user.stack.template - 1, "a-newer-template": user.stack.template + 1}[how]
    done = user.go()
    stops(done, f"sudo {user.root_}/install-host.sh --user ")
    assert not [op for op in user.stack.ops() if op in CHANGES], f"STK-09: {user.stack.ops()}"
    assert (units / OLD_UNITS[0]).exists() and not [c for c in calls(done, "systemctl --user") if OLD_UNITS[0] in c], "STK-09: a service of before was ended"


@pytest.mark.parametrize("version", ["27.5.1", "20.10.24"])
def test_STK_15_an_older_engine_stops_it_naming_both_versions_before_anything_is_built(user, version):
    """STK-15: Docker's version as the broker says it is older than 28.0: exit status 1, naming it and the one needed; nothing built, the stack as it was."""
    user.stack.engine = version
    stops(user.go(), version, "28.0")
    assert not [op for op in user.stack.ops() if op in CHANGES], f"STK-15: {user.stack.ops()}"


def test_STK_17_what_the_broker_says_of_a_taken_port_is_what_install_sh_stops_with(user):
    """STK-17: `stack.up` fails, naming a port and its service: install.sh stops with that message and exit status 1."""
    user.stack.fails["stack.up"] = {"error": "port 17813 of 127.0.0.1, the plugin-data service's, is taken by another program"}
    stops(user.go(), "17813", "plugin-data")


def test_STK_05_a_build_that_fails_stops_it_and_leaves_the_stack(user):
    """STK-05, STK-06: the host image's build ends with another status than 0: exit status 1, and `stack.up` is not asked for: the services run on with the image of before."""
    user.stack.fails["image.build"] = {"exit": 1}
    stops(user.go())
    assert "stack.up" not in user.stack.ops()


def test_STK_06_SVC_08_services_that_do_not_answer_within_60_s_are_each_named(user):
    """STK-06: the stack is up, and two services answer no `ping`: after 60 s install.sh stops with exit status 1 and a message that names both, with the commands that say more of each, and no other service."""
    for name in ("poll", "plugin-data"):
        user.stack.silent(name)
    began = time.monotonic()
    said = stops(user.go(), *where_to_look("poll"), *where_to_look("plugin-data"))
    took = time.monotonic() - began
    assert "claude-sandbox-agent" not in said and "claude-sandbox-credentials" not in said, f"STK-06: {said}"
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


def test_STK_09_the_command_names_the_checkout_and_the_user(user):
    """STK-09, INST-21: the command's DIR is the checkout's absolute path and its NAME the user running install.sh."""
    user.stack.template = None
    said = stops(user.go())
    found = re.search(r"sudo (\S+)/install-host\.sh --user (\S+)", said)
    assert found and found[1] == str(user.root_) and found[2].strip("`'.,") == user.run("-c", "id -un").stdout.strip(), f"STK-09: {said}"
