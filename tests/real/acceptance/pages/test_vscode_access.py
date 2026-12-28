"""Acceptance tests of REQUIREMENTS.md's Web UI › VS Code: a run's VS Code under /plugins/vs-code/, through the web UI server (its own tests: drivers/web's test_access.py, whose HOME and server
these have), a session that runs and a stand-in docker, whose VS Code container is a real one (vscode_run.py). Who gets past that container's port: test_vscode.py."""
import json
import os
import time
from pathlib import Path

import pytest
from support.harness import checkout, load

from acceptance import real_docker
from acceptance.delegation_service import DELEGATION
from acceptance.services import AGENT, CREDPROXY, DATA, STATE, Daemon, data_folder, manifest, needs_services, until

access = load("drivers/web/tests/acceptance/test_access.py")
vscode_run = load("drivers/web/tests/acceptance/vscode_run.py")
DOCKER, Running, listed = vscode_run.DOCKER, vscode_run.Running, vscode_run.listed
ask, polling_from, home, server = access.ask, access.polling_from, access.home, access.server  # the last two fixtures, by name

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")


@pytest.fixture
def ui(ui):  # noqa: F811  the shared one, with the other services beside it
    """The shared `ui` with the services a run is open on answering too, as their units have them: deleting a
    run's last session tells each that the run is gone (SVC-36), and one that does not answer is waited
    for 10 s (SVC-08). The sessions a test leaves are deleted while they still answer."""
    needs_services()
    env = {"PATH": f"{ui.tmp}/bin:{os.environ['PATH']}", "HOME": str(ui.tmp), "CLAUDE_SANDBOX_BROKER": ""}
    others = [("credentials", "credentials"), (data_folder(), DATA), AGENT, CREDPROXY, DELEGATION]
    started = [Daemon(ui.tmp, env, name=name, folder=folder).start(wait=False)
               for folder, name in others if manifest(folder) is not None]
    for d in started:
        assert until(d.answers, 20, 0.1), f"the {d.name} service did not answer:\n{d.said()}"
    yield ui
    for s in json.load(ui("/api/state"))["sessions"]:
        ui(f"/api/sessions/{s['id']}", method="DELETE").read()
    for d in started:
        d.stop()


def ui_env(ui, docker) -> dict:
    """The environment of a run on the machine `ui` runs on: its stand-in docker, never a host's broker."""
    return {"PATH": f"{ui.tmp}/bin:/usr/bin:/bin", "HOME": str(ui.tmp), "CLAUDE_SANDBOX_BROKER": "",
            "DOCKER_HOST": vscode_run.engine(docker)}


def a_run(ui, run_id="0a1b2c", project="proj", docker=None, plugins=()):
    """A session of run `run_id` of `project` that runs, its mirror there, its run open on the sandbox
    service (vscode_run.py's Running), listed by the server."""
    return Running(ui.tmp, ui_env(ui, docker or ui.tmp / "bin/docker"), project, run_id,
                   wait=lambda sid: listed(lambda path: json.load(ui(path)), sid), plugins=plugins)


def an_ended_run(ui, run_id="0a1b2c", project="proj", docker=None):
    """The same, its session ended since, and listed so."""
    run = a_run(ui, run_id, project, docker)
    run.stop()
    assert until(lambda: listed(lambda path: json.load(ui(path)), run.id, ended=True), 20), "never listed as ended"
    return run


def stand_in_docker(ui, script=DOCKER):
    docker = ui.tmp / "bin/docker"
    docker.parent.mkdir(exist_ok=True)
    docker.write_text(script)
    docker.chmod(0o755)
    return docker


def trust_locked(folder: Path) -> list[str]:
    """The files in `folder` that are VS Code's user settings with workspace trust on and no question asked (WEB-114); a folder
    in it is a place to mount something at."""
    found = []
    for file in folder.iterdir():
        if not file.is_file():
            continue
        try:
            said = json.loads(file.read_text())
        except ValueError:
            continue
        if isinstance(said, dict) and said.get("security.workspace.trust.enabled") is True and said.get("security.workspace.trust.startupPrompt") == "never":
            found.append(file.name)
    return found


def ways_to_replace(file: str, binds: list) -> list[str]:
    """How a process in a container with these `binds` ([source, target, mode?]) could put another file at `file`, one of a
    read-only mount (WEB-114): a mount over it, or, on the way to it, a directory that lies in a writable mount and is no
    mount point itself, so that it can be moved aside, the mounts in it with it, and made anew."""
    writable = {os.path.normpath(b[1]): b[2:] != ["ro"] for b in binds}

    def mount_of(path):
        return next((str(p) for p in (Path(path), *Path(path).parents) if str(p) in writable), None)
    found = [f"{file} is itself a mount"] if file in writable else []
    if writable.get(mount_of(file), True):
        found.append(f"{file} lies in no read-only mount")
    for way in map(str, Path(file).parents):
        if way != "/" and way not in writable and writable.get(mount_of(way)):
            found.append(f"{way} can be moved aside")
    return found


@pytest.mark.parametrize("binds, safe", [
    ([["v", "/data", "rw"], ["w", "/data/data", "rw"], ["s", "/data/data/User", "ro"], ["g", "/data/data/User/globalStorage", "rw"]], True),
    ([["v", "/data", "rw"], ["s", "/data/data/User", "ro"]], False),  # /data/data moved aside
    ([["v", "/data", "rw"], ["w", "/data/data", "rw"], ["s", "/data/data/User", "ro"], ["g", "/data/data/User/settings.json", "rw"]], False),
    ([["v", "/data", "rw"], ["w", "/data/data", "rw"], ["s", "/data/data/User", "rw"]], False),
    ([["v", "/data", "rw"], ["w", "/data/data", "rw"]], False),
])
def test_WEB_114_the_check_of_the_settings_place_tells_a_replaceable_one(binds, safe):
    """WEB-114: the check the test below makes of the container's mounts finds each way to put other settings in place."""
    assert (not ways_to_replace("/data/data/User/settings.json", binds)) == safe


def lines(file) -> list[str]:
    return Path(file).read_text().splitlines() if Path(file).exists() else []


CONTAINER = f"claude-sandbox-vscode-{os.getuid()}-0a1b2c"


@pytest.mark.parametrize("deleted_by", ["the web UI", "another driver"])
def test_WEB_110_WEB_111_WEB_142_WEB_112_a_runs_vs_code_container(ui, deleted_by):
    """WEB-110: the run's VS Code server, started on the first request for it while its session runs: its
    image claude-sandbox-vscode built, and the container started. WEB-142, SBX-42: the container sees only the
    run's mirror, its volumes of its own, its settings and, read-only, its own program at /opt/vscode, a secret too: no directory of the checkout's or of the
    run's on the host. WEB-111: it runs as the user without capabilities, on a network of its own alone, that leads nowhere outside and that no process of the host reaches (test_tied_containers.py, test_run_networks.py), with no port published; WEB-142, SEC-114: its server's
    secret, by which the driver reaches it, is in its environment and on no command line, and nothing of the services' is there. WEB-114, PLG-70: the
    settings, which keep workspace trust locked, are a secret its hook handed over, mounted read-only, that nothing mounted writable
    reaches (where in the container VS Code reads them from is not said here). WEB-112: the container is tied to the run's
    session (SBX-13): the session ended (stopped, not deleted), it is gone (SBX-14), its data directory
    kept for a resumed run; the run's last session deleted, by the web UI or by another driver (which removes
    the session and has the driver interface delete the run, SVC-53, as an orchestrator's delete_session does), the
    data directory goes too (SBX-37), and no server is left."""
    real_docker.needed()
    ui.viewed()
    docker = stand_in_docker(ui)
    run = a_run(ui)
    mirror = run.mirror
    (ui.tmp / ".agent-workspaces/proj-20261112-ffffff").mkdir()  # another run's
    got = ui("/plugins/vs-code/0a1b2c/")
    said = got.read()
    assert got.status == 200 and said.startswith(b"GET /plugins/vs-code/0a1b2c/ "), (got.status, said)
    calls = [json.loads(line) for line in lines(f"{docker}.log")]
    assert any(c[0] == "build" or "build" in c[:3] for c in calls) and any("claude-sandbox-vscode" in " ".join(c) for c in calls), calls
    created = json.loads(Path(f"{docker}.create").read_text())
    assert created["name"] == CONTAINER
    assert created["Image"] == "claude-sandbox-vscode"
    store = ui.tmp / ".local/share/claude-sandbox/plugins/vs-code/0a1b2c"  # the plugin's volumes for the run (SBX-37, RTM-13)
    opt = run.root / "plugins/vs-code/host"
    binds = [b.split(":") for b in created["HostConfig"]["Binds"]]  # source, target, mode
    sources = {b[0]: ":".join(b) for b in binds}
    assert len({b[1] for b in binds}) == len(binds), f"two mounts at one place: {binds}"
    ours = {b[0] for b in binds if store in Path(b[0]).parents}
    assert [b for b in binds if b[1] == "/data" and b[0] in ours and b[2:] != ["ro"]], f"SBX-37: /data is no volume of the plugin's: {binds}"
    # What the hook handed over with pass_files: a secret of the sandbox service's (PLG-70, RTM-13).
    secrets = {b[0]: b[2:] for b in binds if ui.tmp / STATE / "sessions/secrets" in Path(b[0]).parents}
    assert not [b for b in binds if Path(b[0]).is_relative_to(run.root)], f"RTM-19: a directory of the checkout's is mounted: {binds}"
    assert list(secrets.values()) == [["ro"]] * 2, f"WEB-114, PLG-70: its settings and its program are no secrets mounted once each, read-only: {binds}"
    [program] = [b[0] for b in binds if b[1] == "/opt/vscode"]
    own = {f.name: f.read_bytes() for f in Path(program).iterdir() if f.is_file()}
    assert own and all((opt / name).read_bytes() == text for name, text in own.items()), f"WEB-110: what is at /opt/vscode is not the plugin's program: {sorted(own)}"
    [settings] = set(secrets) - {program}
    locked = trust_locked(Path(settings))
    assert locked, f"WEB-114: no settings that lock workspace trust in {[p.name for p in Path(settings).iterdir()]}"
    reached = [b for b in binds if b[2:] != ["ro"] and (Path(b[0]) == Path(settings) or Path(b[0]) in Path(settings).parents or Path(settings) in Path(b[0]).parents)]
    assert not reached, f"WEB-114, WEB-142: the settings are writable from inside: {reached}"
    [at] = [b[1] for b in binds if b[0] == settings]
    replaced = {name: ways for name in locked if (ways := ways_to_replace(os.path.normpath(f"{at}/{name}"), binds))}
    assert not replaced, f"WEB-114: the settings can be replaced from inside: {replaced}: {binds}"
    assert set(sources) - ours - set(secrets) == {str(mirror)} and len([b for b in binds if b[0] not in ours]) == 3, f"WEB-142: {binds}"
    host, net = created["HostConfig"], created["HostConfig"]["NetworkMode"]
    assert created["User"] == f"{os.getuid()}:{os.getgid()}" and host["CapDrop"] == ["ALL"] and not host.get("CapAdd") and not host.get("Privileged"), f"WEB-111: {created}"
    kept = next(p.parent for p in (Path(f"{docker}.own/networks.json"), Path(f"{docker}.others/networks.json")) if p.exists())  # the stand-in Docker's that the service goes by
    made = {n["Name"]: n for n in json.loads((kept / "networks.json").read_text()).values()}
    assert net in made and list(created["NetworkingConfig"]["EndpointsConfig"]) == [net] and not made[net]["Containers"], f"WEB-111: on {net}, of {sorted(made)}"
    assert made[net]["Internal"] is True and "isolated" in (made[net].get("Options") or {}).values(), f"WEB-111, RTM-08: the host reaches it: {made[net]}"
    others = json.loads((kept / "containers.json").read_text())
    assert not [c["Name"] for c in others if net in json.dumps(c)], f"WEB-111: another container is on {net}"
    assert not host.get("PortBindings") and not host.get("PublishAllPorts"), f"WEB-111: a port is published: {host}"
    where, real = vscode_run.reached_at(run, "vs-code"), Path(f"{docker}.real").read_text()
    given = dict(e.split("=", 1) for e in created["Env"])
    assert where["secret"] in given.values(), f"SEC-114: its server's secret is not in its environment: {sorted(given)}"
    assert where["secret"] not in json.dumps([created["Cmd"], created.get("Entrypoint"), created["Labels"]]), "SEC-114: the secret is on the command line"
    assert "CLAUDE_SANDBOX_SERVICES" not in given and "SANDBOX_SERVICE_TOKEN" not in given, f"WEB-142: it was handed what is a service's: {sorted(given)}"
    assert sources[str(mirror)].endswith(":rw")
    # WEB-142, SBX-09: the project has no data-mounts, so no project data directory at /project-data.
    assert not [b for b in sources.values() if b.split(":")[1:2] == ["/project-data"]], sources

    before = lines(f"{docker}.rm")  # one of that name from before, removed as it started
    run.stop()
    assert until(lambda: CONTAINER in lines(f"{docker}.rm")[len(before):], 14), \
        "WEB-112, SBX-14: the session ended, and the run's VS Code container is still there"
    assert store.exists(), "WEB-112: the data directory went with the session, though the run may be resumed"
    if deleted_by == "the web UI":
        assert json.load(ui(f"/api/sessions/{run.id}", method="DELETE")) == {"failed": []}
    else:
        run.remove()
    assert until(lambda: not store.exists(), 30), "WEB-112: its data directory is left"
    assert real_docker.container(real) is None, "its server is left"
    assert ui("/plugins/vs-code/0a1b2c/").status == 502  # not started again for a run that is gone


def test_WEB_110_PLG_32_a_runs_vs_code_outlives_a_restart_of_the_web_ui_server(own_services, home, server):
    """WEB-110, PLG-32, SBX-23: VS Code open for a run; the web UI server stopped (an update): the run's VS Code server and its
    container run on, for they are the sandbox service's; the server started again reaches the same one on the first
    request for it: no image built and no container started a second time."""
    real_docker.needed()
    docker = home / "bin/docker"
    docker.parent.mkdir()
    docker.write_text(DOCKER)
    docker.chmod(0o755)
    (home / ".config/claude-sandbox/projects/proj.json").write_text(
        json.dumps({"group": "work", "repo": "https://github.com/o/proj.git", "plugins": {"vs-code": {"enabled": True}}}))
    env = {"PATH": f"{home}/bin:{os.environ['PATH']}", "HOME": str(home), "CLAUDE_SANDBOX_BROKER": "", "DOCKER_HOST": vscode_run.engine(docker)}
    (home / "engine.sock").symlink_to(env["DOCKER_HOST"].removeprefix("unix://"))

    def state(started):
        return lambda path: json.loads(ask(started.port, path)[1])
    first = server("--port", 0, env=env)
    assert first.port, first.said
    run = Running(home, env, wait=lambda sid: listed(state(first), sid))
    try:
        assert until(lambda: ask(first.port, "/plugins/vs-code/0a1b2c/")[0] == 200, 60, 1), ask(first.port, "/plugins/vs-code/0a1b2c/")
        serving = Path(f"{docker}.real").read_text()
        first.proc.terminate()
        first.proc.wait(20)
        again = server("--port", 0, env=env)
        assert again.port, again.said
        assert until(lambda: listed(state(again), run.id), 20), "the server started again does not list the session"
        status, said, _ = ask(again.port, "/plugins/vs-code/0a1b2c/")
        assert status == 200, f"WEB-110: {status} {said}"
        assert Path(f"{docker}.real").read_text() == serving, "WEB-110: the run's VS Code container is another one"
        asked = [call[0] for call in map(json.loads, lines(f"{docker}.log")) if call[0] == "build" or call[-1] in (CONTAINER, "c" * 64)]  # of VS Code's container: the stand-in's one
        assert asked.count("start") == 1, f"WEB-110: started again: {asked}"
    finally:
        run.stop()


def test_WEB_110_WEB_252_WEB_112_a_run_whose_session_has_ended_gets_no_vs_code(ui):
    """WEB-252, WEB-110: a request for the VS Code of a run whose sessions have all ended, its mirror still
    there and the plugin enabled, is answered 502 with the reason; no image is built and no container
    made for it (SBX-16); a WebSocket is not opened."""
    from websockets.exceptions import InvalidStatus
    from websockets.sync.client import connect as ws
    ui.viewed()
    docker = stand_in_docker(ui)
    an_ended_run(ui)
    got = ui("/plugins/vs-code/0a1b2c/")
    said = got.read()
    assert got.status == 502, f"WEB-252: {got.status} {said}"
    assert json.loads(said).get("error"), f"WEB-252: no reason given: {said}"
    base = ui("/api/state").geturl().rsplit("/api/", 1)[0]
    port = base.rsplit(":", 1)[1]
    with pytest.raises(InvalidStatus):
        ws(f"ws://127.0.0.1:{port}/plugins/vs-code/0a1b2c/", origin=f"http://127.0.0.1:{port}", open_timeout=20).close()
    asked = [call[0] for call in map(json.loads, lines(f"{docker}.log")) if call[0] == "build" or call[-1] in (CONTAINER, "c" * 64)]
    made = json.loads(Path(f"{docker}.create").read_text())["name"] if Path(f"{docker}.create").exists() else None
    assert "build" not in asked and "start" not in asked and made != CONTAINER, \
        f"WEB-110: a VS Code server was started for an ended session: {asked}"


def test_WEB_142_SBX_09_SEC_18_the_vs_code_container_gets_no_project_data_directory(ui):
    """WEB-142, SBX-09, SEC-18: even for a run with data-mounts, whose hook had the project's data mounted (it is then in what
    `plugin_spec` answers for every container beside the sandbox), and a project data directory (~/.local/share/claude-sandbox/data/<project>, there from an earlier run, another
    project's beside it), the run's VS Code container gets no bind at /project-data and no bind of
    anything under data/ (its /data stays its own data directory)."""
    real_docker.needed()
    listing = ui.tmp / ".config/claude-sandbox/projects/proj.json"
    config = json.loads(listing.read_text())
    config.setdefault("plugins", {})["data-mounts"] = {"enabled": True}
    listing.write_text(json.dumps(config))
    data = ui.tmp / ".local/share/claude-sandbox/data"
    for name in ("proj", "other"):
        (data / name).mkdir(parents=True)
        (data / name / "kept").write_text(name)
    data.chmod(0o700)
    ui.viewed()
    docker = stand_in_docker(ui)
    a_run(ui, plugins=["data-mounts"])
    got = ui("/plugins/vs-code/0a1b2c/")
    assert got.status == 200, got.read()
    created = json.loads(Path(f"{docker}.create").read_text())
    binds = created["HostConfig"]["Binds"]
    at_project_data = [b for b in binds if b.split(":")[1:2] == ["/project-data"]]
    assert not at_project_data, f"WEB-142, SBX-09: the VS Code container has a /project-data bind: {binds}"
    under = [b for b in binds if os.path.realpath(b.split(":")[0]).startswith(os.path.realpath(data))]
    assert not under, f"WEB-142, SBX-09, SEC-18: the VS Code container gets a bind of the project data directory: {binds}"
    store = ui.tmp / ".local/share/claude-sandbox/plugins/vs-code/0a1b2c"
    at_data = [b for b in binds if b.split(":")[1:2] == ["/data"]]
    assert len(at_data) == 1 and store in Path(at_data[0].split(":")[0]).parents, f"WEB-142: /data is not the container's own data directory: {binds}"


def test_WEB_252_vs_code_for_no_run_or_a_run_of_no_session_is_answered_502_with_the_reason(ui):
    """WEB-252: /plugins/vs-code/ naming no run, or a run no session of the server has, is answered
    502 with the reason; a WebSocket is not opened."""
    from websockets.exceptions import InvalidStatus
    from websockets.sync.client import connect as ws
    ui.viewed()
    stand_in_docker(ui)
    for path in ("/plugins/vs-code/", "/plugins/vs-code", "/plugins/vs-code/ffffff/"):
        got = ui(path)
        assert got.status == 502, path
        assert json.load(got)["error"], path
    base = ui("/api/state").geturl().rsplit("/api/", 1)[0]
    port = base.rsplit(":", 1)[1]
    with pytest.raises(InvalidStatus):
        ws(f"ws://127.0.0.1:{port}/plugins/vs-code/ffffff/", origin=f"http://127.0.0.1:{port}", open_timeout=20).close()


def test_WEB_252_vs_code_for_a_project_without_the_plugin_is_answered_502_naming_it(ui):
    """WEB-252: a run (its session running) of a project the vs-code plugin is not enabled for: 502, the
    reason naming it."""
    (ui.tmp / ".config/claude-sandbox/projects/plain.json").write_text(
        json.dumps({"group": "work", "repo": "https://github.com/o/plain.git"}))
    stand_in_docker(ui)
    a_run(ui, "0b0b0b", "plain")
    got = ui("/plugins/vs-code/0b0b0b/")
    assert got.status == 502
    said = json.load(got)["error"]
    assert "vs-code" in said and "not enabled" in said and "plain" in said, said


def test_WEB_252_a_vs_code_server_that_exits_before_it_listens_is_answered_502_with_why(ui):
    """WEB-252: the run's VS Code server exits before it listens (its image does not build): 502,
    with what it said."""
    ui.viewed()
    stand_in_docker(ui, DOCKER.replace('if args[0] == "ps":', 'if args[0] == "build":\n    sys.exit("cannot build")\nif args[0] == "ps":', 1))
    a_run(ui)
    got = ui("/plugins/vs-code/0a1b2c/")
    assert got.status == 502
    said = json.load(got)["error"]
    assert "exited" in said and "build" in said, said


SLOW = """import time
time.sleep(90)  # its part of the view: long in coming


def register(api):
    pass
"""


def test_WEB_253_vs_code_while_its_part_of_the_view_has_not_come_is_held_then_503(server, home, tmp_path):
    """WEB-253: while the vs-code plugin's part of the run's project's view has not come (the
    project's view still being made: another plugin of it slow to load), a request for the run's VS
    Code is held up to 20 s, then answered 503 with Retry-After: 5, while a session of the run runs; one
    for a run whose session has ended is answered 502 at once (WEB-252)."""
    made = checkout(tmp_path / "checkout").with_the_pages_driver()
    made.plugin("slow-view", {"description": "slow", "scope": "project", "priority": 50, "requiredEnv": []}, SLOW)
    (home / ".config/claude-sandbox/projects/proj.json").write_text(json.dumps(
        {"group": "work", "plugins": {"vs-code": {"enabled": True}, "slow-view": {"enabled": True}}}))
    polling_from(home, made.root)  # the view's plugins, slow-view among them, the test's checkout's
    started = server("--port", 0, main=made.root / "drivers/web/main.py")
    assert started.port, started.said

    def state(path):
        return json.loads(ask(started.port, path)[1])
    docker = home / "bin/docker"  # a stand-in: a run open on this machine's own would leave its network there (NET-04)
    docker.parent.mkdir()
    docker.write_text(DOCKER)
    docker.chmod(0o755)
    env = {"PATH": f"{home}/bin:{os.environ['PATH']}", "HOME": str(home), "CLAUDE_SANDBOX_BROKER": "", "DOCKER_HOST": vscode_run.engine(docker)}
    (home / "engine.sock").symlink_to(env["DOCKER_HOST"].removeprefix("unix://"))
    over = Running(home, env, run_id="0e0e0e", wait=lambda sid: listed(state, sid))
    over.stop()
    assert until(lambda: listed(state, over.id, ended=True), 20)
    began = time.monotonic()
    status, said, _ = ask(started.port, "/plugins/vs-code/0e0e0e/")
    assert status == 502, f"WEB-252: an ended session's: {status} {said}"
    assert time.monotonic() - began < 8, "WEB-253: a request for a run whose session has ended was held"
    Running(home, env, wait=lambda sid: listed(state, sid))
    began = time.monotonic()
    status, said, headers = ask(started.port, "/plugins/vs-code/0a1b2c/")
    took = time.monotonic() - began
    assert status == 503, (status, said)
    assert headers["Retry-After"] == "5"
    assert 18 <= took <= 35, took
