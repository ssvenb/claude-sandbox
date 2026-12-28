"""The credential proxy for the e2e fixture: the service's own daemon in the sandbox's container, beside whom it serves, with a run open on it whose
route `api` leads to echo.py; the key it adds, which the stack's executor would read of the user's authentications, is said here. Once it serves,
what the sandbox service hands the agent's container is in place (SBX-36, UPX-03): the token and which port is which route."""
import os
import pwd
import socket
import sys
import threading
from pathlib import Path

sys.path.insert(0, "/opt/e2e/src")
from interfaces.service.host.credproxy import CredentialProxy as Client  # noqa: E402
from services.credproxy.host.daemon import CredentialProxy  # noqa: E402
from services.interface import wire  # noqa: E402

RUN = "abc123-e2e"
ENV = {"HOME": "/run/e2e-proxy"}


class Proxy(CredentialProxy):
    def _given(self, run):
        return lambda name: {"entry": {"type": "api-key", "key": "upstream-secret"}, "files": {}, "host_files": {}}


os.umask(0o077)
wire.key_file(ENV).parent.mkdir(parents=True)
wire.key_file(ENV).write_text("ab" * 32)
proxy = Proxy()
proxy.start(ENV)
serving = threading.Thread(target=proxy.serve)
serving.start()

driver = Client(proxy.sign("driver"), ENV)
driver.open_run(RUN, {}, {"entries": ["e2e"]})
held = driver.client.stream("hold_run", run=RUN)
upstream = f"http://{socket.gethostbyname(socket.gethostname())}:9000"  # on loopback it is refused (CPX-10)
Client(proxy.sign(f"plugin:upstream-proxy@{RUN}"), ENV).serve("upstream-proxy", [{"name": "api", "port": 8099, "upstream": upstream, "auth": {"credential": "e2e"}}], {})

node = pwd.getpwnam("node")
for file, text in ((Path(wire.ROUTES, "upstream-proxy/routes"), "8099 api 1\n"), (Path(wire.AT, "token"), proxy.sign(f"container@{RUN}"))):
    os.umask(0o022)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)
    file.chmod(0o600)
    os.chown(file, node.pw_uid, node.pw_gid)
serving.join()
