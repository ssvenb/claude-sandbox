"""src/server/main.py: the names the server answers to and the address runs are told."""
import socket

import front  # noqa: E402
import main  # noqa: E402


def test_a_network_bind_admits_this_machines_own_names_only():
    names = main.local_names("0.0.0.0")
    assert {"127.0.0.1", "localhost", socket.gethostname()} <= names
    assert "evil.example" not in names
    assert main.local_names("127.0.0.1") == {"127.0.0.1", "localhost"}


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


def test_an_allowed_dot_domain_takes_any_name_under_it():
    # A demo of this server, reached as <RUN_ID>-<port>.box.example.com through another's relay.
    assert front.allowed({".box.example.com"}, "0a1b2c-8790.box.example.com")
    assert not front.allowed({".box.example.com"}, "box.example.com.evil") and not front.allowed({".box.example.com"}, "xbox.example.com")
    assert front.allowed({"box.example.com"}, "0a1b2c-8790.box.example.com")  # a demo of it, behind its relay
    assert not front.allowed({"box.example.com"}, "x.box.example.com") and not front.allowed({"box.example.com"}, "0a1b2c-8790.evil.example")
