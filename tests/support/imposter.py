"""What listens at a service's address and is not the user's service: whatever it is asked, it sends bytes of the test's."""
import contextlib
import itertools
import socket
import threading
import time

from acceptance.services import address_of

# Answers that are no handshake (SEC-98); each, as the answer to a hello in plain JSON, once failed the client half with something
# else than its Error.
ODD = {"a lone surrogate in its hello": b'{"ok": {"service": "\\ud800"}}\n', "a lone surrogate as its error": b'{"error": {"message": "\\ud800\\u001b[2J"}}\n',
       "nested too deep": b"[" * 200_000 + b"\n", "a number too long": b'{"ok": ' + b"1" * 10_000 + b"}\n",
       "no UTF-8": b"\xff\xfe\n", "an answer cut short": b'{"ok": {"ser', "a TLS record cut short": b"\x16\x03\x03\x01\x00\x02", "a TLS alert": b"\x15\x03\x03\x00\x02\x02\x28"}


class Imposter:
    """At the address of the service `name` of `home`, in its place: each connection's first line is answered with `answer`;
    with none, with the beginning of a TLS record, a byte of it every `every` seconds, for ever. `.met`: the connections it was brought. Used as a context."""

    def __init__(self, home, name: str, answer: bytes | None = None, every: float = 0.05):
        self.address, self.answer, self.every = address_of(home, name), answer, every
        self.met: list = []

    def __enter__(self):
        self.server = socket.create_server(self.address)
        threading.Thread(target=self._accept, daemon=True).start()
        return self

    def __exit__(self, *_):
        with contextlib.suppress(OSError):
            self.server.shutdown(socket.SHUT_RDWR)
        self.server.close()
        for conn in self.met:
            with contextlib.suppress(OSError):
                conn.shutdown(socket.SHUT_RDWR)

    def _accept(self):
        with contextlib.suppress(OSError):
            while True:
                conn, _ = self.server.accept()
                self.met.append(conn)
                threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        with contextlib.suppress(OSError), conn:
            conn.recv(1 << 16)
            for data in [self.answer] if self.answer is not None else itertools.chain([b"\x16\x03\x03\x40\x00"], itertools.repeat(b"\2")):
                conn.sendall(data)
                time.sleep(self.every)
