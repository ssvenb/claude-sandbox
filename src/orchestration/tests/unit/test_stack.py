"""src/orchestration/host/stack.py: install.sh's part of the services' stack over the runtime port, the broker stood in for: what the host image is made
of (STK-05, STK-16), when it is built and which images go (STK-13), and what stops it (STK-09, STK-15)."""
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


@pytest.fixture
def root(tmp_path):
    """A checkout of what the image is made of, small."""
    root = tmp_path / "a checkout"
    for file, text in {"Dockerfile": "FROM x\n", "src/a/host/x.py": "1\n", "src/a/tests/unit/test_x.py": "t\n", "src/a/host/__pycache__/x.pyc": "c\n", "plugins/p/plugin.json": '{"hostPackages": ["openssl", "jq"]}',
                       "plugins/p/tests/test_p.py": "t\n", "plugins/p/.env.local": "SECRET\n", "plugins/p/k.private-key.pem": "SECRET\n", "plugins/q/plugin.json": "{}",
                       "agents/a/agent.json": '{"hostPackages": ["openssl", "git"]}', "drivers/d/main.py": "d\n", "drivers/d/tests/unit/test_d.py": "t\n", "web/x.ts": "w\n", "uv.lock": "l\n", "pyproject.toml": "p\n", ".git/config": "SECRET\n", ".env": "SECRET\n",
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
    assert code == {"Dockerfile", ".dockerignore", "src/a/host/x.py", "src/broker/compose.yml", "plugins/p/plugin.json", "plugins/p/link", "plugins/q/plugin.json", "agents/a/agent.json", "drivers/d/main.py"}
    assert {k: v for k, v in built["files"].items() if not k.startswith("checkout/") and k != "Dockerfile"} == {
        "environment/uv.lock": b"l\n", "environment/pyproject.toml": b"p\n", "certificates/host.crt": b"CERTIFICATES", "commit": b"unknown\n"}
    assert built["files"]["Dockerfile"] == stack.RECIPE.read_bytes() and b"SECRET" not in b"".join(v for v in built["files"].values() if isinstance(v, bytes))


def test_STK_05_it_is_kept_while_nothing_it_is_made_of_changes_and_built_for_each_that_does(root, port, monkeypatch):
    stack.build(root)
    for file, anew in (("src/a/tests/unit/test_x.py", False), ("web/x.ts", False), (".git/config", False), ("src/a/host/x.py", True), ("uv.lock", True), ("agents/a/agent.json", True)):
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


def test_a_build_that_fails_stops_it(root, port):
    port.status = 3
    with pytest.raises(Die, match="was not built .exit status 3.*run on as they are"):
        stack.build(root)


@pytest.mark.parametrize("packages", ['"openssl"', '["a b"]', '["$(x)"]', '[1]', '["-y"]'])
def test_a_manifests_packages_that_are_none_are_refused_naming_it(root, packages):
    (root / "plugins/q/plugin.json").write_text(f'{{"hostPackages": {packages}}}')
    with pytest.raises(Die, match="plugins/q/plugin.json: hostPackages"):
        stack.packages(root)


def test_STK_13_INST_135_the_users_earlier_host_images_go_and_no_other(port):
    def one(name, **labels):
        return {"id": name, "names": [f"{name}:latest"] if name == image.HOST_REPOSITORY else [], "labels": {image.LABEL: "x", image.OWNER: ME, **labels}}
    port.images = [one("old", **{image.HOST_LABEL: "1"}), one(image.HOST_REPOSITORY, **{image.HOST_LABEL: "1"}), one("an agents"), one("anothers", **{image.HOST_LABEL: "1", image.OWNER: "0"})]
    stack.tidy()
    assert port.removed == ["old"]
    port.images, port.removed = [one("old", **{image.HOST_LABEL: "1"})], []  # the one there is lost its name: none is known to be the stack's
    stack.tidy()
    assert port.removed == []


@pytest.fixture
def broker(monkeypatch):
    """The broker: `.said` what `stack.status` answers, or raises (of a list, the next); `.ops` what it was asked, `.options` what each `stack.up` was handed; `.refuses` {a mount's path: why}."""
    b = types.SimpleNamespace(said=None, ops=[], there="/run/x.sock", options=[], refuses={})

    def ask(op, args=None, env=None):
        b.ops.append(op)
        if op == "up":
            b.options.append(args)
            for m in args["mounts"]:
                if m["path"] in b.refuses:
                    raise Refused(f"refused: the option mounts: {m['path']!r}: {b.refuses[m['path']]}")
        said = b.said.pop(0) if isinstance(b.said, list) else b.said
        if isinstance(said, Exception):
            raise said
        return said if op == "status" else None
    monkeypatch.setattr(stack.docker, "stack", ask)
    monkeypatch.setattr(stack.docker, "broker_socket", lambda env=None: b.there)
    return b


def options(monkeypatch, *mounts, environment="A=1\n"):
    monkeypatch.setattr(stack.sys, "stdin", io.StringIO(json.dumps({"mounts": list(mounts), "environment": environment})))


def mount(path, named=False, write=False, **more):
    return {"path": str(path), "source": str(path), "write": write, "named": named, **more}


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


def test_STK_06_each_directory_the_stack_mounts_is_made_before_it_comes_up_and_one_there_is_kept(root, broker, port, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    state = tmp_path / "home/.local/state/claude-sandbox"
    (state / "agent").mkdir(parents=True)
    (state / "agent/kept").write_text("x")
    (state / "credproxy").symlink_to("/nonexistent/elsewhere")  # root's program is to say what is wrong with it
    port.fails = Failed("Docker is busy")
    options(monkeypatch)
    stack.up(root)
    assert sorted(p.name for p in state.iterdir()) == ["agent", "credentials", "credproxy", "delegation", "plugin-data", "runs", "sessions", "volumes"] and broker.ops == ["up"]
    assert (state / "credentials").stat().st_mode & 0o777 == 0o700 and (state / "agent/kept").exists() and (state / "credproxy").is_symlink()
    assert "earlier host images not removed: Docker is busy" in capsys.readouterr().err


def test_STK_06_each_directory_on_the_way_is_the_users_alone_too_wherever_it_lies(root, broker, port, tmp_path, monkeypatch):
    """The sandbox service's: some beside the state directory, one in a directory another service has, which may come after it. None is made past a link, nor root's own directory."""
    lines = "".join(f'      - {{type: bind, source: /run/x, target: "@HOME@/{d}", bind: {{create_host_path: false}}}}\n' for d in (
        ".local/state/claude-sandbox/agent/homes", ".local/state/claude-sandbox/agent", ".agent-workspaces", ".local/share/claude-sandbox", "linked/inside"))
    (root / stack.TEMPLATE).write_text(f'{lines}      - {{type: bind, source: /run/claude-sandbox, target: /run/claude-sandbox, read_only: true, bind: {{create_host_path: false}}}}\n')
    home, elsewhere = tmp_path / "home", tmp_path / "elsewhere"
    home.mkdir()
    elsewhere.mkdir()
    (home / "linked").symlink_to(elsewhere)
    monkeypatch.setenv("HOME", str(home))
    old = os.umask(0o002)
    options(monkeypatch)
    try:
        stack.up(root)
    finally:
        os.umask(old)
    made = {str(p.relative_to(home)): p.stat().st_mode & 0o777 for p in home.rglob("*") if not p.is_symlink()}
    assert made == dict.fromkeys((".local", ".local/state", ".local/state/claude-sandbox", ".local/state/claude-sandbox/agent", ".local/state/claude-sandbox/agent/homes",
                                  ".agent-workspaces", ".local/share", ".local/share/claude-sandbox"), 0o700)
    assert not list(elsewhere.iterdir()) and broker.ops == ["up"]


def test_what_fails_is_said_as_install_shs(root, broker, capsys):
    broker.said = Failed("port 17813 of 127.0.0.1 is taken")
    assert stack.main(["check", str(root)]) == 1 and capsys.readouterr().err == "❌ install.sh: port 17813 of 127.0.0.1 is taken\n"
    assert stack.main(["x"]) == 2


def test_the_adapter_asks_the_broker_and_without_one_says_there_is_no_stack(monkeypatch):
    from orchestration.host import docker
    with pytest.raises(Refused, match="Docker broker"):
        docker.stack("up", env={"CLAUDE_SANDBOX_STACK": "", "PATH": ""})
    assert json.dumps(sorted(docker.api.OPS)).count('"stack.') == 3


# --- what the user's executor has mounted (USR-20), and whether all are ready (STK-06) ---------------------------------

def fitted(root, monkeypatch, capsys, *mounts):
    monkeypatch.setattr(stack.sys, "stdin", io.StringIO(json.dumps(list(mounts))))
    stack.fit(root)
    said = capsys.readouterr()
    return json.loads(said.out), said.err


def test_USR_20_what_cannot_be_mounted_is_left_out_with_a_warning_or_stops_it_where_mount_names_it(root, monkeypatch, capsys, tmp_path):
    home = tmp_path / "home"
    (home / "a").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    good = mount(home / "a", write=True)
    for bad, why in ((mount(home), "the home directory"), (mount(tmp_path), "above the home directory"), (mount("/etc"), "the sandbox's image has"), (mount("/opt/claude-sandbox/src"), "the sandbox's image has"),
                     (mount(home / "none"), "No such file"), (mount("/usr/share/doc", write=True), "read alone"), (mount(home / "b", why="it could not be made: x"), "it could not be made: x")):
        found, said = fitted(root, monkeypatch, capsys, good, bad)
        assert found == [good] and bad["path"] in said and why in said, said
        with pytest.raises(Die) as e:
            fitted(root, monkeypatch, capsys, good, {**bad, "named": True})
        assert f"--mount {bad['path']}: " in str(e.value) and why in str(e.value)


def test_SEC_122_what_only_root_can_tell_is_left_out_with_a_warning_or_stops_it(root, broker, port, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    broker.refuses = {"/b": "the host image has something of its own there"}
    options(monkeypatch, mount("/a"), mount("/b"))
    stack.up(root)
    assert broker.options[-1] == {"environment": "A=1\n", "mounts": [{"path": "/a", "source": "/a", "write": False}]} and broker.ops == ["up", "up"]
    assert "/b, which your settings name, is not mounted" in capsys.readouterr().err
    options(monkeypatch, mount("/b", named=True))
    with pytest.raises(Die, match="--mount /b: .*of its own"):
        stack.up(root)
    broker.said = Refused("refused: something else")
    options(monkeypatch, mount("/a"))
    with pytest.raises(Refused, match="something else"):
        stack.up(root)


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
