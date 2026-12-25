"""upstream-proxy: the request's body the host proxy relays, or refuses as cut short or framed wrong,
and the host's own HTTP(S) proxy it relays through (REQUIREMENTS.md › Plugins › upstream-proxy:
UPX-39, UPX-40, UPX-41). Through the socket the sandbox is handed and the hosts the proxy then
reaches (conftest.py's stand-in network)."""
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from acceptance.services import reachable

OCTETS = {"Content-Type": "application/octet-stream"}


def body_of(size: int) -> bytes:
    """`size` bytes, every byte value in turn: nothing in it a rewrite (UPX-38) would touch."""
    return bytes(i % 251 for i in range(size))


# --- the whole body (UPX-39) --------------------------------------------------------------------

@pytest.mark.parametrize("size", [1, 70_000, 3 * 1024 * 1024 + 7])
@pytest.mark.parametrize("chunked", [False, True], ids=["content-length", "chunked"])
def test_upx_39_the_whole_body_is_relayed_however_it_is_framed(proxy_sb, upx, net, size, chunked):
    """UPX-39: a relayed request's body reaches the upstream whole, byte for byte, whether the client
    framed it by Content-Length or sent it chunked."""
    body = body_of(size)
    _, [answer] = upx.serve(proxy_sb, upx.route(),
                            asks=[{"method": "POST", "target": "/v1/upload", "body": body, "chunked": chunked,
                                   "headers": OCTETS}])
    assert answer.status == 200, answer.body[:300]
    [seen] = net.to("upstream.test")
    assert len(seen.body) == size and seen.body == body, f"{len(seen.body)} of {size} bytes reached the upstream"


def test_upx_39_a_chunked_body_of_many_chunks_with_extensions_and_trailers_is_relayed_whole(proxy_sb, upx, net):
    """UPX-39: chunks of differing sizes, a chunk extension and a trailer: the upstream gets the
    chunks' data, joined, whole."""
    pieces = [b"a" * 1, b"bb" * 500, b"c" * 4096, b"d" * 3]
    raw = b"".join(b"%x;ext=1\r\n%s\r\n" % (len(p), p) for p in pieces) + b"0\r\nX-Trailer: t\r\n\r\n"
    got = {}

    def during(stage):
        got["answer"] = send_raw(upx.mounted(stage) / "api.sock",
                                 b"POST /v1/x HTTP/1.1\r\nHost: 127.0.0.1:18080\r\nContent-Type: application/octet-stream\r\n"
                                 b"Transfer-Encoding: chunked\r\n\r\n" + raw)
    upx.serve(proxy_sb, upx.route(), during=during)
    assert status_of(got["answer"]) == 200, got["answer"][:300]
    [seen] = net.to("upstream.test")
    assert seen.body == b"".join(pieces)


# --- a body cut short or framed wrong (UPX-40) ------------------------------------------------------

def send_raw(sock, data: bytes, timeout: float = 10) -> bytes:
    """`data` sent over the route's socket as it is, the socket's sending side shut after it (the
    client has nothing more to send); what comes back until the proxy closes or `timeout`."""
    import tempfile
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        # Through a short link to its folder: AF_UNIX paths are capped near 108 bytes, and the
        # credential proxy's run directories lie deep in HOME (CPX-01).
        link = Path(tempfile.mkdtemp(prefix="ux-", dir="/tmp")) / "d"
        link.symlink_to(Path(sock).parent)
        try:
            s.connect(str(link / Path(sock).name))
        finally:
            link.unlink()
            link.parent.rmdir()
        try:
            s.sendall(data)
            s.shutdown(socket.SHUT_WR)
        except (BrokenPipeError, ConnectionResetError):
            pass  # answered (and closed) before it was all sent: the answer is still there to read
        out = b""
        try:
            while chunk := s.recv(65536):
                out += chunk
        except (socket.timeout, ConnectionResetError):
            pass
        return out


def status_of(answer: bytes) -> int | None:
    line = answer.split(b"\r\n", 1)[0].split()
    return int(line[1]) if len(line) >= 2 and line[0].startswith(b"HTTP/") and line[1].isdigit() else None


HEAD = b"POST /v1/x HTTP/1.1\r\nHost: 127.0.0.1:18080\r\nContent-Type: application/octet-stream\r\n"

CUT = {
    # Content-Length says more than the client sends before it is done
    "length-half": HEAD + b"Content-Length: 100\r\n\r\n" + b"x" * 50,
    "length-one-short": HEAD + b"Content-Length: 100\r\n\r\n" + b"x" * 99,
    "length-none-sent": HEAD + b"Content-Length: 100\r\n\r\n",
    # chunked, ended before its last chunk
    "chunked-no-last-chunk": HEAD + b"Transfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n",
    "chunked-chunk-cut": HEAD + b"Transfer-Encoding: chunked\r\n\r\n10\r\nhello",
    "chunked-no-end-line": HEAD + b"Transfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n",
    # chunked, framed wrong
    "chunked-size-not-hex": HEAD + b"Transfer-Encoding: chunked\r\n\r\nzz\r\nhello\r\n0\r\n\r\n",
    "chunked-size-signed": HEAD + b"Transfer-Encoding: chunked\r\n\r\n-5\r\nhello\r\n0\r\n\r\n",
    "chunked-data-longer-than-size": HEAD + b"Transfer-Encoding: chunked\r\n\r\n3\r\nhello\r\n0\r\n\r\n",
    "chunked-no-crlf-after-data": HEAD + b"Transfer-Encoding: chunked\r\n\r\n5\r\nhelloXX0\r\n\r\n",
}
CHUNKED = [k for k in CUT if k.startswith("chunked")]


@pytest.mark.parametrize("case", list(CUT))
def test_upx_40_a_body_cut_short_or_framed_wrong_is_a_400_and_nothing_is_relayed(proxy_sb, upx, net, case):
    """UPX-40: a permitted request (UPX-16, UPX-19, UPX-33 refuse none of these) whose body ends
    before its Content-Length, or whose chunked body is framed wrong or ends before its last chunk:
    400, and the upstream is sent none of it. (The chunked cases write down what the proxy does
    already; the Content-Length cases are new.)"""
    got = {}

    def during(stage):
        got["answer"] = send_raw(upx.mounted(stage) / "api.sock", CUT[case])
    upx.serve(proxy_sb, upx.route(maxBodyBytes=1000), during=during)
    assert status_of(got["answer"]) == 400, got["answer"][:300]
    assert net.seen == [], f"relayed: {[(s.method, s.target, s.body[:40]) for s in net.seen]}"


def test_upx_40_a_body_sent_whole_with_its_length_is_relayed(proxy_sb, upx, net):
    """UPX-40's other side (UPX-39): the same request, its 100 bytes all sent: relayed."""
    got = {}

    def during(stage):
        got["answer"] = send_raw(upx.mounted(stage) / "api.sock", HEAD + b"Content-Length: 100\r\n\r\n" + b"x" * 100)
    upx.serve(proxy_sb, upx.route(maxBodyBytes=1000), during=during)
    assert status_of(got["answer"]) == 200, got["answer"][:300]
    [seen] = net.to("upstream.test")
    assert seen.body == b"x" * 100


# --- the host's HTTP(S) proxy (UPX-41) -----------------------------------------------------------

PROXY_VARS = ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "no_proxy", "NO_PROXY")


@pytest.fixture
def direct():
    """An upstream on this machine reached directly, not through the stand-in network: what it was
    asked, (method, path), in order."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler API
            seen.append(("GET", self.path))
            body = b'{"direct": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer((reachable(), 0), Handler)  # not loopback's, which the proxy refuses (CPX-10)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.seen = seen
    yield server
    server.shutdown()
    server.server_close()


def only(net, **names) -> dict:
    """The run's environment's proxy variables: none of them but `names` (each the stand-in network's
    address, or the value given)."""
    url = f"http://127.0.0.1:{net.port}"
    return {**{k: None for k in PROXY_VARS}, **{k: (url if v is True else v) for k, v in names.items()}}


@pytest.mark.parametrize("name", ["HTTP_PROXY", "http_proxy"])
def test_upx_41_an_http_upstream_is_reached_through_HTTP_PROXY(proxy_sb, upx, net, name):
    """UPX-41: HTTP_PROXY (or http_proxy) alone set where the host proxy started: a request to an http
    upstream goes through that proxy, to the route's upstream host."""
    _, [answer] = upx.serve(proxy_sb, upx.route(), asks=[{"target": "/v1/x"}], **only(net, **{name: True}))
    assert answer.status == 200, answer.body[:300]
    assert [(s.scheme, s.host, s.target) for s in net.seen] == [("http", "upstream.test", "/v1/x")]


@pytest.mark.parametrize("name", ["HTTPS_PROXY", "https_proxy"])
def test_upx_41_an_https_upstream_is_reached_through_HTTPS_PROXY(proxy_sb, upx, net, name):
    """UPX-41: HTTPS_PROXY (or https_proxy) alone set: a request to an https upstream goes through
    that proxy (a tunnel to the upstream's host), to the route's upstream host."""
    net.hosts["api.googleapis.com"] = lambda seen: (200, {"Content-Type": "application/json"}, {"path": seen.target})
    _, [answer] = upx.serve(proxy_sb, upx.route(upstream="https://api.googleapis.com"), asks=[{"target": "/v1/x"}],
                            **only(net, **{name: True}))
    assert answer.status == 200, answer.body[:300]
    assert [(s.scheme, s.host, s.target) for s in net.seen] == [("https", "api.googleapis.com", "/v1/x")]


@pytest.mark.parametrize("name", ["NO_PROXY", "no_proxy"])
@pytest.mark.parametrize("value", ["{host}", "localhost,{host},.example.org"])
def test_upx_41_an_upstream_NO_PROXY_names_is_reached_directly(proxy_sb, upx, net, direct, name, value):
    """UPX-41: NO_PROXY (or no_proxy) names the upstream's host: the request goes to the upstream
    directly, not through HTTP_PROXY."""
    upstream = "http://%s:%s" % direct.server_address[:2]
    _, [answer] = upx.serve(proxy_sb, upx.route(upstream=upstream), asks=[{"target": "/v1/x"}],
                            **only(net, HTTP_PROXY=True, http_proxy=True, **{name: value.format(host=direct.server_address[0])}))
    assert answer.status == 200, answer.body[:300]
    assert direct.seen == [("GET", "/v1/x")]
    assert net.seen == [], "went through the proxy NO_PROXY excludes it from"


def test_upx_41_an_upstream_NO_PROXY_does_not_name_goes_through_the_proxy(proxy_sb, upx, net, direct):
    """UPX-41: NO_PROXY naming other hosts only: the request to this upstream still goes through
    HTTP_PROXY."""
    upstream = "http://%s:%s" % direct.server_address[:2]
    upx.serve(proxy_sb, upx.route(upstream=upstream), asks=[{"target": "/v1/x"}],
              **only(net, HTTP_PROXY=True, NO_PROXY="example.org,10.0.0.1"))
    assert [(s.host, s.target) for s in net.seen] == [(direct.server_address[0], "/v1/x")]
    assert direct.seen == []
