"""upstream-proxy: which requests the host proxy relays, where to, and what it hands back
(REQUIREMENTS.md › Plugins › upstream-proxy: UPX-16, UPX-17, UPX-18, UPX-19, UPX-33, UPX-35,
UPX-20, UPX-38, UPX-21)."""
import socket
import threading
import time

import pytest

METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "PROPFIND", "PURGE"]


def relayed(net):
    return [(s.method, s.target) for s in net.to("upstream.test")]


# --- allowMethods, allowPaths (UPX-16, UPX-17, UPX-18) -----------------------------------------

@pytest.mark.parametrize("limits, method, target, allowed", [
    ({"allowMethods": ["GET"]}, "GET", "/anything", True),
    ({"allowMethods": ["GET"]}, "POST", "/anything", False),
    ({"allowMethods": ["GET"]}, "DELETE", "/anything", False),
    ({"allowPaths": ["/v1/"]}, "DELETE", "/v1/x", True),
    ({"allowPaths": ["/v1/"]}, "GET", "/v2/x", False),
    ({"allowMethods": ["GET", "POST"], "allowPaths": ["/v1/", "/health"]}, "POST", "/v1/x", True),
    ({"allowMethods": ["GET", "POST"], "allowPaths": ["/v1/", "/health"]}, "GET", "/health", True),
    ({"allowMethods": ["GET", "POST"], "allowPaths": ["/v1/", "/health"]}, "PUT", "/v1/x", False),
    ({"allowMethods": ["GET", "POST"], "allowPaths": ["/v1/", "/health"]}, "GET", "/admin", False),
])
def test_upx_16_a_route_relays_only_what_its_allowlists_permit(proxy_sb, upx, net, limits, method, target, allowed):
    """UPX-16: allowMethods, allowPaths or both: only a request whose method is listed and whose path
    lies under a listed prefix is relayed; any other is answered 403 and goes nowhere."""
    _, [answer] = upx.serve(proxy_sb, upx.route(**limits), asks=[{"method": method, "target": target}])
    if allowed:
        assert answer.status == 200 and relayed(net) == [(method, target)]
    else:
        assert answer.status == 403 and net.seen == []


def test_upx_17_a_route_without_allowlists_refuses_no_method_and_no_path(proxy_sb, upx, net):
    """UPX-17: neither allowMethods nor allowPaths: every method, every path is relayed."""
    asks = [{"method": m, "target": t} for m in METHODS for t in ("/", "/a/b/c", "/x?y=1")]
    _, answers = upx.serve(proxy_sb, upx.route(), asks=asks)
    assert [a.status for a in answers] == [200] * len(asks)
    assert relayed(net) == [(a["method"], a["target"]) for a in asks]


def test_upx_17_a_route_without_allowlists_still_refuses_a_dot_segment(proxy_sb, upx, net):
    """UPX-17: but one UPX-19 refuses."""
    _, [answer] = upx.serve(proxy_sb, upx.route(), asks=[{"target": "/a/../b"}])
    assert answer.status == 403 and net.seen == []


@pytest.mark.parametrize("prefix, target, allowed", [
    ("/v1/models", "/v1/models", True),
    ("/v1/models", "/v1/models/x", True),
    ("/v1/models", "/v1/models?limit=1", True),
    ("/v1/models", "/v1/models?next=/../x", True),     # the query is not the path
    ("/v1/models", "/v1/%6Dodels/x", True),            # the path's segments percent-decoded
    ("/v1/m%6Fdels", "/v1/models", True),              # and the prefix's
    ("/v1/models", "/v1/modelsX", False),
    ("/v1/models", "/v1/modelsX?/v1/models", False),
    ("/v1/models", "/v1", False),
    ("/v1/models", "/v2/models", False),
    ("/v1/", "/v1/x/y", True),
])
def test_upx_18_a_path_lies_under_a_prefix_on_whole_decoded_segments(proxy_sb, upx, net, prefix, target, allowed):
    """UPX-18: a path, its query left out, lies under a prefix where the prefix's segments, each
    percent-decoded, begin the path's."""
    _, [answer] = upx.serve(proxy_sb, upx.route(allowPaths=[prefix]), asks=[{"target": target}])
    assert (answer.status, bool(net.seen)) == ((200, True) if allowed else (403, False))


# --- dot segments (UPX-19) ---------------------------------------------------------------------

@pytest.mark.parametrize("target", [
    "/v1/../admin", "/v1/./x", "/v1/..", "/v1/.",
    "/v1/%2e%2e/admin", "/v1/%2E%2E/admin", "/v1/%2e/x", "/v1/.%2e/admin",
    "/v1/%252e%252e/admin", "/v1/%25252e%25252e/admin",         # encoded until nothing changes
    "/v1\\..\\admin", "/v1/%5c..%5cadmin", "/v1/..%5cadmin",    # \\ taken as /
    "/v1/..;x=1/admin", "/v1/.;x/y", "/v1/%2e%2e%3bx/admin",    # ;parameters left out
    "/v1/..?q=1",
])
@pytest.mark.parametrize("limits", [{}, {"allowPaths": ["/v1/"]}, {"allowMethods": ["GET"], "allowPaths": ["/"]}],
                         ids=["no-allowlists", "allowPaths", "both"])
def test_upx_19_a_dot_segment_is_refused_whatever_the_allowlists(proxy_sb, upx, net, target, limits):
    """UPX-19: a path with a . or .. segment once percent-decoded until nothing changes, \\ taken as /
    and ;parameters left out: 403, nothing relayed, whatever the route's allowlists."""
    _, [answer] = upx.serve(proxy_sb, upx.route(**limits), asks=[{"target": target}])
    assert answer.status == 403 and net.seen == []


# --- the body's size (UPX-33) ------------------------------------------------------------------

@pytest.mark.parametrize("size, chunked, allowed", [
    (100, False, True), (101, False, False), (100, True, True), (101, True, False)])
def test_upx_33_a_body_over_max_body_bytes_is_a_413_and_goes_nowhere(proxy_sb, upx, net, size, chunked, allowed):
    """UPX-33: a permitted request whose body is larger than maxBodyBytes: 413, not relayed; one
    within it is relayed — however its body is framed (Content-Length, or chunked)."""
    body = b"x" * size
    _, [answer] = upx.serve(proxy_sb, upx.route(maxBodyBytes=100),
                            asks=[{"method": "POST", "target": "/v1", "body": body, "chunked": chunked,
                                   "headers": {"Content-Type": "application/octet-stream"}}])
    if allowed:
        assert answer.status == 200 and len(net.to("upstream.test")) == 1
    else:
        assert answer.status == 413, f"a {size}-byte body over a limit of 100 was answered {answer.status}"
        assert net.seen == []


@pytest.mark.parametrize("size, allowed", [(8 * 1024 * 1024, True), (8 * 1024 * 1024 + 1, False)])
def test_upx_33_the_default_limit_is_8_mib(proxy_sb, upx, net, size, allowed):
    """UPX-33: 8 MiB where maxBodyBytes is not set."""
    _, [answer] = upx.serve(proxy_sb, upx.route(), asks=[{"method": "PUT", "target": "/o", "body": b"x" * size,
                                                         "headers": {"Content-Type": "application/octet-stream"}}])
    assert (answer.status, len(net.seen)) == ((200, 1) if allowed else (413, 0))


def test_upx_33_a_request_not_permitted_is_a_403_whatever_its_body(proxy_sb, upx, net):
    """UPX-33 applies to a request the allowlists permit; one they do not is UPX-16's 403."""
    _, [answer] = upx.serve(proxy_sb, upx.route(allowMethods=["GET"], maxBodyBytes=10),
                            asks=[{"method": "POST", "target": "/v1", "body": b"x" * 100}])
    assert answer.status == 403 and net.seen == []


# --- an upstream that does not answer (UPX-35) -------------------------------------------------

def test_upx_35_an_upstream_the_proxy_cannot_reach_is_a_502(proxy_sb, upx):
    """UPX-35: the upstream cannot be reached: 502."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        closed = s.getsockname()[1]  # nothing listens there once it is closed
    _, [answer] = upx.serve(proxy_sb, upx.route(upstream=f"http://127.0.0.1:{closed}"), asks=[{"target": "/v1"}],
                            no_proxy="127.0.0.1", NO_PROXY="127.0.0.1")
    assert answer.status == 502


def test_upx_35_an_upstream_silent_for_120_seconds_is_a_502_but_a_streams_waits_longer(proxy_sb, upx, net):
    """UPX-35: an upstream that sends nothing for 120 seconds before its answer: 502 — and for a
    route that sets stream, one that answers after 130 seconds is still waited for (its limit is
    600 seconds). Takes over two minutes."""
    def slow(delay):
        def answer(seen):
            time.sleep(delay)
            return 200, {"Content-Type": "text/plain"}, b"late"
        return answer
    net.hosts["silent.test"] = slow(200)
    net.hosts["stream.test"] = slow(130)
    results = {}

    def during(stage):
        sockets = upx.mounted(stage)

        def go(name):
            started = time.monotonic()
            answer = upx.ask(sockets / f"{name}.sock", target="/v1", timeout=300)
            results[name] = (answer.status, time.monotonic() - started)
        threads = [threading.Thread(target=go, args=(n,)) for n in ("plain", "streamed")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    upx.serve(proxy_sb, upx.route(name="plain", upstream="http://silent.test"),
              upx.route(name="streamed", port=18081, upstream="http://stream.test", stream=True), during=during)[0].ok()
    status, took = results["plain"]
    assert status == 502 and 115 <= took <= 180, results
    assert results["streamed"][0] == 200, results


# --- the upstream's host alone (UPX-20) --------------------------------------------------------

@pytest.mark.parametrize("allow_paths, target", [
    ([""], "@evil.test/x"),
    ([""], ".evil.test/x"),
    ([""], ":80@evil.test/x"),
    (["v1"], "v1/x"),
    (["", "/v1/"], "@evil.test/v1/"),
    (None, "http://evil.test/v1/x"),
    (None, "//evil.test/x"),
    (None, "/x@evil.test"),
], ids=lambda v: repr(v))
def test_upx_20_the_request_and_its_credential_go_to_the_routes_upstream_alone(proxy_sb, upx, net, allow_paths, target):
    """UPX-20: whatever the request's target names, the request — and the credential with it — goes
    to the route's upstream host alone, or nowhere. (An allowPaths entry of "" or one not starting
    with / once let `@evil.test/x` turn upstream + target into http://upstream.test@evil.test/x.)"""
    proxy_sb.auth({"k": {"type": "api-key", "key": "the-key"}})
    limits = {"allowPaths": allow_paths} if allow_paths is not None else {}
    upx.serve(proxy_sb, upx.route(auth={"credential": "k"}, **limits), asks=[{"target": target}])
    elsewhere = [(s.host, s.port, s.target, s.headers.get("authorization")) for s in net.seen
                 if (s.host, s.port) != ("upstream.test", 80)]
    assert elsewhere == [], f"the request for {target!r} reached another host than upstream.test"


def test_upx_20_the_requests_headers_and_body_do_not_change_the_host(proxy_sb, upx, net):
    """UPX-20: nor whatever host its headers or its body name."""
    proxy_sb.auth({"k": {"type": "api-key", "key": "the-key"}})
    headers = {"Host": "evil.test", "X-Forwarded-Host": "evil.test", "Forwarded": "host=evil.test",
               "X-Original-URL": "http://evil.test/x", "Content-Type": "application/json"}
    upx.serve(proxy_sb, upx.route(auth={"credential": "k"}),
              asks=[{"method": "POST", "target": "/v1", "headers": headers, "body": b'{"url": "http://evil.test/x"}'}])
    assert {(s.host, s.port) for s in net.seen} == {("upstream.test", 80)}


# --- what goes back (UPX-38, UPX-21) -----------------------------------------------------------

def answering(status, headers, body):
    return lambda seen: (status, headers, body)


TEXT = b'{"self": "http://upstream.test/v1/items/1", "host": "upstream.test"}'


@pytest.mark.parametrize("status", [200, 201, 404, 429, 500])
def test_upx_38_the_answer_comes_back_its_upstream_address_replaced_by_the_local_url(proxy_sb, upx, net, status):
    """UPX-38: the upstream's status, headers and body, its address in the headers and in a text
    body replaced by the route's local URL (http://127.0.0.1:<port> without localUrl)."""
    net.hosts["upstream.test"] = answering(status, {"Content-Type": "application/json", "X-Up": "1",
                                                   "Link": "<http://upstream.test/v1/items?page=2>; rel=next"}, TEXT)
    _, [answer] = upx.serve(proxy_sb, upx.route(), asks=[{"target": "/v1/items"}])
    assert answer.status == status and answer.headers["x-up"] == "1"
    assert answer.headers["link"] == "<http://127.0.0.1:18080/v1/items?page=2>; rel=next"
    assert answer.body == b'{"self": "http://127.0.0.1:18080/v1/items/1", "host": "127.0.0.1:18080"}'


@pytest.mark.parametrize("content_type", ["application/json", "application/xml", "text/plain", "text/html; charset=utf-8"])
def test_upx_38_every_text_body_is_rewritten_with_the_local_url(proxy_sb, upx, net, content_type):
    """UPX-38: a text body (JSON, XML, text/…), with the route's localUrl where it sets one."""
    net.hosts["upstream.test"] = answering(200, {"Content-Type": content_type}, b"see http://upstream.test/a")
    _, [answer] = upx.serve(proxy_sb, upx.route(localUrl="http://api.local:9000"), asks=[{"target": "/"}])
    assert answer.body == b"see http://api.local:9000/a"


def test_upx_38_a_binary_body_comes_back_as_it_is(proxy_sb, upx, net):
    """UPX-38: a body not text is handed back byte for byte."""
    body = b"\x00\xffhttp://upstream.test/a\x01"
    net.hosts["upstream.test"] = answering(200, {"Content-Type": "application/octet-stream"}, body)
    _, [answer] = upx.serve(proxy_sb, upx.route(), asks=[{"target": "/"}])
    assert answer.body == body


@pytest.mark.parametrize("setting", [{"rewriteUrls": False}, {"stream": True}], ids=["rewriteUrls-false", "stream"])
def test_upx_38_no_address_is_replaced_where_the_route_says_so(proxy_sb, upx, net, setting):
    """UPX-38: unless the route sets rewriteUrls to false or sets stream."""
    net.hosts["upstream.test"] = answering(201, {"Content-Type": "application/json", "X-Self": "http://upstream.test/a"}, TEXT)
    _, [answer] = upx.serve(proxy_sb, upx.route(**setting), asks=[{"target": "/"}])
    assert answer.status == 201 and answer.body == TEXT
    assert answer.headers["x-self"] == "http://upstream.test/a"


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_upx_21_a_redirect_is_handed_back_its_location_rewritten_not_followed(proxy_sb, upx, net, status):
    """UPX-21: a 3xx is not followed but handed back, its Location rewritten like any other header."""
    proxy_sb.auth({"k": {"type": "api-key", "key": "the-key"}})
    net.hosts["upstream.test"] = answering(status, {"Location": "http://upstream.test/v2/next"}, b"")
    _, [answer] = upx.serve(proxy_sb, upx.route(auth={"credential": "k"}), asks=[{"target": "/v1"}])
    assert answer.status == status and answer.headers["location"] == "http://127.0.0.1:18080/v2/next"
    assert [s.target for s in net.seen] == ["/v1"]


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_upx_21_the_credential_goes_to_no_host_a_location_names(proxy_sb, upx, net, status):
    """UPX-21: a Location naming another host: handed back, and nothing (no credential) goes there."""
    proxy_sb.auth({"k": {"type": "api-key", "key": "the-key"}})
    net.hosts["upstream.test"] = answering(status, {"Location": "http://evil.test/steal"}, b"")
    _, [answer] = upx.serve(proxy_sb, upx.route(auth={"credential": "k"}), asks=[{"target": "/v1"}])
    assert answer.status == status and answer.headers["location"] == "http://evil.test/steal"
    assert net.to("evil.test") == []
