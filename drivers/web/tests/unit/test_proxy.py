"""drivers/web/proxy.py: one request, or a WebSocket, relayed to another server and its answer back."""
import asyncio
import re
import socket
import threading

import proxy
import pytest
from websockets.sync.server import serve as ws_serve


def upstream(listener, answer=b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\nKeep-Alive: x\r\n\r\n%s"):
    """A server that answers each request with the request it got (its head and body), on `listener`."""
    got = []

    def serve():
        while True:
            try:
                c, _ = listener.accept()
            except OSError:
                return
            with c:
                data = b""
                while b"\r\n\r\n" not in data:
                    data += c.recv(65536)
                head, _, body = data.partition(b"\r\n\r\n")
                if m := re.search(rb"(?i)content-length: *(\d+)", head):
                    while len(body) < int(m[1]):
                        body += c.recv(65536)
                elif re.search(rb"(?i)transfer-encoding: *chunked", head):
                    while not body.endswith(b"0\r\n\r\n"):
                        body += c.recv(65536)
                got.append((head.decode(), body))
                c.sendall(answer % (len(head), head))
    threading.Thread(target=serve, daemon=True).start()
    return got


def scope(path="/x", query=b"", headers=(), method="GET", kind="http"):
    return {"type": kind, "method": method, "path": path, "raw_path": path.encode(), "query_string": query,
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers]}


def ask(s, open_socket, secret=None, drop_cookies=False, body=(b"",)):
    """What relay() answers a request of scope `s` with body chunks `body`: its status, headers and body."""
    sent, chunks = [], list(body)

    async def receive():
        chunk = chunks.pop(0) if chunks else None
        if chunk is None:
            return {"type": "http.disconnect"}
        if callable(chunk):
            chunk = await asyncio.to_thread(chunk)
        return {"type": "http.request", "body": chunk, "more_body": bool(chunks)}

    async def send(message):
        sent.append(message)
    asyncio.run(proxy.relay(s, receive, send, open_socket, secret=secret, drop_cookies=drop_cookies))
    start = sent[0]
    return start["status"], {k.decode().lower(): v.decode() for k, v in start["headers"]}, b"".join(m.get("body", b"") for m in sent[1:])


@pytest.fixture
def tcp():
    listener = socket.create_server(("127.0.0.1", 0))
    got = upstream(listener)
    yield got, (lambda ws=False: listener.getsockname())
    listener.close()


def test_a_request_goes_on_as_it_came_but_for_the_headers_of_this_hop(tcp):
    got, where = tcp
    status, headers, body = ask(scope("/a%20b/x", b"y=1", [("Host", "box:8787"), ("Connection", "keep-alive"), ("X-Mine", "1"),
                                                         ("Upgrade", "h2c"), ("Cookie", "a=1")]), where)
    [(head, sent)] = got
    assert status == 200 and head.startswith("GET /a%20b/x?y=1 HTTP/1.1\r\n") and sent == b""
    assert "host: box:8787" in head.lower() and "x-mine: 1" in head and "cookie: a=1" in head
    assert "upgrade" not in head.lower() and "h2c" not in head
    assert "keep-alive" not in headers and headers["content-length"] == str(len(body)) and body == head.encode()


def test_a_body_goes_on_with_its_length_or_chunked(tcp):
    got, where = tcp
    ask(scope(method="POST", headers=[("Content-Length", "6")]), where, body=[b"abc", b"def"])
    ask(scope(method="POST", headers=[("Transfer-Encoding", "chunked")]), where, body=[b"abc", b"def"])
    ask(scope(method="POST"), where, body=[b"ignored"])  # neither: a request without one
    assert [b for _, b in got] == [b"abcdef", b"3\r\nabc\r\n3\r\ndef\r\n0\r\n\r\n", b""]
    assert "transfer-encoding" not in got[2][0].lower()  # not an empty chunked stream


def test_an_upload_streams_to_the_server_as_it_comes(tmp_path):
    """A big body (a file dropped into a plugin's editor) is not held in memory until it is all there: the
    server has its first half while the browser still sends the second."""
    listener, half, got, first = socket.create_server(("127.0.0.1", 0)), b"x" * (1 << 20), bytearray(), threading.Event()

    def serve():
        c, _ = listener.accept()
        with c:
            head = b""
            while b"\r\n\r\n" not in head:
                head += c.recv(65536)
            head, _, body = head.partition(b"\r\n\r\n")
            got.extend(body)
            while len(got) < 2 * len(half):
                if len(got) >= len(half):
                    first.set()
                got.extend(c.recv(65536))
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
    threading.Thread(target=serve, daemon=True).start()

    def second():
        assert first.wait(10), "the server saw nothing of it before it was all sent"
        return half
    status, _, body = ask(scope(method="PUT", headers=[("Content-Length", str(2 * len(half)))]), lambda: listener.getsockname(),
                          body=[half, second])
    assert (status, body, bytes(got)) == (200, b"ok", half * 2)
    listener.close()


def test_a_demos_request_goes_without_our_sign_ins_cookies(tcp):
    got, where = tcp
    ask(scope(headers=[("Cookie", "_oauth2_proxy=me; a=1; _oauth2_proxy_csrf=x"), ("Cookie", "b=2")]), where, drop_cookies=True)
    ask(scope(headers=[("Cookie", "_oauth2_proxy=me")]), where, drop_cookies=True)  # nothing else: no Cookie at all
    assert "Cookie: a=1; b=2" in got[0][0] and "me" not in got[0][0] and "cookie" not in got[1][0].lower()


def test_a_server_that_cannot_be_reached_is_a_bad_gateway():
    def unpublished(ws=False):
        raise ValueError("port 3001 of 0a1b2c is not published")
    status, _, body = ask(scope(), unpublished)
    assert (status, body) == (502, b'{"error":"port 3001 of 0a1b2c is not published"}')
    closed = socket.create_server(("127.0.0.1", 0))
    where = closed.getsockname()
    closed.close()
    status, _, body = ask(scope(), lambda: where)
    assert status == 502 and b"error" in body


@pytest.mark.parametrize("sent", [[], ["forged"], ["forged", ""]])
def test_SEC_114_a_plugins_server_gets_its_secret_once_and_none_a_browser_sent(sent):
    """In a request and as a WebSocket opens; a demo, which has none, gets what the browser sent."""
    seen = []

    def carried(headers):
        return [v for k, v in headers if k.lower() == "x-claude-sandbox-page"]
    given = [("Host", "127.0.0.1:8787"), *((name, value) for name, value in zip(("X-Claude-Sandbox-Page", "x-claude-sandbox-page"), sent))]
    with socket.create_server(("127.0.0.1", 0)) as listener:
        got = upstream(listener)
        for secret in ("s3cret", None):
            assert ask(scope("/plugins/p/", headers=given), listener.getsockname, secret=secret)[0] == 200
        assert [carried(line.split(": ", 1) for line in head.split("\r\n")[1:]) for head, _ in got] == [["s3cret"], sent]
        assert got[0][0].startswith("GET /plugins/p/ HTTP/1.1") and "host: 127.0.0.1:8787" in got[0][0].lower()

    def note(conn):
        seen.append(carried(conn.request.headers.raw_items()))
        conn.send("x")
    with ws_serve(note, "127.0.0.1", 0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        talk(scope("/plugins/p/ws", headers=given, kind="websocket"), lambda ws=False: socket.create_connection(server.socket.getsockname()), [], secret="s3cret")
        server.shutdown()
    assert seen == [["s3cret"]]


def talk(s, open_socket, messages, secret=None):
    """A WebSocket relayed: what the browser is sent while it sends `messages`, then hangs up once
    it has its answers."""
    sent, heard = [], asyncio.Event()
    inbox = [{"type": "websocket.connect"}, *messages]

    async def receive():
        if inbox:
            return inbox.pop(0)
        await heard.wait()
        return {"type": "websocket.disconnect"}

    async def send(message):
        sent.append(message)
        if sum(m["type"] == "websocket.send" for m in sent) > len(messages) or message["type"] == "websocket.close":
            heard.set()
    asyncio.run(proxy.relay(s, receive, send, open_socket, secret=secret))
    return sent


def test_a_websocket_passes_as_it_came_both_ways():
    def echo(conn):
        conn.send(f"{conn.request.headers['Host']} {conn.request.path} {conn.request.headers.get('X-Mine')}")
        for message in conn:
            conn.send(message)
    server = ws_serve(echo, "127.0.0.1", 0, subprotocols=["vscode"])
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def open_socket(ws=False):
        return socket.create_connection(server.socket.getsockname())
    s = {**scope("/plugins/p/ws", b"t=1", [("Host", "127.0.0.1:8787"), ("X-Mine", "1"), ("Sec-WebSocket-Key", "x")], kind="websocket"),
         "subprotocols": ["vscode"]}
    sent = talk(s, open_socket, [{"type": "websocket.receive", "text": "text"}, {"type": "websocket.receive", "bytes": b"\x00bytes"}])
    assert sent[0] == {"type": "websocket.accept", "subprotocol": "vscode"}
    assert [m.get("text", m.get("bytes")) for m in sent if m["type"] == "websocket.send"] == ["127.0.0.1:8787 /plugins/p/ws?t=1 1", "text", b"\x00bytes"]
    server.shutdown()


def test_a_websocket_the_server_ends_is_ended_with_its_code():
    def bye(conn):
        conn.close(4001)
    with socket.create_server(("127.0.0.1", 0)) as listener:
        server = ws_serve(bye, sock=listener)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        sent = talk(scope(headers=[("Host", "demo")], kind="websocket"), lambda ws=False: socket.create_connection(listener.getsockname()), [])
        assert sent[0]["type"] == "websocket.accept" and sent[-1] == {"type": "websocket.close", "code": 4001}
        server.shutdown()


def test_WEB_249_a_websocket_that_cannot_be_reached_is_answered_502():
    """Regression: with 403, as if it were the guard's."""
    def unpublished(ws=False):
        raise ValueError("not published")
    refused = talk(scope(kind="websocket"), unpublished, [])
    assert [m["type"] for m in refused] == ["websocket.http.response.start", "websocket.http.response.body"] and refused[0]["status"] == 502 and b"not published" in refused[1]["body"]
    with socket.create_server(("127.0.0.1", 0)) as listener:  # takes the connection, says nothing a WebSocket would
        threading.Thread(target=lambda: listener.accept()[0].sendall(b"HTTP/1.1 404 Not Found\r\n\r\n"), daemon=True).start()
        assert talk(scope(kind="websocket"), lambda ws=False: socket.create_connection(listener.getsockname()), [])[0]["status"] == 502
