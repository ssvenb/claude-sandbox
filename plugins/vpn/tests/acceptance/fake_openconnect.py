"""A stand-in for `openconnect`, put on PATH by the vpn plugin's acceptance tests (on the host and in
the container's stages alike), speaking to tests/fake_anyconnect.py over TLS:

  --authenticate   logs in (the username from -u/--user or stdin, the password from stdin), verifying
                   the server's certificate against the trust store (SSL_CERT_FILE) unless --servercert
                   pins it, and prints COOKIE, HOST, CONNECT_URL, FINGERPRINT and RESOLVE as openconnect
                   does; what else the server asks for (a second factor, a group, a client
                   certificate) fails it as openconnect fails a login that needs input it does not have.
  otherwise        connects on a cookie (--cookie-on-stdin, -C/--cookie): a TLS connection to the server,
                   whose certificate must have the --servercert fingerprint where one is given (else be
                   trusted), then CONNECT /CSCOSSLC/tunnel with the cookie. It runs its script (-s/--script,
                   else the stand-in of the stock vpnc-script, FAKE_VPNC_DEFAULT) with reason=pre-init,
                   then reason=connect and openconnect's variables (TUNDEV, INTERNAL_IP4_*, CISCO_SPLIT_INC_*,
                   CISCO_IPV6_SPLIT_INC_*, CISCO_SPLIT_DNS, CISCO_DEF_DOMAIN, VPNGATEWAY), then stays up
                   (in the background with -b), its output going to its log, until SIGINT or SIGTERM (which
                   log the session off on the server, then reason=disconnect) or SIGHUP (no logoff).

Everything it is asked is kept in FAKE_OPENCONNECT_DIR: calls.jsonl (each call's argv, pid, the
names of its environment), stdin.jsonl (each line it read),
events.jsonl (connected, disconnected, ...), pids (the processes still up)."""
from __future__ import annotations

import json
import os
import re
import signal
import socket
import ssl
import subprocess
import sys
import time
import urllib.parse

DIR = os.environ.get("FAKE_OPENCONNECT_DIR", "/tmp")
WITH_ARG = {"-u", "--user", "-C", "--cookie", "-s", "--script", "--servercert", "--protocol", "--authgroup",
            "-g", "--usergroup", "--pid-file", "-i", "--interface", "--useragent", "--os", "--resolve", "--cafile",
            "-c", "--certificate", "-k", "--sslkey", "-U", "--setuid", "--reconnect-timeout", "-m", "--mtu",
            "--base-mtu", "--dtls-ciphers", "--local-hostname", "--version-string", "--form-entry", "-F",
            "--csd-wrapper", "--csd-user", "--token-mode", "--token-secret", "--proxy", "-P", "--server", "-x",
            "--xmlconfig", "--dtls-local-port", "--key-password", "-p", "--force-dpd", "--force-trojan"}
FLAGS = {"--authenticate", "-b", "--background", "--passwd-on-stdin", "--cookie-on-stdin", "--non-inter", "-q",
         "--quiet", "-v", "--verbose", "--no-dtls", "--dump-http-traffic", "-l", "--syslog", "--disable-ipv6",
         "--no-proxy", "-S", "--script-tun", "--no-xmlpost", "--allow-insecure-crypto", "--timestamp",
         "--no-http-keepalive", "--no-passwd", "--no-external-auth", "-h", "--help", "-V", "--version"}


def record(name: str, entry: dict) -> None:
    with open(os.path.join(DIR, name), "a") as f:
        f.write(json.dumps(entry) + "\n")


def die(*lines: str, code: int = 1):
    for line in lines:
        print(line, file=sys.stderr, flush=True)
    sys.exit(code)


def parse(argv: list[str]):
    opts: dict[str, list[str]] = {}
    positional = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--":
            positional += argv[i + 1:]
            break
        name, eq, value = a.partition("=") if a.startswith("--") else (a, "", "")
        if not eq and a.startswith("-") and not a.startswith("--") and len(a) > 2 and a[:2] in WITH_ARG:
            name, value, eq = a[:2], a[2:], "="  # -uNAME
        if name in WITH_ARG:
            if not eq:
                i += 1
                if i >= len(argv):
                    die(f"openconnect: option '{name}' requires an argument")
                value = argv[i]
            opts.setdefault(name, []).append(value)
        elif name in FLAGS:
            opts.setdefault(name, []).append("")
        elif a.startswith("-"):
            die(f"openconnect: unrecognized option '{a}'")
        else:
            positional.append(a)
        i += 1
    return opts, positional


def get(opts, *names):
    for n in names:
        if n in opts:
            return opts[n][-1]
    return None


def target(opts, positional):
    server = get(opts, "--server") or (positional[0] if positional else None)
    if not server:
        die("No server specified")
    url = urllib.parse.urlsplit(server if "://" in server else "https://" + server)
    if url.scheme != "https":
        die(f"Unsupported URL scheme in '{server}'")
    return url.hostname, url.port or 443, url.path or "/"


def tls(host: str, port: int, opts) -> ssl.SSLSocket:
    """A TLS connection to the server: its certificate pinned by --servercert where given, else
    verified against the trust store."""
    pins = opts.get("--servercert", [])
    try:
        raw = socket.create_connection((host, port), timeout=10)
    except OSError as e:
        die(f"Failed to connect to {host}:{port}: {e.strerror or e}", f"Failed to open HTTPS connection to {host}")
    if pins:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    else:
        context = ssl.create_default_context(cafile=get(opts, "--cafile"))
    try:
        sock = context.wrap_socket(raw, server_hostname=host)
    except ssl.SSLError as e:
        die(f"Server certificate verify failed: {e.reason or e}",
            f"Certificate from VPN server \"{host}\" failed verification.",
            "Reason: signer not found", "To trust this server in future, perhaps add this to your command line:",
            "SSL connection failure", f"Failed to open HTTPS connection to {host}")
    if pins:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from fake_anyconnect import fingerprint_matches
        der = sock.getpeercert(binary_form=True)
        if not any(fingerprint_matches(p, der) for p in pins):
            die(f"Server SSL certificate didn't match: {pins}", f"Certificate from VPN server \"{host}\" failed verification.",
                "SSL connection failure", f"Failed to open HTTPS connection to {host}")
    return sock


def http(sock: ssl.SSLSocket, host, method: str, path: str, body: str = "", cookie: str | None = None):
    lines = [f"{method} {path} HTTP/1.1", f"Host: {host}", "User-Agent: Open AnyConnect VPN Agent v9.12",
             "X-Transcend-Version: 1", "X-Aggregate-Auth: 1", f"Content-Length: {len(body.encode())}"]
    if cookie:
        lines.append(f"Cookie: webvpn={cookie}")
    if body:
        lines.append("Content-Type: application/x-www-form-urlencoded")
    sock.sendall(("\r\n".join(lines) + "\r\n\r\n" + body).encode())
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(65536)
        if not chunk:
            break
        data += chunk
    head, _, rest = data.partition(b"\r\n\r\n")
    status_line, *header_lines = head.decode(errors="replace").split("\r\n")
    status = int(status_line.split()[1]) if len(status_line.split()) > 1 else 0
    headers = [tuple(h.split(": ", 1)) for h in header_lines if ": " in h]
    length = int(next((v for k, v in headers if k.lower() == "content-length"), "0"))
    while len(rest) < length:
        chunk = sock.recv(65536)
        if not chunk:
            break
        rest += chunk
    return status, headers, rest.decode(errors="replace")


def authenticate(opts, positional, stdin_lines):
    host, port, path = target(opts, positional)
    protocol = get(opts, "--protocol")
    if protocol not in (None, "anyconnect"):
        die(f"Protocol '{protocol}' does not answer at {host}")
    user = get(opts, "-u", "--user")
    lines = stdin_lines
    if user is None:
        user = None if "--non-inter" in opts else lines.line()
        if user is None:
            die("Username:", "User input required in non-interactive mode")
    password = lines.line()
    if password is None:
        die("Password:", "User input required in non-interactive mode" if "--non-inter" in opts else "fgets (stdin): end of file",
            "Failed to obtain WebVPN cookie")
    sock = tls(host, port, opts)
    print(f"Connected to {host}:{port}", file=sys.stderr, flush=True)
    group = get(opts, "--authgroup", "-g", "--usergroup")
    fields = {"username": user, "password": password}
    if group:
        fields["group_list"] = group
    while True:
        body = ('<?xml version="1.0" encoding="UTF-8"?><config-auth client="vpn" type="auth-reply"><auth>'
                + "".join(f"<{k}>{v}</{k}>" for k, v in fields.items()) + "</auth></config-auth>")
        status, headers, answer = http(sock, host, "POST", path, body)
        if "<client-cert-request" in answer:
            die("Server requested SSL client certificate; none was configured", "Failed to obtain WebVPN cookie")
        token = re.search(r"<session-token>([^<]+)</session-token>", answer)
        if token:
            break
        if "<error>" in answer:
            message = re.search(r"<error>([^<]*)</error>", answer).group(1)
            die(message, "Failed to complete authentication")
        select = re.search(r'<select name="([^"]+)" label="([^"]*)">(.*?)</select>', answer)
        if select:
            options = re.findall(r"<option>([^<]*)</option>", select.group(3))
            die(f"{select.group(2)} [{'|'.join(options)}]:", "User input required in non-interactive mode"
                if "--non-inter" in opts else "fgets (stdin): end of file", "Failed to obtain WebVPN cookie")
        extra = re.search(r'<input type="password" name="([^"]+)" label="([^"]*)"', answer)
        if extra and extra.group(1) not in fields:
            message = re.search(r"<message>([^<]*)</message>", answer)
            print(message.group(1) if message else "", file=sys.stderr, flush=True)
            answer_line = None if "--non-inter" in opts else lines.line()
            if answer_line is None:
                die(f"{extra.group(2)}", "User input required in non-interactive mode"
                    if "--non-inter" in opts else "fgets (stdin): end of file", "Failed to obtain WebVPN cookie")
            fields = {extra.group(1): answer_line}
            continue
        die(f"Unexpected {status} result from server", "Failed to obtain WebVPN cookie")
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from fake_anyconnect import fingerprints_of
    pin = fingerprints_of(sock.getpeercert(binary_form=True))["pin-sha256"]
    print(f"COOKIE='{token.group(1)}'")
    print("HOST='127.0.0.1'")
    print(f"CONNECT_URL='https://{host}:{port}{path}'")
    print(f"FINGERPRINT='{pin}'")
    print(f"RESOLVE='{host}:127.0.0.1'")
    sys.stdout.flush()


def vpnc_env(headers, tundev: str, gateway: str) -> dict:
    import ipaddress
    env = {"TUNDEV": tundev, "VPNGATEWAY": gateway, "VPNPID": str(os.getpid()), "LOG_LEVEL": "1"}
    one = lambda name: next((v for k, v in headers if k.lower() == name.lower()), None)  # noqa: E731
    every = lambda name: [v for k, v in headers if k.lower() == name.lower()]  # noqa: E731
    env["INTERNAL_IP4_ADDRESS"] = one("X-CSTP-Address") or ""
    env["INTERNAL_IP4_NETMASK"] = one("X-CSTP-Netmask") or ""
    env["INTERNAL_IP4_MTU"] = one("X-CSTP-MTU") or "1399"
    env["INTERNAL_IP4_DNS"] = " ".join(every("X-CSTP-DNS"))
    env["CISCO_DEF_DOMAIN"] = one("X-CSTP-Default-Domain") or ""
    inc = every("X-CSTP-Split-Include")
    if inc:
        env["CISCO_SPLIT_INC"] = str(len(inc))
        for i, net in enumerate(inc):
            n = ipaddress.ip_network(net.replace("/", "/", 1), strict=False)
            env.update({f"CISCO_SPLIT_INC_{i}_ADDR": str(n.network_address), f"CISCO_SPLIT_INC_{i}_MASK": str(n.netmask),
                        f"CISCO_SPLIT_INC_{i}_MASKLEN": str(n.prefixlen), f"CISCO_SPLIT_INC_{i}_PROTOCOL": "0",
                        f"CISCO_SPLIT_INC_{i}_SPORT": "0", f"CISCO_SPLIT_INC_{i}_DPORT": "0"})
    inc6 = every("X-CSTP-Split-Include-IP6")
    if inc6:
        env["CISCO_IPV6_SPLIT_INC"] = str(len(inc6))
        for i, net in enumerate(inc6):
            n = ipaddress.ip_network(net, strict=False)
            env.update({f"CISCO_IPV6_SPLIT_INC_{i}_ADDR": str(n.network_address),
                        f"CISCO_IPV6_SPLIT_INC_{i}_MASKLEN": str(n.prefixlen)})
    dns = every("X-CSTP-Split-DNS")
    if dns:
        env["CISCO_SPLIT_DNS"] = ",".join(dns)
    return env


def run_script(script: str, env: dict, reason: str) -> None:
    done = subprocess.run(["sh", "-c", script], env={**os.environ, **env, "reason": reason},
                          capture_output=True, text=True)
    record("events.jsonl", {"event": "script", "reason": reason, "script": script, "code": done.returncode,
                            "out": done.stdout, "err": done.stderr, "pid": os.getpid()})


def connect(opts, positional, stdin_lines):
    host, port, path = target(opts, positional)
    protocol = get(opts, "--protocol")
    if protocol not in (None, "anyconnect"):
        die(f"Protocol '{protocol}' does not answer at {host}")
    cookie = get(opts, "-C", "--cookie")
    if "--cookie-on-stdin" in opts:
        cookie = stdin_lines.line()
    if not cookie:
        die("No cookie: a login is needed", "Failed to obtain WebVPN cookie")
    cookie = cookie.strip().removeprefix("webvpn=")
    sock = tls(host, port, opts)
    status, headers, _ = http(sock, f"{host}:{port}", "CONNECT", "/CSCOSSLC/tunnel", cookie=cookie)
    sock.close()
    if status != 200:
        record("events.jsonl", {"event": "refused", "status": status, "pid": os.getpid()})
        die(f"Got inappropriate HTTP CONNECT response: HTTP/1.1 {status}", "Creating SSL connection failed",
            "Cookie is no longer valid, ending session")
    tundev = get(opts, "-i", "--interface") or "tun0"
    script = get(opts, "-s", "--script") or os.environ.get("FAKE_VPNC_DEFAULT", "/usr/share/vpnc-scripts/vpnc-script")
    env = vpnc_env(headers, tundev, "127.0.0.1")
    run_script(script, env, "pre-init")
    run_script(script, env, "connect")
    record("events.jsonl", {"event": "connected", "cookie": cookie, "tundev": tundev, "pid": os.getpid()})
    print(f"Connected as {env['INTERNAL_IP4_ADDRESS']}, using SSL, with DTLS disabled", file=sys.stderr, flush=True)
    pidfile = get(opts, "--pid-file")

    def noted(pid: int) -> None:
        if pidfile:
            with open(pidfile, "w") as f:
                f.write(f"{pid}\n")
        with open(os.path.join(DIR, "pids"), "a") as f:
            f.write(f"{pid}\n")
    if "-b" in opts or "--background" in opts:
        if child := os.fork():
            noted(child)  # by the one that ends, as openconnect's: there once it has, for whoever started it
            os._exit(0)
        os.setsid()
    else:
        noted(os.getpid())
    log = os.open(os.path.join(DIR, "openconnect.log"), os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.dup2(log, 1)
    os.dup2(log, 2)

    def stop(signum, frame):
        logoff = signum in (signal.SIGINT, signal.SIGTERM)
        if logoff:
            try:
                s = tls(host, port, opts)
                body = ('<?xml version="1.0"?><config-auth client="vpn" type="logout">'
                        f"<session-token>{cookie}</session-token></config-auth>")
                http(s, host, "POST", path, body, cookie=cookie)
                s.close()
            except BaseException:  # noqa: BLE001 - a logoff that failed is the server's to show
                pass
        run_script(script, env, "disconnect")
        record("events.jsonl", {"event": "disconnected", "signal": signal.Signals(signum).name, "logoff": logoff,
                                "pid": os.getpid()})
        os._exit(0)
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, stop)
    deadline = time.time() + 300
    while time.time() < deadline:
        time.sleep(0.2)
    os._exit(0)


class Stdin:
    """Lines of stdin, read one at a time as openconnect reads them (never to its end), each kept."""

    def __init__(self, allowed: bool):
        self.allowed = allowed

    def line(self):
        if not self.allowed:
            return None
        text = sys.stdin.readline()
        if not text:
            return None
        record("stdin.jsonl", {"pid": os.getpid(), "line": text.rstrip("\n")})
        return text.rstrip("\n")


def main(argv):
    opts, positional = parse(argv)
    if "--version" in opts or "-V" in opts:
        print("OpenConnect version v9.12-fake")
        return
    if "--help" in opts or "-h" in opts:
        print("Usage:  openconnect [options] <server>")
        return
    record("calls.jsonl", {"argv": argv, "pid": os.getpid(), "cwd": os.getcwd(),
                           "env": sorted(os.environ)})
    if "--authenticate" in opts:
        authenticate(opts, positional, Stdin("--non-inter" not in opts or "--passwd-on-stdin" in opts))
    else:
        connect(opts, positional, Stdin("--cookie-on-stdin" in opts))


if __name__ == "__main__":
    main(sys.argv[1:])
