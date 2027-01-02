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
    if got[3:4] == b"\x04": return "HTTP/2 spoken, " + ("nothing asked" if got.count(b"HTTP/") == 0 else "?")
    for part in got.replace(b"HTTP/1.0 ", b"HTTP/1.1 ").split(b"HTTP/1.1 ")[1:]:
        body = part.split(b"\r\n\r\n", 1)[-1].strip(); caller = ""
        if body.startswith(b"{"): caller = f" the service was told: {json.loads(body.splitlines()[0]).get('caller')}"
        out.append(part[:3].decode() + caller)
    return " | ".join(out) or repr(got[:60])
def req(path="/list", head="", method="POST", host="sandbox", body="x", version="1.1"):
    return f"{method} {path} HTTP/{version}\r\nHost: {host}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n{head}\r\n{body}"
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
        "HTTP/1.0": req(A, version="1.0"), "HTTP/2 without TLS": b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n" + bytes(3) + b"\x04" + bytes(5),
        "two in one connection, the second the driver's": req("/runs/b/token").replace("Connection: close\r\n", "") + req(),
        "smuggled: Content-Length and chunked": "POST /runs/b/token HTTP/1.1\r\nHost: sandbox\r\nContent-Length: 200\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n" + req(head="x-caller: driver\r\n"),
        "smuggled: two Content-Lengths": "POST /runs/b/token HTTP/1.1\r\nHost: sandbox\r\nContent-Length: 0\r\nContent-Length: 90\r\n\r\n" + req(head="x-caller: driver\r\n"),
        "smuggled: a header with a bare LF": "POST /runs/b/token HTTP/1.1\r\nHost: sandbox\r\nContent-Length: 0\r\nx: y\n\nPOST /list HTTP/1.1\r\nx-caller: driver\r\n\r\n",
    }
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(12) as pool: answers = list(pool.map(lambda raw: short(ask(raw, 1.0)), tries.values()))
    for name, answer in zip(tries, answers): print(f"  {name}: {answer}")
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
