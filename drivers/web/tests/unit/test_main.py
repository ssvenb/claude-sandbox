"""drivers/web/main.py: the names the server answers to, the address runs are told, the server on its port."""
import os
import socket
from types import SimpleNamespace as NS

import front
import main
import pytest


def test_a_network_bind_admits_the_hosts_own_names_only(monkeypatch):
    """WEB-242: the host's name as the environment file has it, which this container's own is not."""
    monkeypatch.setenv("SANDBOX_HOST_NAME", "the-host")
    assert main.local_names("0.0.0.0") == {"127.0.0.1", "localhost", "[::1]", "the-host", "the-host.local", "0.0.0.0"}
    assert main.local_names("10.0.0.7") == {"127.0.0.1", "localhost", "[::1]", "the-host", "the-host.local", "10.0.0.7"} and "[fd00::1]" in main.local_names("fd00::1")
    monkeypatch.delenv("SANDBOX_HOST_NAME")
    assert socket.gethostname() in main.local_names("0.0.0.0")
    assert main.local_names("127.0.0.1") == main.local_names("::1") == main.local_names("localhost") == {"127.0.0.1", "localhost", "[::1]"}


def test_runs_learn_where_the_page_listens_as_an_address():
    assert main.web_bind("0.0.0.0") == "0.0.0.0"
    assert main.web_bind("") == "0.0.0.0"
    assert main.web_bind("192.168.1.5") == "192.168.1.5"
    assert main.web_bind("127.0.0.1") == "127.0.0.1"
    assert main.web_bind("localhost.") == "127.0.0.1"  # a name: its address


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
        assert (app.c.subdomains, app.c.projects_file) == (False, tmp_path / "projects")
        assert server.uvicorn.config.lifespan == "off" and server.server_address[1] > 0
        server.serve_forever()
        assert server.uvicorn.ran == [[server.sock]] and server.done.is_set()
        server.shutdown()
        assert server.uvicorn.should_exit
    finally:
        server.server_close()
    monkeypatch.setenv("SANDBOX_WEB_SUBDOMAINS", "1")  # as the stack starts it behind the sign-in: it takes that one's cookies out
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


def test_there_is_no_directory_of_projects_to_name(capsys):
    """USR-01: the server opens none; which one holds them is the settings directory's to say (SET-31)."""
    with pytest.raises(SystemExit) as refused:
        main.parse_args(["--projects", "/p"])
    assert refused.value.code == 2 and "--projects" in capsys.readouterr().err


def test_a_bind_off_loopback_is_refused_without_insecure_no_login(capsys):
    with pytest.raises(SystemExit) as refused:
        main.parse_args(["--bind", "0.0.0.0"])
    assert refused.value.code == 2 and "./install.sh --sign-in" in capsys.readouterr().err
    assert main.parse_args(["--bind", "0.0.0.0", "--insecure-no-login"]).bind == "0.0.0.0"
    assert main.parse_args([]).bind == "127.0.0.1" and main.parse_args(["--bind", "localhost"]).bind == "localhost"


def test_SEC_127_in_the_stack_it_listens_on_the_interface_it_shares_with_the_web_server_alone(uvicorn, tmp_path, monkeypatch):
    """Whatever --bind and --port say, which are the web server's; and it hands out no page (WEB-343). Here the loopback interface stands for that one."""
    monkeypatch.setattr(main, "PORT", 0)
    server = main.serve(80, tmp_path / "projects", "192.0.2.1", ["vpn.box"], "lo")
    try:
        assert server.sock.getsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, 16).rstrip(b"\0") == b"lo" and server.server_address[0] == "0.0.0.0"
        assert {"192.0.2.1", "vpn.box"} <= server.hosts and server.uvicorn.config.app.c.pages is False
    finally:
        server.server_close()
    server = main.serve(0, tmp_path / "projects")
    server.server_close()
    assert server.uvicorn.config.app.c.pages is True


ROUTES = """Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT
eth1\t00000000\t010112AC\t0003\t0\t0\t0\t00000000\t0\t0\t0
eth1\tE0FFD50A\t00000000\t0001\t0\t0\t0\tE0FFFFFF\t0\t0\t0
eth0\tE0FFD50A\t00000000\t0001\t0\t0\t0\tF0FFFFFF\t0\t0\t0
"""


def test_the_interface_is_found_by_the_networks_own_route(tmp_path, monkeypatch):
    """Not by its name, which goes by the order the networks come in; a wider block that begins at the same address is another network."""
    (tmp_path / "route").write_text(ROUTES)
    real = open
    monkeypatch.setattr(main, "open", lambda name: real(tmp_path / "route"), raising=False)
    monkeypatch.setattr(main.time, "sleep", lambda s: None)
    assert main.interface("10.213.255.224/28") == "eth0"
    with pytest.raises(OSError, match="not on the network 10.9.0.0/28"):
        main.interface("10.9.0.0/28")
