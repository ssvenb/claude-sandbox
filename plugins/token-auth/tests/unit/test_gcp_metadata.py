"""plugins/token-auth/gcp-service-account/bin/metadata.py: the stand-in GCE metadata server."""
import http.client
import json
import os
import socket
import sys
import threading
import time
import types
from http.server import HTTPServer

import pytest
from support.harness import load

metadata = load("plugins/token-auth/gcp-service-account/bin/metadata.py")
SA = "sandbox@proj.iam.gserviceaccount.com"
V1 = "/computeMetadata/v1/"


@pytest.fixture
def token_file(tmp_path):
    path = tmp_path / "gcp-token"
    path.write_text("ya29.token\n")
    return path


def serve(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def server(token_file):
    s = serve(HTTPServer(("127.0.0.1", 0), metadata.handler_for(str(token_file), SA, "proj")))
    yield s
    s.shutdown()


def get(server, path, method="GET", flavor=True):
    conn = http.client.HTTPConnection(*server.server_address, timeout=5)
    conn.request(method, path, headers={"Metadata-Flavor": "Google"} if flavor else {})
    resp = conn.getresponse()
    body = resp.read().decode()
    conn.close()
    return resp, body


def test_requests_without_the_flavor_header_are_refused(server):
    resp, _ = get(server, V1 + "project/project-id", flavor=False)
    assert resp.status == 403


def test_gce_detection_ping(server):
    resp, body = get(server, "/")
    assert (resp.status, body, resp.getheader("Metadata-Flavor")) == (200, "computeMetadata/\n", "Google")


@pytest.mark.parametrize("path, expected", [
    ("project/project-id", "proj"),
    ("universe/universe-domain", "googleapis.com"),
    ("instance/service-accounts/default/email", SA),
    (f"instance/service-accounts/{SA}/email", SA),
    ("instance/service-accounts/default/aliases", "default"),
    ("instance/service-accounts/default/scopes", "https://www.googleapis.com/auth/cloud-platform\n"),
    ("instance/service-accounts/", f"default/\n{SA}/\n"),
    ("", "instance/\nproject/\n"),
    (f"instance/service-accounts/{SA}/", "aliases\nemail\nscopes\ntoken\n"),
])
def test_identity_endpoints(server, path, expected):
    resp, body = get(server, V1 + path)
    assert (resp.status, body) == (200, expected)


def test_token_expiry_counts_from_when_the_host_wrote_the_file(server, token_file):
    written = time.time() - 600
    os.utime(token_file, (written, written))
    resp, body = get(server, V1 + "instance/service-accounts/default/token")
    token = json.loads(body)
    assert resp.getheader("Content-Type") == "application/json"
    assert token["access_token"] == "ya29.token" and token["token_type"] == "Bearer"
    assert 2990 <= token["expires_in"] <= 3000


def test_a_stale_token_reports_no_time_left(server, token_file):
    os.utime(token_file, (time.time() - 7200,) * 2)
    _, body = get(server, V1 + f"instance/service-accounts/{SA}/token")
    assert json.loads(body)["expires_in"] == 0


def test_recursive_listing(server):
    _, body = get(server, V1 + "instance/service-accounts/?recursive=true")
    accounts = json.loads(body)
    assert set(accounts) == {"default", SA}
    assert accounts["default"]["email"] == SA
    assert json.loads(get(server, V1 + "?recursive=true")[1]) == {"instance/": None, "project/": None}
    assert json.loads(get(server, V1 + "instance/service-accounts/default/?recursive=true")[1]) == {
        "aliases": ["default"], "email": SA, "scopes": ["https://www.googleapis.com/auth/cloud-platform"]}


@pytest.mark.parametrize("path", [V1 + "instance/hostname", "/other", V1 + "instance/service-accounts/x/email"])
def test_unknown_paths_are_404(server, path):
    assert get(server, path)[0].status == 404


def test_missing_token_file_is_503(server, token_file):
    token_file.unlink()
    assert get(server, V1 + "instance/service-accounts/default/token")[0].status == 503


def test_head_has_no_body(server):
    resp, body = get(server, V1 + "project/project-id", method="HEAD")
    assert (resp.status, body, resp.getheader("Content-Length")) == (200, "", "4")


def test_a_client_that_stalls_is_given_up_on(token_file):
    """One request at a time: a connection that sends nothing must not hold up the token requests."""
    s = metadata.Server(("127.0.0.1", 0), metadata.handler_for(str(token_file), SA, "proj"))
    with s, socket.create_connection(s.server_address):
        request, _ = s.get_request()
        assert request.gettimeout() == 5
        request.close()


@pytest.fixture
def forked(monkeypatch, tmp_path, token_file):
    """metadata.py's main() with its fork faked: .child says which side it plays; whether it served,
    and onto which of its stdio it put which file, are recorded."""
    did = types.SimpleNamespace(child=False, served=False, dups={}, log=tmp_path / "metadata.log")
    monkeypatch.setattr(metadata.os, "fork", lambda: 0 if did.child else 4242)
    monkeypatch.setattr(metadata.os, "setsid", lambda: None)
    monkeypatch.setattr(metadata.os, "dup2", lambda fd, to: did.dups.__setitem__(to, os.readlink(f"/proc/self/fd/{fd}")))
    monkeypatch.setattr(metadata.Server, "serve_forever", lambda self: setattr(did, "served", self.server_address))
    monkeypatch.setattr(sys, "argv", ["metadata.py", "--token-file", str(token_file), "--account", SA,
                                      "--project", "proj", "--log", str(did.log)])
    return did


def test_its_port_is_printed_before_it_detaches(forked, capsys):
    assert metadata.main() == 0
    port = int(capsys.readouterr().out)
    assert port > 0 and not forked.served and not forked.log.exists()


def test_the_detached_child_serves_on_loopback_with_its_output_in_the_log(forked, capsys):
    forked.child = True
    assert metadata.main() == 0
    assert forked.served == ("127.0.0.1", int(capsys.readouterr().out))
    assert forked.dups == {0: os.devnull, 1: str(forked.log), 2: str(forked.log)}
    assert forked.log.stat().st_mode & 0o777 == 0o600


def test_its_log_lines_are_the_diagnostics_format_with_debug_only_where_asked(monkeypatch, capsys):
    """LOG-14 (LOG-10, LOG-11, LOG-12): `TIMESTAMP LEVEL token-auth: …`, each line of a message so;
    debug only with CLAUDE_SANDBOX_LOG=debug (read as it starts)."""
    import re
    monkeypatch.setattr(metadata, "DEBUG", False)
    metadata.log("debug", "GET /x 200")
    metadata.log("warning", "one\ntwo")
    monkeypatch.setattr(metadata, "DEBUG", True)
    metadata.log("debug", "GET /y 200")
    out = capsys.readouterr().out.splitlines()
    stamp = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d"
    assert [re.sub(stamp, "T", line) for line in out] == [
        "T WARNING token-auth: metadata server: one", "T WARNING token-auth: metadata server: two",
        "T DEBUG token-auth: metadata server: GET /y 200"], out
