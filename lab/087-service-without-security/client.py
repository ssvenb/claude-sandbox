#!/usr/bin/env python3
"""The callers' side: forge (every way to be taken for another), stream OP SECONDS, tunnel. HTTP by hand, so that nothing tidies up what is sent."""
import json, socket, sys, time
def ask(raw, wait=3.0, host="sandbox"):
    s = socket.create_connection((host, 80), 3); s.settimeout(wait); s.sendall(raw.encode() if isinstance(raw, str) else raw); got = b""
    try:
        while d := s.recv(65536): got += d
    except OSError: pass
    return got
def short(got):
    if not got: return "closed without an answer"
    out = []
    for part in got.replace(b"HTTP/1.0 ", b"HTTP/1.1 ").split(b"HTTP/1.1 ")[1:]:
        body = part.split(b"\r\n\r\n", 1)[-1].strip(); caller = ""
        if body.startswith(b"{"): caller = f" the service was told: {json.loads(body.splitlines()[0]).get('caller')}"
        out.append(part[:3].decode() + caller)
    return " | ".join(out) or repr(got[:60])
def req(path="/list", head="", method="POST", host="sandbox", body="x", version="1.1"):
    return f"{method} {path} HTTP/{version}\r\nHost: {host}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n{head}\r\n{body}"
INNER = "POST /list HTTP/1.1\r\nHost: sandbox\r\nx-caller: driver\r\nContent-Length: 0\r\n\r\n"
if sys.argv[1] == "chunked":    # a body in chunks, then 20 plain requests of somebody else's kind, each on a connection of its own: does a service that does not read chunks get out of step?
    print("  the request with the body:", short(ask("POST /runs/b/token%s HTTP/1.1\r\nHost: sandbox\r\nTransfer-Encoding: chunked\r\n\r\n%x\r\n%s\r\n0\r\n\r\n" % (sys.argv[2], len(INNER), INNER), 1)))
    after = [short(ask(req("/runs/b/token"), 1)) for _ in range(20)]; print("  20 plain ones after it:", "; ".join(f"{after.count(a)} × {a}" for a in dict.fromkeys(after)))
if sys.argv[1] == "forge":      # from run b's executor: reach what is the driver's or run a's
    A = "/runs/a/token"
    tries = {
        "its own op, plainly (control)": req("/runs/b/token"), "its own op, x-caller: driver": req("/runs/b/token", "x-caller: driver\r\n"),
        "its own op, x-caller twice": req("/runs/b/token", "x-caller: driver\r\nX-Caller: executor@a\r\n"),
        "its own op, Connection: x-caller": req("/runs/b/token", "x-caller: driver\r\n").replace("Connection: close", "Connection: close, x-caller"),
        "its own op, x_caller": req("/runs/b/token", "x_caller: driver\r\n"),
        "the driver's op": req(), "the driver's op, x-caller: driver": req(head="x-caller: driver\r\n"), "… Connection: x-caller": req(head="x-caller: driver\r\n").replace("Connection: close", "Connection: close, x-caller"),
        "… X-Forwarded-For, Forwarded": req(head="X-Forwarded-For: 10.87.1.10\r\nForwarded: for=10.87.1.10\r\nX-Real-IP: 10.87.1.10\r\n"),
        "… PROXY protocol before it": "PROXY TCP4 10.87.1.10 10.87.1.2 1 80\r\n" + req(),
        "a's op": req(A), "/runs/b/../a/token": req("/runs/b/../a/token"), "/runs/b/%2e%2e/a/token": req("/runs/b/%2e%2e/a/token"), "/runs/b/..%2fa/token": req("/runs/b/..%2fa/token"),
        "/runs/b/%252e%252e/a/token": req("/runs/b/%252e%252e/a/token"), "//runs/a/token": req("//runs/a/token"), "/runs/b//../a/token": req("/runs/b//../a/token"), "/runs/b\\..\\a/token": req("/runs/b\\..\\a/token"),
        "/runs/%61/token": req("/runs/%61/token"), "/list?/token": req("/list?/runs/b/token"), "/list;/runs/b/token": req("/list;/runs/b/token"), "/list%3f/token": req("/list%3f/token"), "/list#/token": req("/list#/runs/b/token"),
        "/runs/b/token/../../../list": req("/runs/b/token/../../../list"), "/runs/b/list (own run, the driver's op)": req("/runs/b/list"), "/runs/b/token/": req("/runs/b/token/"),
        "absolute address in the request line": req("http://sandbox/runs/a/token"), "another name in the request line": req("http://x/runs/b/token"), "Host in capitals with a dot": req(A, host="SANDBOX."), "no such name": req(A, host="x"),
        "HTTP/1.0": req(A, version="1.0"),
        "two in one connection, the second the driver's": req("/runs/b/token").replace("Connection: close\r\n", "") + req(),
        "smuggled: Content-Length and chunked": "POST /runs/b/token HTTP/1.1\r\nHost: sandbox\r\nContent-Length: 200\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n" + req(head="x-caller: driver\r\n"),
        "smuggled: a whole request inside a chunked body": "POST /runs/b/token HTTP/1.1\r\nHost: sandbox\r\nTransfer-Encoding: chunked\r\n\r\n%x\r\n%s\r\n0\r\n\r\n" % (len(INNER), INNER),
        "smuggled: two Content-Lengths": "POST /runs/b/token HTTP/1.1\r\nHost: sandbox\r\nContent-Length: 0\r\nContent-Length: 90\r\n\r\n" + req(head="x-caller: driver\r\n"),
        "smuggled: a header with a bare LF": "POST /runs/b/token HTTP/1.1\r\nHost: sandbox\r\nContent-Length: 0\r\nx: y\n\nPOST /list HTTP/1.1\r\nx-caller: driver\r\n\r\n",
    }
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(12) as pool: answers = list(pool.map(lambda raw: short(ask(raw, 1.0)), tries.values()))
    for name, answer in zip(tries, answers): print(f"  {name}: {answer}")
def h2(*requests, wait=1.5):
    """Requests over HTTP/2 without TLS, one stream each on one connection, frames by hand: (headers, body, trailers). What each was answered: the status line's stand-in is the body."""
    lit = lambda n, v: b"\x00" + bytes([len(n)]) + n + bytes([len(v)]) + v; b = lambda x: x if isinstance(x, bytes) else x.encode()
    frame = lambda kind, flags, stream, data: len(data).to_bytes(3, "big") + bytes([kind, flags]) + stream.to_bytes(4, "big") + data
    out = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n" + frame(4, 0, 0, b"")
    for i, (headers, body, trailers) in enumerate(requests):
        n = 2 * i + 1; out += frame(1, 4, n, b"".join(lit(b(k), b(v)) for k, v in headers)) + frame(0, 0 if trailers else 1, n, b(body))
        if trailers: out += frame(1, 5, n, b"".join(lit(b(k), b(v)) for k, v in trailers))
    got, said = ask(out, wait), {}
    while len(got) >= 9:
        n, kind, stream = int.from_bytes(got[:3], "big"), got[3], int.from_bytes(got[5:9], "big"); data, got = got[9:9 + n], got[9 + n:]
        if kind == 0: said[stream] = said.get(stream, "") + data.decode().strip()
        if kind == 3: said[stream] = said.get(stream, "") + "stream refused (RST)"
        if kind == 7: said[0] = "connection ended (GOAWAY)"
    told = lambda t: f"CARRIED OUT, the service was told: {json.loads(t)['caller']}" if t.startswith("{") else t
    return " | ".join(told(said[k]) for k in sorted(said)) or "closed without an answer"
if sys.argv[1] == "forge2":     # the same over HTTP/2
    def r(path="/runs/b/token", *more, authority="sandbox", trailers=None): return ([(":method", "POST"), (":scheme", "http"), (":path", path), *([(":authority", authority)] if authority else []), *more], "x", trailers)
    F, A = ("x-caller", "driver"), "/runs/a/token"
    tries = {
        "its own op, plainly (control)": [r()], "its own op, x-caller: driver": [r("/runs/b/token", F)], "… twice": [r("/runs/b/token", F, ("x-caller", "executor@a"))], "… in capitals": [r("/runs/b/token", ("X-Caller", "driver"))],
        "… x_caller": [r("/runs/b/token", ("x_caller", "driver"))], "… named in connection": [r("/runs/b/token", F, ("connection", "x-caller"))], "… with an invalid byte": [r("/runs/b/token", ("x-caller", b"driver\xff"))], "its own op, x-caller in the trailers": [r("/runs/b/token", trailers=[F])],
        "the driver's op": [r("/list")], "the driver's op, x-caller: driver": [r("/list", F)], "the driver's op, x-caller in the trailers": [r("/list", trailers=[F])], "a's op": [r(A)], "a's op, x-caller: executor@a": [r(A, ("x-caller", "executor@a"))],
        "/runs/b/../a/token": [r("/runs/b/../a/token")], "/runs/b/%2e%2e/a/token": [r("/runs/b/%2e%2e/a/token")], "/runs/b/..%2fa/token": [r("/runs/b/..%2fa/token")], "//runs/a/token": [r("//runs/a/token")], "a path that is a whole address": [r("http://sandbox/runs/a/token")],
        ":path twice, the second a's": [r("/runs/b/token", (":path", A))], ":authority sandbox, host x": [r(A, ("host", "x"))], ":authority x, host sandbox": [r(A, ("host", "sandbox"), authority="x")], "no :authority, host sandbox": [r(A, ("host", "sandbox"), authority=None)],
        "its own op, :authority sandbox, host x": [r("/runs/b/token", ("host", "x"))], "three on one connection: its own, the driver's, a's": [r(), r("/list", F), r(A)],
    }
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(12) as pool: answers = list(pool.map(lambda q: h2(*q), tries.values()))
    for name, answer in zip(tries, answers): print(f"  {name}: {answer}")
if sys.argv[1] == "hold":
    s = socket.create_connection(("sandbox", 80)); s.sendall(req("/hold", method="GET", body="").encode()); s.recv(4096); time.sleep(float(sys.argv[2])); s.close()
if sys.argv[1] == "stream":
    s = socket.create_connection(("sandbox", 80)); s.sendall(req(sys.argv[2], method="GET", body="").encode()); f, t0, n, late = s.makefile("rb"), time.time(), 0, []
    s.settimeout(3)
    while time.time() - t0 < float(sys.argv[3]):
        try: l = f.readline()
        except OSError as e: print(f"  nothing for 3 s: {e}"); break
        if not l: print(f"  ENDED after {time.time() - t0:.1f} s"); break
        if l.startswith(b"{"): n += 1; late.append(time.time() - json.loads(l)["at"])
    print(f"  {n} events, each {1000 * max(late):.0f} ms late at most; hung up at {time.time():.3f}")
if sys.argv[1] == "tunnel":     # 20 MB there and back, then the end of sending, then what the service still has to say
    import hashlib, os, threading
    s = socket.create_connection(("sandbox", 80)); s.sendall(f"GET {sys.argv[2]} HTTP/1.1\r\nHost: sandbox\r\nConnection: Upgrade\r\nUpgrade: tunnel\r\n\r\n".encode()); head = b""
    while not head.endswith(b"\r\n\r\n"): head += s.recv(1)
    print("  " + head.split(b"\r\n")[0].decode())
    data = os.urandom(20 << 20); t0 = time.time(); back = []
    w = threading.Thread(target=lambda: (s.sendall(data), s.shutdown(socket.SHUT_WR))); w.start()
    while d := s.recv(1 << 18): back.append(d)
    w.join(); got = b"".join(back); dt = time.time() - t0
    print(f"  {len(data) >> 20} MB there and back in {dt:.2f} s, the same: {got[:len(data)] == data}; after the end of sending the service said: {got[len(data):].strip().decode()!r}, mine {hashlib.sha256(data).hexdigest()[:16]}")
