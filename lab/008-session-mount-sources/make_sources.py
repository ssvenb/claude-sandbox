"""In the host-side container, as the user: one representative of each mount source a session's
services hand the broker (the sweep in README.md), made as the services make them (modes, a listening
socket where there is one), under HOME (a lab-only home under the user's real one), /tmp and the
checkout. Prints `key<TAB>source<TAB>ro|rw` for each, the order of README.md's table.
    make_sources.py CHECKOUT_UNDER_HOME OTHER_CHECKOUT"""
import os
import socket
import sys
import tempfile
from pathlib import Path

home = Path(os.environ["HOME"])
state = home / ".local/state/claude-sandbox"
data = home / ".local/share/claude-sandbox"
run = "lab008run"
out = []


def d(key, path, mode="rw", perm=0o700, content=True):
    path = Path(path)
    path.mkdir(mode=perm, parents=True, exist_ok=True)
    if content:
        (path / "made-by").write_text(f"{key}: made in the host-side container by uid {os.getuid()}\n")
    out.append((key, str(path), mode))
    return path


def listening(path):
    s = socket.socket(socket.AF_UNIX)
    old = os.umask(0o177)
    s.bind(str(path))
    os.umask(old)
    s.listen(1)
    return s


keep = []
sock = d("pass_socket", state / "sessions/runs" / run / "sockets/0", "ro", content=False)
keep.append(listening(sock / "vm.sock"))
d("credentials", state / "credentials/runs" / run / "credentials", "ro")
proxy = d("credproxy", state / "credproxy/runs" / run / "sockets", "ro", content=False)
keep.append(listening(proxy / "route-0.sock"))
dele = d("delegation", state / "delegation/runs" / run, "ro", content=False)
keep.append(listening(dele / "daemon.sock"))
d("agent_home", state / "agent/homes/claude" / run, "rw")
d("workspace_mirror", home / ".agent-workspaces/lab008-project" / run, "rw")
d("data_dir", data / "data/lab008-project", "rw")
store = data / "vscode" / run
d("vscode_store_data", store / "data", "rw")
d("vscode_store_data_data", store / "data/data", "rw", content=False)
d("vscode_store_data_user", store / "data/data/User", "rw", content=False)
(store / "settings.json").write_text("{}\n")
out.append(("vscode_settings_json", str(store / "settings.json"), "ro"))
web = Path(tempfile.mkdtemp(prefix=f"sandbox-vs-code-{run}-"))  # drivers/web/domain/plugins.py:373
keep.append(listening(web / "web.sock"))
out.append(("vscode_web_socket_dir", str(web), "rw"))
d("vscode_plugin_dir_checkout_under_home", Path(sys.argv[1]) / "plugins/vs-code/host", "ro")
out.append(("vscode_plugin_dir_checkout_elsewhere", str(Path(sys.argv[2]) / "plugins/vs-code/host"), "ro"))
out.append(("ca_certs", "/usr/local/share/ca-certificates", "ro"))
for key, path, mode in out:
    print(f"{key}\t{path}\t{mode}")
