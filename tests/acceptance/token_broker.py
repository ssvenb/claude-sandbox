"""What run.sh finds of the Docker broker in a test that runs it outside the stack (acceptance/services.py): the socket of the stack's operations, which gives the driver's token (SECURITY.md: SEC-125; the operation as stack_host.py's real one has it: `stack.token` {} → {"result": <the token>}).

    TokenBroker(home)     started: `.env` what the environment of a run.sh that is to find it has (CLAUDE_SANDBOX_STACK, as stack_stub.py pins it), `.asked` each request it had, in their order,
                          `.kept` what a `stack.export` is answered with, `.takes` what a `stack.import` is, once either is set: {"result": …} or {"error": …} (entered.py: an export's FILE);
                          `.says` what it answers in place of the token of HOME's service key, where a test sets it: a dict, or None: it hangs up; `.deaf()`, `.close()`"""
from __future__ import annotations

import contextlib
import json
import socket
import tempfile
import threading
from pathlib import Path

from acceptance.services import driver_token

HOMES = object()


class TokenBroker:
    def __init__(self, home):
        self.home, self.asked, self.says, self.kept, self.takes = home, [], HOMES, None, None
        self.folder = Path(tempfile.mkdtemp(prefix="tkb-", dir="/tmp"))
        self.path = self.folder / "stack.sock"
        self.env = {"CLAUDE_SANDBOX_STACK": str(self.path)}
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(str(self.path))
        self.server.listen(16)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn) -> None:
        with conn, conn.makefile("rb") as f:
            try:
                asked = json.loads(f.readline() or b"null")
                self.asked.append(asked)
                said, op = self.says, asked.get("op") if isinstance(asked, dict) else None
                if said is HOMES and op in ("stack.export", "stack.import") and (its := self.kept if op == "stack.export" else self.takes) is not None:
                    said = its
                elif said is HOMES:
                    given = asked == {"v": 1, "op": "stack.token", "args": {}}
                    said = {"result": driver_token(self.home)} if given else {"error": f"refused: {asked}", "refused": True}
                if said is not None:
                    conn.sendall(json.dumps(said).encode() + b"\n")
            except (OSError, ValueError):
                return

    def deaf(self) -> None:
        """Nobody listens at the socket any more, whose file is there still."""
        with contextlib.suppress(OSError):
            self.server.shutdown(socket.SHUT_RDWR)  # else the thread that accepts would take one more
        self.server.close()

    def close(self) -> None:
        self.deaf()
        self.path.unlink(missing_ok=True)
        self.folder.rmdir()
