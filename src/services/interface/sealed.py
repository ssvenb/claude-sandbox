"""The sealed connection at a service's address (ARCHITECTURE.md › The handshake; SEC-97, SEC-98, SEC-102, SEC-104): a
TLS 1.3 handshake with a pre-shared key made of a caller's token, by which each half proves to the other that it holds
that key, and in which everything goes from then on. The token itself never crosses.

    client(sock, service, token, until)      `sock`, connected, sealed as the caller whose token it is
    server(sock, key_of, until)              `sock`, accepted, sealed as a service: (the Sealed, the caller's identity);
                                             `key_of(identity)` is the key's bytes, or None for what is no caller
    Sealed    in the socket's place: sendall, recv, settimeout, shutdown, close, hung_up; end(): it sends no more, and reads on
    Tunnel    one from a tunnel op's answer on (SVC-87): the bytes as they are, both ways

Both raise an OSError (ssl.SSLError and TimeoutError are) where the handshake is not done by `until` (time.monotonic()),
however the other end spends that time; nothing of a request has been sent then. The key of an identity at a service is
wire.key's, so a handshake meant for another service or another caller comes to nothing.

The standard library alone, whose ssl has TLS 1.3 with external pre-shared keys from Python 3.13 on (SVC-86).
"""
from __future__ import annotations

import contextlib
import io
import socket
import ssl
import threading

from . import wire

PIECE = 1 << 18  # bytes sealed and sent at once, of a longer text
AHEAD = 1 << 20  # bytes hung_up() reads ahead of whoever asks for them, at most


class Unsealed(OSError):
    """The other end did not do the handshake: why. `identity`: the one a client named, where it named one."""

    def __init__(self, why: str, identity: str | None = None):
        super().__init__(why)
        self.identity = identity


class Sealed:
    """A connection whose other end holds the key. TLS over memory: one thread may read while another writes, which
    OpenSSL does not allow of one connection: `tls` is used under `lock` alone, which nobody holds while waiting for the
    network, and what is sealed goes out in the order it was sealed (`sending`)."""

    def __init__(self, sock: socket.socket, context: ssl.SSLContext, server_side: bool, until: float):
        self.sock = sock
        self.lock, self.sending, self.reading = threading.Lock(), threading.Lock(), threading.Lock()
        self.into, self.out = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.ahead = bytearray()  # opened, and not asked for yet (hung_up)
        self.over = False  # the other end sends no more...
        self.goodbye = False  # ...and has said so, as TLS does: nobody on the way cut it short (SEC-104)
        self.tls = context.wrap_bio(self.into, self.out, server_side=server_side)
        while True:
            try:
                self.tls.do_handshake()
                break
            except ssl.SSLWantReadError:
                self._flush(until)
                sock.settimeout(wire.left(until))
                data = sock.recv(1 << 16)
                if not data:
                    raise Unsealed("it hung up during the handshake") from None
                self.into.write(data)
            except ssl.SSLError:
                with contextlib.suppress(OSError):
                    self._flush(until)  # TLS's own word on it (an alert)
                raise
        self._flush(until)
        # A pre-shared key was used: nothing else ends a handshake here, but nothing goes on without it either.
        if self.tls.version() != "TLSv1.3" or not self.tls.session_reused:
            raise Unsealed("a handshake without the caller's key")
        sock.settimeout(None)

    def _flush(self, until: float) -> None:
        if data := self.out.read():
            self.sock.settimeout(wire.left(until))
            self.sock.sendall(data)

    # --- in a socket's place ------------------------------------------------------------------------------

    def sendall(self, data) -> None:
        view = memoryview(data)
        with self.sending:
            while view:
                with self.lock:
                    view = view[self.tls.write(view[:PIECE]):]
                    sealed = self.out.read()
                self.sock.sendall(sealed)

    def end(self) -> None:
        """Nothing more is sent, which the other end is told; what that one still sends is there to read."""
        with self.sending:
            with self.lock:
                while data := self._read(1 << 16):  # first: OpenSSL drops what has come and was not read as it looks for the other end's goodbye
                    self.ahead += data
                with contextlib.suppress(ssl.SSLError):  # that goodbye is not there yet
                    self.tls.unwrap()
                sealed = self.out.read()
            self.sock.sendall(sealed)
            self.sock.shutdown(socket.SHUT_WR)

    def recv(self, size: int = 1 << 16) -> bytes:
        """What came, once something did: b"" at the end. What was changed on its way is an OSError, not data."""
        with self.reading:
            while not (data := self._opened(size)) and not self.over:
                self._feed(self.sock.recv(1 << 16))
            return data

    def _feed(self, data: bytes) -> None:
        """What came; b"": the other end sends no more. TLS is not told so: it takes an end without its goodbye (a process
        killed, a socket shut) for a failure of the connection, on which nothing could be sent any more either."""
        with self.lock:
            if data:
                self.into.write(data)
            else:
                self.over = True

    def _opened(self, size: int) -> bytes:
        """What there is to read now, or b"": more has to come, or nothing will (`over`)."""
        with self.lock:
            if not self.ahead:
                return self._read(size)
            data = bytes(self.ahead[:size])
            del self.ahead[:size]
            return data

    def _read(self, size: int) -> bytes:
        """What TLS has to open now; called under `lock`."""
        try:
            data = self.tls.read(size)
        except ssl.SSLWantReadError:
            return b""
        except ssl.SSLZeroReturnError:
            data = b""
        if not data:
            self.over = self.goodbye = True
        return data

    def hung_up(self) -> bool:
        """Whether the other end closed the connection, without waiting; while another thread reads, that one hears of it."""
        if not self.reading.acquire(blocking=False):
            return False
        try:
            while not self.over and len(self.ahead) < AHEAD:
                with self.lock:
                    data = self._read(1 << 16)
                    self.ahead += data
                if not data and not self.over:
                    self._feed(self.sock.recv(1 << 16, socket.MSG_DONTWAIT))
            return self.over
        except BlockingIOError:
            return False
        except OSError:
            return True
        finally:
            self.reading.release()

    def settimeout(self, seconds: float | None) -> None:
        self.sock.settimeout(seconds)

    def shutdown(self, how: int) -> None:
        self.sock.shutdown(how)

    def close(self) -> None:
        self.sock.close()


class _File(io.RawIOBase):
    """What comes over a tunnel, to be read as a file."""

    def __init__(self, tunnel: Tunnel):
        self.recv = tunnel.recv

    def readable(self) -> bool:
        return True

    def readinto(self, into) -> int:
        data = self.recv(len(into))
        into[:len(data)] = data
        return len(data)


class Tunnel:
    """A sealed connection from a tunnel op's answer on, in a socket's place; `lines`: what that answer, or its request, was read with, which may hold
    what came behind it. Its other end is over where it said so (b""), and gone, an OSError, where the connection just stops: what it had to say may be cut."""

    def __init__(self, conn: Sealed, lines: wire.Lines):
        self.conn, self.lines = conn, lines
        self.sendall, self.end, self.close = conn.sendall, conn.end, conn.close

    def recv(self, size: int = 1 << 16) -> bytes:
        data = self.lines.read1(size)
        if not data and not self.conn.goodbye:
            raise ConnectionResetError("the other end went")
        return data

    def makefile(self, mode: str = "rb", buffering: int = -1) -> io.BufferedReader:
        return io.BufferedReader(_File(self))

    def hang_up(self) -> None:
        """Over at once, both ways, from any thread."""
        with contextlib.suppress(OSError):
            self.conn.shutdown(socket.SHUT_RDWR)


def _context(protocol) -> ssl.SSLContext:
    context = ssl.SSLContext(protocol)
    context.minimum_version = context.maximum_version = ssl.TLSVersion.TLSv1_3
    return context


def client(sock: socket.socket, service: str, token: str, until: float) -> Sealed:
    context = _context(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False  # there is no certificate to hold a name...
    context.verify_mode = ssl.CERT_REQUIRED  # ...and one that is offered is refused: no authority is trusted
    identity, key = token.rpartition(".")[0], wire.key(token, service)
    context.set_psk_client_callback(lambda hint: (identity, key))
    return Sealed(sock, context, False, until)


def server(sock: socket.socket, key_of, until: float) -> tuple[Sealed, str]:
    context = _context(ssl.PROTOCOL_TLS_SERVER)
    context.num_tickets = 0  # no session to resume: each connection proves its key
    named, holder = [None], [None]  # the identity asked for last; that identity, where it has a key

    def key(identity):
        found = key_of(identity) if identity else None
        named[0], holder[0] = identity, identity if found else None
        return found or b""
    context.set_psk_server_callback(key)
    try:
        sealed = Sealed(sock, context, True, until)
    except OSError as e:
        raise Unsealed(e.strerror or str(e), named[0]) from None
    if holder[0] is None:
        raise Unsealed("a handshake without a caller's key", named[0])
    return sealed, holder[0]
