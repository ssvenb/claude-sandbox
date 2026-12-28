"""src/orchestration/host/stack.py: install.sh's and run.sh's part of the services' stack over the runtime port, the broker stood in for: what the host image is made
of (STK-05, STK-16), when it is built and which images go (STK-13), and what stops it (STK-09, STK-15)."""
import base64
import io
import json
import os
import shutil
import types
from pathlib import Path

import pytest
from support.harness import REPO

from common.host import Die
from orchestration.host import Failed, Refused, image, stack

ME = str(os.getuid())


# A driver that is published, by a server whose image it has a recipe of.
D = {"containers": {"d": {"command": ["main.py"], "networks": ["services", "within"]}, "d-server": {"image": image.WEB_SERVER_REPOSITORY, "recipe": "server/Dockerfile", "takes": ["pages", "plugins/*/web"], "networks": ["within"]},
                    "sign-in": {"image": f"registry.example.com/x:1@sha256:{'0' * 64}", "networks": ["front", "signed"]}}, "networks": {"within": {"isolated": True}, "signed": {"isolated": True}, "front": {}},
     "published": {"asks": "d", "container": "d-server", "port": 8080, "network": "front", "signIn": {"container": "sign-in", "port": 4180, "network": "signed"}, "arguments": {}}}


@pytest.fixture
def root(tmp_path):
    """A checkout of what the images are made of, small."""
    root = tmp_path / "a checkout"
    for file, text in {"Dockerfile": "FROM x\n", "src/a/host/x.py": "1\n", "src/a/tests/unit/test_x.py": "t\n", "src/a/host/__pycache__/x.pyc": "c\n", "plugins/p/plugin.json": '{"hostPackages": ["openssl", "jq"]}',
                       "plugins/p/tests/test_p.py": "t\n", "plugins/p/.env.local": "SECRET\n", "plugins/p/k.private-key.pem": "SECRET\n", "plugins/q/plugin.json": "{}",
                       "agents/a/agent.json": '{"hostPackages": ["openssl", "git"]}', "drivers/d/main.py": "d\n", "drivers/d/tests/unit/test_d.py": "t\n", "drivers/d/server/nginx.conf": "n\n", "drivers/d/server/Dockerfile": "FROM y\n", "drivers/d/driver.json": json.dumps(D),
                       "drivers/e/driver.json": '{"containers": {"e": {"command": ["main.py"]}}}', "drivers/f/driver.json": "{}", "pages/x.ts": "w\n", "pages/dist/index.html": "d\n", "pages/tests/x.test.ts": "t\n", "pages/spec/REQUIREMENTS.md": "r\n",
                       "plugins/p/spec/REQUIREMENTS.md": "r\n", "plugins/p/README.md": "r\n", "plugins/p/web/README.md": "r\n", "plugins/p/web/node_modules/y/index.js": "m\n",
                       "plugins/p/web/index.tsx": "import { x } from './x';\nimport K from '../known/k.json';\nimport S from '../../../../etc/secret';\n", "plugins/p/known/k.json": "{}\n", "plugins/p/known/other.json": "{}\n", "uv.lock": "l\n", "pyproject.toml": "p\n", ".git/config": "SECRET\n", ".env": "SECRET\n",
                       "src/broker/compose.yml": (REPO / "src/broker/compose.yml").read_text()}.items():
        (root / file).parent.mkdir(parents=True, exist_ok=True)
        (root / file).write_text(text)
    shutil.copy(REPO / ".dockerignore", root / ".dockerignore")
    (root / "plugins/p/link").symlink_to("plugin.json")
    return root


class Port:
    """The runtime port: `.images` as image.list answers them, `.built` each image.build with the files of its context, `.removed` ids, `.status` a build's."""

    def __init__(self):
        self.images, self.built, self.removed, self.status, self.fails = [], [], [], 0, None

    def ask(self, op, args):
        if self.fails:
            raise self.fails
        if op == "image.list":
            return [i for i in self.images if "name" not in args or any(n.startswith(args["name"] + ":") for n in i["names"])]
        assert op == "image.remove"
        self.removed += args["ids"]

    def attached(self, op, args):
        context = Path(args["context"])
        self.built.append({**args, "files": {str(p.relative_to(context)): p.read_bytes() if not p.is_symlink() else os.readlink(p) for p in context.rglob("*") if p.is_symlink() or p.is_file()}})
        if not self.status:
            for i in self.images:
                i["names"] = []
            self.images.append({"id": f"i{len(self.images)}", "names": [f"{args['name']}:latest"], "labels": {**args["labels"], image.OWNER: ME}})
        return self.status


@pytest.fixture
def port(monkeypatch):
    port = Port()
    monkeypatch.setattr(stack.runtime, "Runtime", lambda: port)
    return port


def test_STK_05_the_image_is_made_of_the_checkouts_code_its_lock_the_hosts_certificates_and_the_manifests_packages(root, port, monkeypatch, tmp_path):
    (tmp_path / "ca.crt").write_text("CERTIFICATES")
    monkeypatch.setattr(stack, "STORES", ("/nonexistent", str(tmp_path / "ca.crt"), str(root / "uv.lock")))
    stack.build(root)
    [built] = port.built
    assert built["args"]["HOST_PACKAGES"] == "git jq openssl" and built["args"]["USER_UID"] == ME and built["labels"][image.HOST_LABEL]
    code = {f.removeprefix("checkout/") for f in built["files"] if f.startswith("checkout/")}
    assert code == {"Dockerfile", ".dockerignore", "src/a/host/x.py", "src/broker/compose.yml", "plugins/p/plugin.json", "plugins/p/link", "plugins/q/plugin.json", "agents/a/agent.json", "drivers/d/main.py", "drivers/d/driver.json", "drivers/e/driver.json", "drivers/f/driver.json", "drivers/d/server/nginx.conf", "drivers/d/server/Dockerfile", "plugins/p/web/index.tsx", "plugins/p/known/k.json", "plugins/p/known/other.json"}
    assert {k: v for k, v in built["files"].items() if not k.startswith("checkout/") and k != "Dockerfile"} == {
        "environment/uv.lock": b"l\n", "environment/pyproject.toml": b"p\n", "certificates/host.crt": b"CERTIFICATES", "commit": b"unknown\n"}
    assert built["files"]["Dockerfile"] == stack.RECIPE.read_bytes() and b"SECRET" not in b"".join(v for v in built["files"].values() if isinstance(v, bytes))


def test_STK_05_it_is_kept_while_nothing_it_is_made_of_changes_and_built_for_each_that_does(root, port, monkeypatch):
    stack.build(root)
    for file, anew in (("src/a/tests/unit/test_x.py", False), ("plugins/p/spec/REQUIREMENTS.md", False), ("plugins/p/README.md", False), ("pages/x.ts", False), (".git/config", False), ("src/a/host/x.py", True), ("uv.lock", True), ("agents/a/agent.json", True)):
        before = len(port.built)
        if file != "agents/a/agent.json":
            (root / file).write_text("another\n")
        else:
            (root / file).write_text('{"hostPackages": ["curl"]}')
        stack.build(root)
        assert len(port.built) - before == anew, file
    (root / "src/a/host/x.py").chmod(0o755)  # which an agent's image goes by, too
    before = len(port.built)
    stack.build(root)
    os.utime(root / "src/a/host/x.py", (1, 1))
    monkeypatch.setattr(stack, "commit", lambda root: "another")
    stack.build(root)
    assert len(port.built) == before + 1


def test_the_code_in_the_image_gives_an_agents_image_the_digest_the_checkout_does(tmp_path):
    """ARCHITECTURE.md, The host image: the sandbox service is to build the agents' images from there."""
    stack.lay_out(REPO, tmp_path)
    assert image.inputs(tmp_path / "checkout", ["A=1"]) == image.inputs(REPO, ["A=1"])


def test_STK_34_the_web_servers_image_is_made_of_the_pages_sources_and_what_they_import_and_nothing_of_the_users(root, port, monkeypatch):
    monkeypatch.setattr(stack, "certificates", lambda into: None)  # the next test's
    stack.build_web_server(root)
    [built] = port.built
    assert set(built["files"]) == {"Dockerfile", "nginx.conf", "commit", "checkout/pages/x.ts", "checkout/plugins/p/web/index.tsx", "checkout/plugins/p/known/k.json"}
    assert built["name"] == image.WEB_SERVER_REPOSITORY and built["args"] == {} and built["labels"][image.KIND_LABEL] == "web-server" and built["files"]["Dockerfile"] == b"FROM y\n"
    for file, anew in (("pages/tests/x.test.ts", False), ("pages/dist/index.html", False), ("pages/spec/REQUIREMENTS.md", False), ("plugins/p/web/README.md", False), ("src/a/host/x.py", False), ("drivers/d/main.py", False), ("plugins/p/known/other.json", False), ("plugins/p/known/k.json", True), ("pages/x.ts", True), ("drivers/d/server/nginx.conf", True), ("drivers/d/server/Dockerfile", True)):
        before = len(port.built)
        (root / file).write_text("another\n")
        stack.build_web_server(root)
        assert len(port.built) - before == anew, file


def test_STK_16_STK_34_the_page_build_has_the_hosts_certificates_mounted_and_they_make_the_image_no_other(root, port, monkeypatch, tmp_path):
    """Behind a proxy that opens TLS npm reaches its registry by them. They are in the context; that no layer has them is the recipe's to see to."""
    store = tmp_path / "ca.crt"
    store.write_text("CERTIFICATES")
    monkeypatch.setattr(stack, "STORES", (str(store),))
    stack.build_web_server(root)
    [built] = port.built
    assert [name for name, its in built["files"].items() if its == b"CERTIFICATES"] == ["certificates/host.crt"]
    for text in ("OTHERS", None):
        store.write_text(text) if text else store.unlink()
        stack.build_web_server(root)
        assert len(port.built) == 1, "another store alone makes another image, which CI's would never be"


def test_CMP_14_an_image_that_no_drivers_manifest_has_a_recipe_of_is_not_built(root, port):
    shutil.rmtree(root / "drivers/d")
    with pytest.raises(Die, match="no driver's manifest has a container of the image claude-sandbox-web-server"):
        stack.build_web_server(root)


def test_a_build_that_fails_stops_it(root, port):
    port.status = 3
    for build, name in ((stack.build, image.HOST_REPOSITORY), (stack.build_web_server, image.WEB_SERVER_REPOSITORY)):
        with pytest.raises(Die, match=f"{name} was not built .exit status 3.*run on as they are"):
            build(root)


@pytest.mark.parametrize("packages", ['"openssl"', '["a b"]', '["$(x)"]', '[1]', '["-y"]'])
def test_a_manifests_packages_that_are_none_are_refused_naming_it(root, packages):
    (root / "plugins/q/plugin.json").write_text(f'{{"hostPackages": {packages}}}')
    with pytest.raises(Die, match="plugins/q/plugin.json: hostPackages"):
        stack.packages(root)


def test_STK_13_INST_135_the_users_earlier_host_images_go_and_no_other(port):
    def one(name, **labels):
        return {"id": name, "names": [f"{name}:latest"] if name in (image.HOST_REPOSITORY, image.WEB_SERVER_REPOSITORY) else [], "labels": {image.LABEL: "x", image.OWNER: ME, **labels}}
    port.images = [one("old", **{image.HOST_LABEL: "1"}), one(image.HOST_REPOSITORY, **{image.HOST_LABEL: "1"}), one("an agents"), one("anothers", **{image.HOST_LABEL: "1", image.OWNER: "0"})]
    stack.tidy()
    assert port.removed == ["old"]
    port.images, port.removed = [one("old", **{image.HOST_LABEL: "1"})], []  # the one there is lost its name: none is known to be the stack's
    stack.tidy()
    assert port.removed == []
    web = {image.KIND_LABEL: "web-server"}
    port.images = [one(image.HOST_REPOSITORY, **{image.HOST_LABEL: "1"}), one("old web", **web), one(image.WEB_SERVER_REPOSITORY, **web), one("a projects", **{image.KIND_LABEL: "project"})]
    stack.tidy()
    assert port.removed == ["old web"]


@pytest.fixture
def broker(monkeypatch):
    """The broker: `.said` what `stack.status` or `stack.token` answers, or raises (of a list, the next); `.ops` what it was asked, `.options` what each `stack.up` was handed."""
    b = types.SimpleNamespace(said=None, ops=[], there="/run/x.sock", options=[])

    def ask(op, args=None, env=None):
        b.ops.append(op)
        if op == "up":
            b.options.append(args)
        said = b.said.pop(0) if isinstance(b.said, list) else b.said
        if isinstance(said, Exception):
            raise said
        return said if op != "up" else None
    monkeypatch.setattr(stack.docker, "stack", ask)
    monkeypatch.setattr(stack.docker, "broker_socket", lambda env=None: b.there)
    return b


def handed_over(monkeypatch, what=None):
    monkeypatch.setattr(stack.sys, "stdin", io.StringIO(json.dumps({"environment": "A=1\n"} if what is None else what)))


VERSION = int(stack.VERSION.search((REPO / "src/broker/compose.yml").read_text())[1])


def test_STK_09_without_a_broker_a_file_or_this_versions_it_says_what_root_is_to_run(root, broker):
    for there, said, why in ((None, None, "no Docker broker"), ("/x", Refused("refused: there is no compose file /etc/x"), "there is no compose file"),
                             ("/x", {"template": VERSION + 1, "docker": "28.0.4"}, f"version {VERSION + 1}"), ("/x", {"template": None, "docker": "28.0.4"}, "version None")):
        broker.there, broker.said = there, said
        with pytest.raises(Die, match=why) as e:
            stack.check(root)
        assert f"sudo '{root}/install-host.sh' --user " in str(e.value)
    broker.said = {"template": VERSION, "docker": "28.0.4"}
    stack.check(root)


@pytest.mark.parametrize("version, old", [("27.5.1", True), ("20.10.24", True), ("", True), ("28.0.0", False), ("28.0.0-rc.1", False), ("29.1", False), ("100.0.0", False)])
def test_STK_15_the_engine_is_28_0_or_later(root, broker, version, old):
    broker.said = {"template": VERSION, "docker": version}
    if old:
        with pytest.raises(Die, match=f"Docker Engine {version} is too old: .*28.0"):
            stack.check(root)
    else:
        stack.check(root)


def test_STK_21_the_stack_is_brought_up_and_nothing_is_made_in_the_home(root, broker, port, tmp_path, monkeypatch, capsys):
    """The directories the stack mounts lie in its volume, which is root's program's to make."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    port.fails = Failed("Docker is busy")
    handed_over(monkeypatch)
    stack.up(root)
    assert broker.ops == ["up"] and broker.options == [{"environment": "A=1\n"}] and not list(home.iterdir())
    assert "earlier images not removed: Docker is busy" in capsys.readouterr().err


def test_what_fails_is_said_as_install_shs(root, broker, capsys):
    broker.said = Failed("port 17813 of 127.0.0.1 is taken")
    assert stack.main(["check", str(root)]) == 1 and capsys.readouterr().err == "❌ install.sh: port 17813 of 127.0.0.1 is taken\n"
    assert stack.main(["x"]) == 2


def test_the_adapter_asks_the_broker_and_without_one_says_there_is_no_stack(monkeypatch):
    from orchestration.host import docker
    with pytest.raises(Refused, match="Docker broker"):
        docker.stack("up", env={"CLAUDE_SANDBOX_STACK": "", "PATH": ""})
    assert json.dumps(sorted(docker.api.OPS)).count('"stack.') == 6


# --- run.sh's token (SEC-125) ------------------------------------------------------------------------------------------

def test_SEC_125_the_token_is_printed_as_the_broker_gives_it_and_nothing_else(broker, capsys):
    broker.said = "driver." + "0a" * 32
    assert stack.main(["token", "run.sh"]) == 0 and broker.ops == ["token"]
    said = capsys.readouterr()
    assert (said.out, said.err) == (broker.said, "")


@pytest.mark.parametrize("said, why", [(Refused("refused: not for you"), "(not for you)"), (Failed("the broker does not answer"), "(the broker does not answer)"), (ValueError("no JSON"), "no JSON"), (None, "is no token"), ("", "is no token"),
                                       ("driver.0a", "is no token"), ("executor." + "0a" * 32, "is no token"), ("driver." + "0a" * 32 + "\n", "is no token"), ({"token": "x"}, "is no token")])
def test_SEC_125_an_answer_that_is_no_token_is_refused_naming_install_sh_by_the_name_run_sh_has(broker, capsys, said, why):
    broker.said = said
    assert stack.main(["token", "claude-sandbox"]) == 1
    out, err = capsys.readouterr()
    assert out == "" and err.startswith("❌ claude-sandbox: ") and why in err and "run ./install.sh" in err and "0a0a" not in err


# --- run.sh's export and import (CFG-30, CFG-31) -----------------------------------------------------------------------

def test_CFG_31_an_export_is_printed_as_the_broker_gives_it_and_nothing_else(broker, capsys):
    broker.said = {"roles": {"r": {"label": "é\ud800"}}}
    assert stack.main(["export", "run.sh"]) == 0 and broker.ops == ["export"]
    said = capsys.readouterr()
    assert json.loads(said.out) == broker.said and said.out.isascii() and said.err == ""


def test_CFG_30_an_import_is_handed_to_the_broker_and_what_was_put_there_is_printed(broker, monkeypatch, capsys):
    broker.said = ["settings", "project p"]
    asked = []
    monkeypatch.setattr(stack.docker, "stack", lambda op, args=None: asked.append((op, args)) or broker.said)
    handed_over(monkeypatch, {"settings": {}})
    assert stack.main(["import", "run.sh"]) == 0 and asked == [("import", {"what": {"settings": {}}})] and json.loads(capsys.readouterr().out) == broker.said


@pytest.mark.parametrize("op", ["export", "import"])
@pytest.mark.parametrize("said, why", [(Refused("refused: project q: no; project r: no"), ": project q: no; project r: no\n"), (Failed("nobody answers"), ": nobody answers\n"), (None, "is no ")])
def test_CFG_32_why_not_is_said_by_the_name_run_sh_has(broker, monkeypatch, capsys, op, said, why):
    broker.said = said
    handed_over(monkeypatch, {})
    assert stack.main([op, "claude-sandbox"]) == 1
    out, err = capsys.readouterr()
    assert out == "" and err.startswith("❌ claude-sandbox: ") and why in err


# --- the certificates added to the host (STK-37), and whether all are ready (STK-06) ---------------------------------------------

def test_STK_37_each_file_added_to_the_host_is_read_with_its_path(tmp_path):
    (tmp_path / "a folder/b").mkdir(parents=True)
    (tmp_path / "ours.crt").write_bytes(b"\xff1"), (tmp_path / "a folder/b/$x.crt").write_text("2"), (tmp_path / "link.crt").symlink_to("ours.crt"), (tmp_path / "gone.crt").symlink_to("none")
    of = lambda data: base64.b64encode(data).decode()  # noqa: E731
    assert stack.added(tmp_path) == {"a folder/b/$x.crt": of(b"2"), "ours.crt": of(b"\xff1"), "link.crt": of(b"\xff1")} and stack.added(tmp_path / "none") == {}


def test_STK_37_more_than_640_kib_of_them_stop_it_naming_the_size_and_the_limit(tmp_path):
    (tmp_path / "a.crt").write_bytes(b"x" * (400 << 10)), (tmp_path / "b.crt").write_bytes(b"x" * (240 << 10))
    assert len(stack.added(tmp_path)) == 2
    (tmp_path / "b.crt").write_bytes(b"x" * (300 << 10))
    with pytest.raises(Die, match="hold 700.0 KiB together, and the sandbox takes 640 KiB at most"):
        stack.added(tmp_path)


def test_STK_06_it_is_waited_for_until_every_container_is_ready_and_those_that_are_not_are_named(root, broker, monkeypatch, capsys):
    monkeypatch.setattr(stack, "LOOK", 0.01)
    of = lambda **ready: {"containers": {n: {"ready": r} for n, r in ready.items()}}  # noqa: E731
    broker.said = [of(agent=False, sweep=False), of(agent=True, sweep=False), of(agent=True, sweep=True)]
    stack.ready(root)
    assert broker.ops == ["status"] * 3 and "every container is ready" in capsys.readouterr().out
    monkeypatch.setattr(stack, "READY", 0.05)
    broker.said = of(agent=True, sweep=False)
    with pytest.raises(Die) as e:
        stack.ready(root)
    assert "sudo journalctl -t claude-sandbox-sweep" in str(e.value) and "systemctl status claude-sandbox-stack.service" in str(e.value) and "-t claude-sandbox-agent" not in str(e.value)


# --- what the drivers' flags say about the stack (STK-28) ----------------------------------------------

CLIENT = {"OAUTH2_PROXY_CLIENT_ID": "id", "OAUTH2_PROXY_CLIENT_SECRET": "secret", "OAUTH2_PROXY_COOKIE_SECRET": "cookie"}


@pytest.fixture
def asked(root, broker, monkeypatch, capsys, tmp_path):
    """What stack.py answers for `given`, {option: value or values}, each flag called after its option."""
    for name in [n for n in os.environ if n.startswith("OAUTH2_PROXY_")]:
        monkeypatch.delenv(name)
    broker.said = {"options": {"flags": [["--at-port", "1"]]}}
    (tmp_path / "added").mkdir()
    (tmp_path / "added/a.crt").write_text("x")
    monkeypatch.setattr(stack, "CERTIFICATES", tmp_path / "added")

    def ask(without=(), **given):
        given = {option.replace("__", "."): {"flag": f"--{option}", "values": values if isinstance(values, list) else [values]} for option, values in given.items()}
        monkeypatch.setattr(stack.sys, "stdin", io.StringIO(json.dumps({"without": list(without), "given": given, "flags": [["--at", "h"]]})))
        stack.options(root)
        return json.loads(capsys.readouterr().out)
    return ask


def test_SEC_146_a_manifest_that_roots_program_refuses_ends_it_with_what_that_says(root, monkeypatch, capsys):
    (root / "drivers/other").mkdir()
    (root / "drivers/other/driver.json").write_text(json.dumps({"containers": {"other": {}}, "published": {"asks": "other"}}))
    monkeypatch.setattr(stack.sys, "stdin", io.StringIO(json.dumps({"without": [], "given": {}, "flags": []})))
    with pytest.raises(Die, match="drivers/d/driver.json and drivers/other/driver.json are both published"):
        stack.options(root)


def test_INST_109_without_a_flag_it_is_loopback(asked):
    assert asked() == {"options": {"without": [], "d": {"address": "127.0.0.1", "port": 8787, "names": [], "demo_ports": False}, "flags": [["--at", "h"]], "certificates": {"a.crt": "eA=="}}, "flags": [["--at-port", "1"]], "published": True}


def test_INST_26_a_skipped_web_driver_has_no_option_and_a_driver_without_a_container_is_none_of_the_stacks(asked):
    assert asked(["d", "e", "f"], d__port="1") == {"options": {"without": ["d", "e"], "flags": [["--at", "h"]], "certificates": {"a.crt": "eA=="}}, "flags": [["--at-port", "1"]], "published": False}


@pytest.mark.parametrize("bind, there, found", [("127.0.0.1", None, ("127.0.0.1", False, [])), ("localhost", ["::1", "127.0.0.1"], ("127.0.0.1", False, ["localhost"])), ("0.0.0.0", None, ("0.0.0.0", True, [])), ("vpn.box", ["192.0.2.1", "10.9.8.7"], ("10.9.8.7", True, ["vpn.box"]))])
def test_INST_29_a_name_becomes_the_address_of_this_machine_that_it_leads_to(asked, monkeypatch, bind, there, found):
    if there:
        monkeypatch.setattr(stack.socket, "getaddrinfo", lambda name, *a, **k: [(0, 0, 0, "", (at, 0)) for at in there])
    monkeypatch.setattr(stack.docker.root_stack, "is_there", lambda address: address != "192.0.2.1")
    web = asked(d__address=bind, d__port="9123", d__names=["a.example"])["options"]["d"]
    assert (web["address"], web["demo_ports"], web["names"]) == (found[0], found[1], [*found[2], "a.example"]) and web["port"] == 9123


def test_the_sign_in_has_its_defaults_its_files_as_they_are_now_and_its_variables(asked, monkeypatch, tmp_path, capsys):
    for name, value in CLIENT.items():
        monkeypatch.setenv(name, value)
    (tmp_path / "crt").write_text("c\n"), (tmp_path / "key").write_text("k\n")
    its = {"host": "box.example", "port": 4180, "domain": "levatioai.com", "flags": [], "names": [], "client_id": "id", "client_secret": "secret", "cookie_secret": "cookie"}
    assert asked(d__sign_in__host="box.example")["options"]["d"] == {"sign_in": its}
    found = asked(d__sign_in__host="box.example", d__sign_in__port="4443", d__sign_in__flags=["--prompt=x", "--auth-logging"], d__names=["n"], d__sign_in__tls_cert=str(tmp_path / "crt"), d__sign_in__tls_key=str(tmp_path / "key"))
    assert found["options"]["d"] == {"sign_in": {**its, "port": 4443, "flags": ["--prompt=x", "--auth-logging"], "names": ["n"], "tls_cert": "c\n", "tls_key": "k\n"}}


@pytest.mark.parametrize("given, env, says", [
    ({"d__address": "192.0.2.1"}, {}, "--d__address 192.0.2.1: 192.0.2.1 is no address of this machine's"), ({"d__address": "no.such.invalid"}, {}, "--d__address no.such.invalid: it leads to no address"),
    ({"d__port": "x"}, {}, "--d__port: not a port"), ({"d__port": "80"}, {}, "--d__port: not a port from 1024"), ({"d__port": "17810"}, {}, "--d__port: 17810 is a port of the sandbox's own"), ({"d__names": ["a b"]}, {}, "--d__names: 'a b'"),
    ({"d__sign_in__port": "4443"}, {}, "--d__sign_in__port is the sign-in's, which is not asked for"), ({"d__sign_in__host": "h", "d__sign_in__tls_key": "/k"}, CLIENT, "--d__sign_in__tls_key is given alone"),
    ({"d__sign_in__host": "h"}, {"OAUTH2_PROXY_CLIENT_ID": "of-mine"}, "OAUTH2_PROXY_CLIENT_SECRET is not set"), ({"d__sign_in__host": "h"}, {**CLIENT, "OAUTH2_PROXY_UPSTREAMS": "x"}, "OAUTH2_PROXY_UPSTREAMS is set"),
    ({"d__sign_in__host": "h", "d__sign_in__flags": ["--banner=x", "--upstream=y"]}, CLIENT, "--d__sign_in__flags: '--upstream' is not let through"),
    ({"d__sign_in__host": "h", "d__sign_in__tls_cert": "/none", "d__sign_in__tls_key": "/none"}, CLIENT, "--d__sign_in__tls_cert /none: it cannot be read"),
], ids=lambda v: None if isinstance(v, dict) else v[:40])
def test_STK_32_SEC_77_what_is_not_to_be_stops_it_naming_the_flag_or_the_variable(asked, monkeypatch, given, env, says):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(Die) as e:
        asked(**given)
    assert says in str(e.value) and "of-mine" not in str(e.value) and "cookie" not in str(e.value).replace("cookie-", "")


def test_the_web_uis_own_port_is_ignored_with_the_sign_in_and_that_is_said(asked, monkeypatch, root, capsys):
    for name, value in CLIENT.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(stack, "warn", lambda who, text: said.append(text))
    said = []
    assert "9123" not in json.dumps(asked(d__sign_in__host="h", d__port="9123")) and len(said) == 1 and "--d__port is ignored" in said[0]
