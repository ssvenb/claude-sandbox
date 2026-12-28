"""What install.sh hands root's program about the web UI and the orchestrator driver, for steps 5.8 and 5.9 of stage 5 (REQUIREMENTS.md › Services › The services' containers: STK-13, STK-28, STK-32, STK-34; › Installation and running: INST-08, INST-26, INST-29, INST-54, INST-109, INST-161;
› Web UI: WEB-02, WEB-07, WEB-336; SECURITY.md: INST-30, INST-93, INST-102, WEB-144), over a host of stand-ins (web_installing.py) with this repository's own drivers: the options `web` and `without` of `stack.up` (ARCHITECTURE.md, The stack's options), and the web server's image as it has it built through
the runtime port. With the sign-in: test_web_options_sign_in.py. What root's program makes of them, on a real Docker: test_stack_web*.py."""
# ruff: noqa: F811  `own` is a fixture that comes from web_installing.py
import ipaddress
import os
import re
import socket
import subprocess

import pytest

from acceptance.installers import calls, tree
from acceptance.stack_stub import DRIVERS_IMAGE, OF_THE_SANDBOX, SERVICES_IMAGE
from real.acceptance.stack.web_installing import built, flags, handed, ok, own, refused, said_of, web  # noqa: F401,F811  own: a fixture

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")
WEB_SERVER_IMAGE = "claude-sandbox-web-server"  # STK-34


@pytest.fixture
def address() -> str:
    """An address of this machine's off loopback."""
    found = [a for a in subprocess.run(["hostname", "-I"], capture_output=True, text=True).stdout.split() if ":" not in a]
    assert found, "the check itself: this machine has no address but loopback's"
    return found[0]


# --- where the web UI is published: STK-28, WEB-02, WEB-336, INST-29, INST-30, INST-102, INST-109 ----------------------------------------------------------------------

def test_INST_109_WEB_02_STK_28_without_a_flag_the_web_ui_is_published_on_loopback_at_8787(own):
    """INST-109, WEB-02, WEB-144, STK-28: no flag: `web` has the address 127.0.0.1 and the port 8787, no name beside, no ports for demos and no sign-in; no driver is left out."""
    ok(own.go())
    its = web(own)
    assert (its.get("address"), its.get("port")) == ("127.0.0.1", 8787) and not its.get("names") and not its.get("demo_ports") and "sign_in" not in its, f"INST-109: {its}"
    assert not handed(own).get("without"), f"STK-28: left out: {handed(own)['without']}"


def test_INST_29_INST_30_WEB_336_bind_port_and_allow_host_are_the_stacks(own, address):
    """INST-29, WEB-336, WEB-331, INST-30: `--bind` an address of this host's, `--port` and `--allow-host`, twice: these are what `web` has, with the ports for the demos and without a sign-in."""
    ok(own.go("--bind", address, "--port", "9123", "--allow-host", "one.example", "--allow-host=.two.example"))
    its = web(own)
    assert (its.get("address"), its.get("port")) == (address, 9123), f"INST-29, WEB-336: {its}"
    assert {"one.example", ".two.example"} <= set(its.get("names") or ()), f"WEB-336: {its}"
    assert its.get("demo_ports") and "sign_in" not in its, f"WEB-331, INST-30: {its}"


@pytest.mark.parametrize("bind, there", [("0.0.0.0", "0.0.0.0"), ("127.0.0.1", "127.0.0.1"), ("localhost", "127.0.0.1")])
def test_INST_29_WEB_331_a_bind_on_loopback_has_no_ports_for_demos_and_one_on_every_address_has(own, bind, there):
    """INST-29, WEB-331: `--bind 0.0.0.0` publishes on every address, with the demos' ports; `--bind` a loopback address, or a name that leads to one, on that address, and with none, since the demos have their names there."""
    ok(own.go("--bind", bind))
    its = web(own)
    assert its.get("address") == there and its.get("port") == 8787 and bool(its.get("demo_ports")) is (there == "0.0.0.0"), f"WEB-331: --bind {bind}: {its}"


def test_INST_29_a_name_of_the_hosts_is_published_at_the_address_it_leads_to(own):
    """INST-29, STK-28 ("an address of the host"): `--bind` this machine's own name: `web` has the address that name leads to, which Docker can publish at, not the name."""
    name = socket.gethostname()
    ok(own.go("--bind", name))
    given = web(own).get("address")
    try:
        ipaddress.ip_address(given)
    except ValueError:
        pytest.fail(f"SEC-122: the address is {given!r}")
    assert given in {i[4][0] for i in socket.getaddrinfo(name, None)}, f"INST-29: {name} does not lead to {given}"


def test_INST_102_INST_109_a_run_without_bind_puts_it_back_on_loopback(own, address):
    """INST-102, INST-109: after a run with `--bind`, one without it: loopback again, no ports for demos."""
    ok(own.go("--bind", address, "--port", "9123"))
    ok(own.go())
    its = web(own)
    assert (its.get("address"), its.get("port"), bool(its.get("demo_ports"))) == ("127.0.0.1", 8787, False), f"INST-102: {its}"


@pytest.mark.parametrize("bind", ["no-such-name.invalid", "192.0.2.1"], ids=["a name that leads nowhere", "an address that is not this host's"])
def test_STK_32_a_bind_that_is_no_address_of_the_host_stops_it_naming_it(own, bind):
    """STK-32: exit status 1, naming HOST, and the stack is as it was."""
    refused(own, bind, args=("--bind", bind))


def test_INST_61_an_unknown_flag_beside_the_web_drivers_changes_nothing(own):
    """INST-61: `--bnd` beside `--port`: exit status 1, nothing in the home and nothing asked of the broker that changes something."""
    before = tree(own.home)
    done = own.go("--port", "9123", "--bnd", "127.0.0.1")
    assert done.returncode == 1 and "--bnd" in done.stderr, f"INST-61: {done.returncode} {done.stderr[-800:]}"
    assert tree(own.home) == before and not [op for op in own.stack.ops() if op.startswith("stack.") or op.startswith("image.")], f"INST-61: {own.stack.ops()}"


def test_INST_93_no_environment_file_is_written_into_the_home(own):
    """INST-93, STK-28 (ARCHITECTURE.md, The steps of stage 5: until 5.9): the environment file goes to root's program alone; install.sh writes none into the home, where no driver looks for it any more."""
    ok(own.go("--env", "MINE", MINE="a-secret-of-mine"))
    assert "MINE=a-secret-of-mine" in handed(own)["environment"].splitlines()
    there = [p for p, (what, _, _) in tree(own.home).items() if isinstance(what, bytes) and b"a-secret-of-mine" in what]
    assert not there and not (own.home / ".config/claude-sandbox/environment").exists(), f"INST-93: {there}"


# --- the drivers that are skipped: INST-26, INST-54 -------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("skipped", [("web",), ("orchestrator",), ("web", "orchestrator")], ids=" and ".join)
def test_INST_26_STK_28_a_skipped_drivers_containers_are_left_out(own, skipped):
    """INST-26, STK-28: `--skip` of the web driver, of the orchestrator driver, of both: `without` names those and no other; the web driver skipped, there is no image of the web server's built (STK-34) and nothing said of where the web UI is published; the sandbox's own images are built all the same, and install.sh waits for no container of theirs."""
    ok(own.go(*(word for name in skipped for word in ("--skip", name))))
    options = handed(own)
    assert sorted(options.get("without") or ()) == sorted(skipped), f"INST-26: left out: {options.get('without')}"
    assert bool(options.get("web")) is ("web" not in skipped), f"INST-26: {options.get('web')}"
    assert len(built(own, WEB_SERVER_IMAGE)) == ("web" not in skipped) and all(len(built(own, image)) == 1 for image in OF_THE_SANDBOX), f"STK-39, STK-34: {[b['args']['tag'] for b in own.stack.built]}"


def test_INST_54_a_driver_that_was_skipped_is_back_with_the_next_run_that_does_not_skip_it(own):
    """INST-54, STK-28: the options are those of the last run alone: skipped, and then not."""
    ok(own.go("--skip", "web", "--skip", "orchestrator"))
    ok(own.go())
    assert not handed(own).get("without") and web(own).get("port") == 8787, f"INST-54: {handed(own)}"


def test_INST_57_no_unit_and_no_launcher_of_a_driver_that_is_a_container(own):
    """INST-57, INST-158, STK-30: nothing of the web and the orchestrator driver is on the host: no user unit, none enabled or started, and no launcher but the command line driver's."""
    done = ok(own.go())
    assert not own.user_units().exists() or not list(own.user_units().rglob("*")), f"INST-158: {list(own.user_units().rglob('*'))}"
    assert not calls(done, "systemctl --user enable", "systemctl --user start", "systemctl --user restart"), done.log
    assert sorted(p.name for p in own.bin().iterdir()) == ["claude-sandbox"], f"INST-57: {sorted(p.name for p in own.bin().iterdir())}"


# --- what the last run had: INST-161 ------------------------------------------------------------------------------------------------------------------------------------------

def left(done) -> dict:
    """{flag: the lines that say that it is to be given again}, of the flags of INST-161 (without those of the sign-in)."""
    return {flag: lines for flag in ("--bind", "--port", "--allow-host", "--mount", "--env", "--skip") if (lines := [ln for ln in said_of(done, flag) if re.search(r"\bagain\b", ln)])}


def test_INST_161_a_run_says_each_flag_of_the_last_one_that_it_was_not_given(own, address):
    """INST-161: `--bind`, `--port`, two `--allow-host`, `--mount`, `--env` and `--skip`, then a run with `--port` alone: one line each for the others, with its value (of `--env` the name alone), that it holds no longer and is to be given again; none for `--port`; the run goes by its own flags alone. The run after that, with the same: none."""
    folder = own.tmp / "files-of-a-project"
    folder.mkdir()
    given = {"--bind": address, "--allow-host": "one.example", "--mount": str(folder), "--env": "MINE", "--skip": "orchestrator"}
    first = ok(own.go("--port", "9123", *(word for pair in given.items() for word in pair), "--allow-host", "two.example", MINE="a-secret-of-mine"))
    assert not left(first), f"INST-161: the first run says that something is left out: {left(first)}"
    second = ok(own.go("--port", "9123"))
    said = left(second)
    assert set(said) == set(given), f"INST-161: said of {sorted(said)}, not {sorted(given)}:\n{second.stdout[-2000:]}{second.stderr[-800:]}"
    for flag, value in [*given.items(), ("--allow-host", "two.example")]:
        assert len([ln for ln in said[flag] if value in ln]) == 1, f"INST-161: not one line for {flag} {value}: {said[flag]}"
    assert "a-secret-of-mine" not in second.stdout + second.stderr, "INST-161: the variable's value is said"
    its = web(own)
    assert (its["address"], its["port"]) == ("127.0.0.1", 9123) and not its.get("names") and str(folder) not in [m["path"] for m in handed(own)["mounts"]], f"INST-161: {its}"
    assert not left(ok(own.go("--port", "9123"))), "INST-161: said of flags that the last run was not given either"


def test_STK_28_INST_161_the_flags_are_handed_over_as_they_were_typed(own):
    """STK-28, INST-161, WEB-335: `flags` has each flag that was given and its value as it was typed, the name that `--bind` was given and not the address it leads to, both of two `--allow-host`, the driver of `--skip`, and of `--env` the variable's name, its value nowhere; and no flag that was not given. The run after it has its own alone."""
    folder = own.tmp / "files of a project's"
    folder.mkdir()
    ok(own.go("--bind", "localhost", "--port=9123", "--allow-host", "one.example", "--allow-host=.two.example", "--mount", str(folder), "--env", "MINE", "--skip", "orchestrator", MINE="a-secret-of-mine"))
    its, given = flags(own), {"localhost", "9123", "one.example", ".two.example", str(folder), "MINE", "orchestrator"}
    assert given <= set(its), f"INST-161: {its}"
    names = {t.lstrip("-") for t in its}
    assert {"bind", "port", "allow-host", "mount", "env", "skip"} <= names and not {"sign-in", "tls-key"} & names, f"INST-161: {its}"
    assert "127.0.0.1" not in its and not [t for t in its if "a-secret-of-mine" in t], f"SEC-122: {its}"
    ok(own.go())
    assert not given & set(flags(own)), f"INST-161: flags of the run before: {flags(own)}"


def test_INST_161_the_name_that_was_bound_is_said_as_it_was_given(own):
    """INST-161 ("with its value"): `--bind localhost`, then none: the line has the name, not the address it led to."""
    ok(own.go("--bind", "localhost"))
    said = left(ok(own.go())).get("--bind") or []
    assert len(said) == 1 and re.search(r"(?<![\w.])localhost(?![\w.])", said[0]), f"INST-161: {said}"


def test_INST_161_a_run_that_did_not_bring_the_stack_up_does_not_count(own, address):
    """INST-161 ("the last run that brought the stack up"): `--port` brings it up, then a run with `--bind` that `stack.up` refuses; then one without either: `--port` is said, `--bind` is not."""
    ok(own.go("--port", "9123"))
    own.stack.fails["stack.up"] = {"error": "port 8787, the web UI's, is taken by another program"}
    assert own.go("--bind", address).returncode == 1
    del own.stack.fails["stack.up"]
    said = left(ok(own.go()))
    assert set(said) == {"--port"} and "9123" in said["--port"][0], f"INST-161: {said}"


# --- the web server's image: STK-34, STK-13, WEB-07, INST-08 -------------------------------------------------------------------------------------------------------------------

def the_web_servers(user) -> dict:
    found = built(user, WEB_SERVER_IMAGE)
    assert len(found) == 1, f"STK-34: install.sh had {len(found)} images of the web server's built: {[b['args']['tag'] for b in user.stack.built]}"
    return found[0]


def recipe(image: dict) -> str:
    return image["files"][image["args"].get("dockerfile") or "Dockerfile"].decode()


def test_STK_34_the_web_servers_image_is_built_through_the_port_from_the_pages_sources(own):
    """STK-34, STK-06, WEB-10: beside the host image one more is built, before `stack.up`: `claude-sandbox-web-server`, by a recipe that takes each image from a registry pinned by its digest, Node's and nginx's among them, and builds the pages in it; its context has the pages' sources and those of the plugins' web parts, no built pages of the host's, and names the commit."""
    (own.root_ / "web/dist").mkdir()
    (own.root_ / "web/dist/index.html").write_text("pages of the host's own")
    own.stub("git", 'case "$*" in *rev-parse*) echo 0123456789abcdef0123456789abcdef01234567 ;; esac\n')
    ok(own.go())
    image, order = the_web_servers(own), [op for op in own.stack.ops() if op in ("image.build", "stack.up")]
    assert order == [*["image.build"] * 4, "stack.up"], f"STK-06: {order}"
    stages, bases = set(), []
    for line in recipe(image).splitlines():
        if found := re.match(r"\s*FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?", line, re.I):
            if found[1].lower() not in stages:
                bases.append(found[1])
            stages.add((found[2] or "").lower())
    assert len(bases) >= 2 and all(re.search(r"@sha256:[0-9a-f]{64}$", b) for b in bases), f"STK-34: not each image is pinned by its digest: {bases}"
    assert [b for b in bases if re.search(r"\bnode\b", b)] and [b for b in bases if "nginx" in b], f"STK-34: {bases}"
    names = image["context"]
    for wanted in ("web/package-lock.json", "web/index.html", "plugins/mermaid/web/package-lock.json"):
        assert [n for n in names if n == wanted or n.endswith("/" + wanted)], f"STK-34: the context has no {wanted}: {names[:30]}"
    held = [t for t in image["files"].values() if t is not None]
    assert b"pages of the host's own" not in held, "STK-34: the pages are the host's, not the build's own"
    assert [t for t in held if b"0123456789abcdef0123456789abcdef01234567" in t] or "0123456789abcdef0123456789abcdef01234567" in str(image["args"]), "STK-34: it does not name the commit it is built from"


def test_STK_34_the_web_servers_image_has_nothing_of_the_user_or_the_host(own):
    """STK-34, STK-16 (ARCHITECTURE.md, The web server's image): neither the user's name nor home or an option is among what it is built from: with another port and name allowed it is the image of before. The host's certificates are, for the build of the pages alone: no line of the recipe copies them, and only a RUN of a stage that stays behind has them mounted.
    (That no layer holds them: test_stack_web_names.py.)"""
    ok(own.go())
    image = the_web_servers(own)
    given = str(image["args"]).encode() + b"".join(t for n, t in image["files"].items() if t is not None and not n.startswith("certificates/"))
    store = next((p for p in ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem", "/etc/ssl/cert.pem") if os.path.isfile(p)), None)
    assert str(own.home).encode() not in given and str(own.root_).encode() not in given, "STK-34: a directory of the user's is in it"
    assert store is None or open(store, "rb").read() in [t for n, t in image["files"].items() if n.startswith("certificates/")], "STK-16: the pages are built without the host's certificates"
    *stages, last = re.split(r"(?im)^\s*FROM\s", recipe(image).replace("\\\n", " "))
    lines = [ln.strip() for stage in stages for ln in stage.splitlines() if "certificates" in ln and not ln.lstrip().startswith("#")]
    assert lines and all(re.match(r"RUN\s+--mount=type=bind,", ln) for ln in lines), f"STK-34: the certificates may be in a layer: {lines}"
    assert "certificates" not in re.sub(r"(?m)^\s*#.*", "", last), "STK-34: the certificates are in the stage that is the image"
    everything = [ln for stage in (*stages, last) for ln in stage.splitlines() if re.match(r"\s*(COPY|ADD)\s+(--(?!from)\S+\s+)*\.?/?\s", ln)]
    assert not everything, f"STK-34: the whole context is copied, the certificates with it: {everything}"
    ok(own.go("--port", "9123", "--allow-host", "one.example"))
    assert not own.stack.built, f"STK-34: built again for an option: {[b['args']['tag'] for b in own.stack.built]}"


def test_STK_34_STK_39_the_web_servers_image_is_built_anew_for_its_own_inputs_alone(own):
    """STK-34, STK-39, INST-25: nothing changed: none is built. A page's source, or the pages' lock file changed: the web server's alone. One of a plugin's web part: the web server's too. A service's or a driver's code: the services' or the drivers' alone. A test of the pages: none."""
    ok(own.go())
    ok(own.go())
    assert not own.stack.built, f"STK-34, INST-25: built again though nothing changed: {[b['args']['tag'] for b in own.stack.built]}"
    page = next(p for p in sorted((own.root_ / "web/src").rglob("*.tsx")))
    part = next(p for p in sorted((own.root_ / "plugins/mermaid/web").rglob("*")) if p.suffix in (".ts", ".tsx"))
    tests = own.root_ / "web/tests/unit/New.test.tsx"
    tests.parent.mkdir(parents=True)
    tests.write_text("")
    for what, file, wanted in (("a page's source", page, [WEB_SERVER_IMAGE]), ("the pages' lock file", own.root_ / "web/package-lock.json", [WEB_SERVER_IMAGE]),
                               ("a service's code", own.root_ / "src/services/credentials/host/daemon.py", [SERVICES_IMAGE]), ("a driver's code", own.root_ / "drivers/web/main.py", [DRIVERS_IMAGE]), ("a test of the pages", tests, [])):
        with file.open("a") as f:
            f.write("\n")
        ok(own.go())
        found = [name for name in (*OF_THE_SANDBOX, WEB_SERVER_IMAGE) if built(own, name)]
        assert found == wanted and len(own.stack.built) == len(wanted), f"STK-34, STK-05: {what} changed, and built were {[b['args']['tag'] for b in own.stack.built]}"
    with part.open("a") as f:
        f.write("\n")
    ok(own.go())
    assert built(own, WEB_SERVER_IMAGE), "STK-34, WEB-10: a plugin's web part changed, and the web server's image was not built"


def test_STK_34_a_build_that_fails_stops_it_and_leaves_the_stack(own):
    """STK-34: the web server's image alone cannot be built (a pinned image cannot be fetched, say): exit status 1, naming the image, and no `stack.up`: the containers run on as they are."""
    own.stack.fails[f"image.build {WEB_SERVER_IMAGE}"] = {"exit": 1}
    assert WEB_SERVER_IMAGE in refused(own)
    assert "image.build" in own.stack.ops()


def test_STK_13_INST_135_earlier_images_of_the_web_servers_go_but_one_that_is_used(own):
    """STK-13, INST-135: a new image of the web server's was built: the one of before is gone, and the sandbox's own are there still; one that a container of the user's uses stays."""
    def now(name: str) -> str:
        found = next((i["id"] for i in own.stack.images if f"{name}:latest" in i["tags"]), None)
        assert found, f"STK-39: there is no image {name}"
        return found

    def another():
        with (own.root_ / "web/index.html").open("a") as f:
            f.write("\n")
        ok(own.go())
        return now(WEB_SERVER_IMAGE)
    by_hand = own.stack.image(None, **{"claude-sandbox.inputs": "hand"})
    ok(own.go())
    first, others = now(WEB_SERVER_IMAGE), {now(image) for image in OF_THE_SANDBOX}
    second = another()
    there = {i["id"] for i in own.stack.images}
    assert second != first and first not in there, "STK-13: the web server's image of before is there still"
    assert {*others, by_hand} <= there, "INST-135: another image is gone"
    own.stack.containers.append({"id": "c1", "name": "x", "image": second})
    third = another()
    assert third != second and second in {i["id"] for i in own.stack.images}, "STK-13: an image that a container uses was removed"


def test_WEB_07_INST_08_install_sh_needs_and_installs_no_Node(own):
    """WEB-07, INST-08: a host without `node` and `npm`: install.sh sets the web UI up all the same, asks for neither, fetches nothing for it and puts no Node into the home."""
    assert not [t for t in ("node", "npm") if (own.stubs / t).exists() or (own.system / t).exists()], "the check itself: the host has Node"
    done = ok(own.go())
    assert web(own), "the check itself"
    assert not re.search(r"\b(Node|npm|nodejs\.org)\b", done.stdout + done.stderr) and not calls(done, "curl"), f"WEB-07: {done.stdout[-1500:]}{done.stderr[-800:]} {done.log}"
    assert not [p for p in own.home.rglob("*") if p.name in ("node", "npm")], "INST-08: there is a Node in the home"
