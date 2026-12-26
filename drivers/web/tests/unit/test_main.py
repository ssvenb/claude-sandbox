"""drivers/web/main.py: the names the server answers to, the address runs are told, the server on its port."""
import os
import socket
import subprocess
from types import SimpleNamespace as NS

import front
import main
import pytest


def test_a_network_bind_admits_this_machines_own_names_only():
    names = main.local_names("0.0.0.0")
    assert {"127.0.0.1", "localhost", socket.gethostname()} <= names
    assert "evil.example" not in names
    assert main.local_names("127.0.0.1") == main.local_names("::1") == main.local_names("localhost") == {"127.0.0.1", "localhost", "[::1]"}  # WEB-242


def test_runs_learn_where_the_page_listens_as_an_address():
    assert main.web_bind("0.0.0.0") == "0.0.0.0"
    assert main.web_bind("") == "0.0.0.0"
    assert main.web_bind("192.168.1.5") == "192.168.1.5"
    assert main.web_bind("127.0.0.1") == "127.0.0.1"
    assert main.web_bind("localhost.") == "127.0.0.1"  # a name: its address


def test_allow_host_adds_a_name_to_the_allowlist(tmp_path):
    server = main.serve(0, tmp_path / "projects", allow_hosts=["box.vpn.example"])
    try:
        assert {"box.vpn.example", "127.0.0.1"} <= server.hosts
        assert "evil.example" not in server.hosts
    finally:
        server.server_close()


def test_a_bind_to_every_interface_admits_their_addresses_ipv4_only(monkeypatch):
    monkeypatch.setattr(main.subprocess, "run", lambda *_, **__: subprocess.CompletedProcess([], 0, "192.168.1.5 100.64.0.2 fd00::1\n"))
    assert {"192.168.1.5", "100.64.0.2", f"{socket.gethostname()}.local"} <= main.local_names("") and "fd00::1" not in main.local_names("")

    def none(*_, **__):
        raise OSError("no hostname")
    monkeypatch.setattr(main.subprocess, "run", none)
    assert main.local_names("0.0.0.0") == {"127.0.0.1", "localhost", "[::1]", socket.gethostname(), f"{socket.gethostname()}.local"}
    assert "10.0.0.7" in main.local_names("10.0.0.7")  # one address: that one


def test_a_bind_to_a_name_is_told_as_its_address(monkeypatch):
    monkeypatch.setattr(main.socket, "gethostbyname", lambda name: {"box.vpn.example": "100.64.0.2"}[name])
    assert main.web_bind("box.vpn.example") == "100.64.0.2"
    assert main.web_bind("fd00::1") == "fd00::1"  # an IPv6 address, as it is


@pytest.fixture
def uvicorn(monkeypatch):
    """uvicorn stood in for: the app it was given, and how it was run."""
    class Server:
        def __init__(self, config):
            self.config, self.should_exit, self.ran = config, False, []

        def run(self, sockets):
            self.ran.append(sockets)
    monkeypatch.setattr(main, "uvicorn", NS(Server=Server, Config=lambda app, **kw: NS(app=app, **kw)))


def test_the_server_serves_the_api_behind_front_on_its_socket(uvicorn, tmp_path, monkeypatch):
    for name in ("SANDBOX_WEB_SUBDOMAINS", "SANDBOX_DEMO_NAME"):
        monkeypatch.delenv(name, raising=False)
    server = main.serve(0, tmp_path / "projects", "127.0.0.1", ["box.vpn.example"])
    try:
        assert "SANDBOX_PROJECTS_DIR" not in os.environ  # every run.sh it starts finds them in SANDBOX_SETTINGS_DIR (SET-31)
        app = server.uvicorn.config.app
        assert isinstance(app, front.Front) and app.app is main.app and app.c.hosts == server.hosts == {"127.0.0.1", "localhost", "[::1]", "box.vpn.example"}
        assert (app.c.subdomains, app.c.projects_file, app.c.bind) == (False, tmp_path / "projects", "127.0.0.1")
        assert server.uvicorn.config.lifespan == "off" and server.server_address[1] > 0
        server.serve_forever()
        assert server.uvicorn.ran == [[server.sock]] and server.done.is_set()
        server.shutdown()
        assert server.uvicorn.should_exit
    finally:
        server.server_close()
    monkeypatch.setenv("SANDBOX_WEB_SUBDOMAINS", "1")  # as serve-oauth.py starts it: it relays demos
    server = main.serve(0, tmp_path / "projects")
    server.server_close()
    assert server.uvicorn.config.app.c.subdomains is True


def test_a_server_that_is_a_runs_demo_itself_answers_to_its_own_names_too(uvicorn, tmp_path, monkeypatch):
    """WEB-25: for each name of WEB-242 and WEB-05, none for one under a .domain (WEB-122)."""
    monkeypatch.setenv("SANDBOX_DEMO_NAME", "0a1b2c-5173")
    server = main.serve(0, tmp_path / "projects", "127.0.0.1", ["a.test", ".example.com"])
    server.server_close()
    names = {"127.0.0.1", "localhost", "[::1]", "a.test"}
    assert server.uvicorn.config.app.c.hosts == names | {".example.com"} | {f"0a1b2c-5173.{n}" for n in names}


def test_the_server_listens_on_ipv6_loopback(uvicorn, tmp_path):
    """WEB-242: --bind ::1 is an IPv6 socket on ::1."""
    try:
        socket.create_server(("::1", 0), family=socket.AF_INET6).close()
    except OSError:
        pytest.skip("this machine has no IPv6 loopback")
    server = main.serve(0, tmp_path / "projects", "::1")
    try:
        assert server.sock.family == socket.AF_INET6 and server.server_address[0] == "::1"
        assert server.hosts == {"127.0.0.1", "localhost", "[::1]"}
    finally:
        server.server_close()


def test_only_loopback_counts_as_loopback(monkeypatch):
    monkeypatch.setattr(main.socket, "gethostbyname", lambda name: {"box.vpn.example": "100.64.0.2", "localhost": "127.0.0.1", "localhost.": "127.0.0.1"}[name])
    assert all(main.loopback(b) for b in ("127.0.0.1", "127.0.1.1", "localhost", "localhost.", "::1"))
    assert not any(main.loopback(b) for b in ("0.0.0.0", "", "192.168.1.5", "box.vpn.example", "fd00::1"))

    def unknown(name):
        raise socket.gaierror("no such name")
    monkeypatch.setattr(main.socket, "gethostbyname", unknown)
    assert not main.loopback("nowhere.example")


def test_projects_the_polling_service_does_not_serve_are_refused(tmp_path, monkeypatch, capsys):
    """WEB-04, WEB-235: --projects is the environment file's projects directory (here as loaded:
    projects/ of SANDBOX_SETTINGS_DIR), by any path; another one is refused, naming both.
    SANDBOX_PROJECTS_DIR is not honoured (SET-31)."""
    (tmp_path / "projects").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "projects")
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path))
    monkeypatch.setenv("SANDBOX_PROJECTS_DIR", str(tmp_path / "mine"))
    assert main.parse_args([]).projects == tmp_path / "projects"
    assert main.parse_args(["--projects", str(tmp_path / "link")]).projects == tmp_path / "link"
    with pytest.raises(SystemExit) as refused:
        main.parse_args(["--projects", str(tmp_path / "mine")])
    said = capsys.readouterr().err
    assert refused.value.code == 2 and f"--projects {tmp_path / 'mine'} is not the projects directory" in said
    assert str(tmp_path / "projects") in said and "WEB-235" in said and "SANDBOX_SETTINGS_DIR" in said


def test_a_bind_off_loopback_is_refused_without_insecure_no_login(capsys):
    with pytest.raises(SystemExit) as refused:
        main.parse_args(["--bind", "0.0.0.0"])
    assert refused.value.code == 2 and "serve-oauth.py" in capsys.readouterr().err
    assert main.parse_args(["--bind", "0.0.0.0", "--insecure-no-login"]).bind == "0.0.0.0"
    assert main.parse_args([]).bind == "127.0.0.1" and main.parse_args(["--bind", "localhost"]).bind == "localhost"
