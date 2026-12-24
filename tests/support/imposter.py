"""What listens at a service's address and is not the user's service: whatever it is asked, it sends bytes of the test's."""
import contextlib
import itertools
import socket
import threading
import time

from acceptance.services import address_of

# Answers to a hello that are no answer of the wire's: each failed the client half with something else than its Error.
ODD = {"a lone surrogate as its proof": b'{"ok": {"proof": "\\ud800"}}\n', "a lone surrogate as its error": b'{"error": {"message": "\\ud800\\u001b[2J"}}\n',
       "nested too deep": b"[" * 200_000 + b"\n", "a number too long": b'{"ok": ' + b"1" * 10_000 + b"}\n",
       "no UTF-8": b"\xff\xfe\n", "an answer cut short": b'{"ok": {"pro'}


class Imposter:
    """At the address of the service `name` of `home`, in its place: each connection's first line is answered with `answer`;
    with none, with a space every `every` seconds, for ever. `.met`: the connections it was brought. Used as a context."""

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
            for data in [self.answer] if self.answer is not None else itertools.repeat(b" "):
                conn.sendall(data)
                time.sleep(self.every)
