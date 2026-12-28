"""Where the keys and tokens of the services' stack are to be found, on a host of the test's own (stack_host.py), for test_stack_secrets.py and test_stack_run_sh.py (REQUIREMENTS.md › Services › The services' containers: STK-29; SECURITY.md: SEC-99, SEC-124, SEC-125).

    secrets_of(host, **more)       {"the service key" | "the driver's token" | "the stack's executor's token": the forms in which a text or a file may hold it}, and `more` (what: a text)
    on_the_host(host, secrets)     {file of the host: which of them it holds}, each file looked at by itself; not what lies in Docker's own directory, and of what is mounted nowhere else than where it lies
    of_processes(host, secrets)    {"<pid> <file>": which of them} of the environments and command lines of all processes of the host that are in no container
    in_container(host, name, secrets)   {file: which of them} of what a container has mounted and of its /run, /tmp and home
    named_in(text, secrets)        which of them a text holds"""
from __future__ import annotations

import base64
import json

from acceptance.stack_host import service_key, token

KEY, DRIVER, EXECUTOR = "the service key", "the driver's token", "the stack's executor's token"

SEARCH = r"""
import json, os, stat, sys
needles = {what: [bytes.fromhex(f) for f in forms] for what, forms in json.loads(sys.argv[1]).items()}
root, tops, but = sys.argv[2], json.loads(sys.argv[3]), json.loads(sys.argv[4])
found = {}
def look(path):
    try:
        its = os.lstat(path)
        if not stat.S_ISREG(its.st_mode) or its.st_size > 4 << 20:
            return
        with open(path, "rb") as f:
            holds = f.read()
    except OSError:
        return  # gone meanwhile
    if which := [what for what, forms in needles.items() if any(form in holds for form in forms)]:
        found[path[len(root):]] = which
for top in tops:
    if not os.path.isdir(root + top):
        look(root + top)
    for at, folders, files in os.walk(root + top):
        folders[:] = [d for d in folders if os.path.join(at, d)[len(root):] not in but]
        for name in files:
            look(os.path.join(at, name))
print(json.dumps(found))
"""


def secrets_of(host, **more: str) -> dict:
    key = service_key(host)
    forms = {KEY: [key, key.hex().encode(), base64.b64encode(key).rstrip(b"=")], **{what: [token(host, who).rpartition(".")[2].encode()] for what, who in ((DRIVER, "driver"), (EXECUTOR, "executor"))}}
    return {**forms, **{what: [text.encode()] for what, text in more.items()}}


def _search(host, secrets: dict, root: str, tops: list, but: list) -> dict:
    return json.loads(host.python(SEARCH, json.dumps({what: [f.hex() for f in forms] for what, forms in secrets.items()}), root, json.dumps(tops), json.dumps(but), user="root", timeout=300))


def on_the_host(host, secrets: dict) -> dict:
    return _search(host, secrets, "", ["/etc", "/home", "/opt", "/root", "/run", "/srv", "/tmp", "/usr/local", "/var"], ["/var/lib/docker"])


def of_processes(host, secrets: dict) -> dict:
    pids = json.loads(host.python("import json, os\nown = os.readlink('/proc/1/ns/mnt')\ndef its(pid):\n    try:\n        return os.readlink(f'/proc/{pid}/ns/mnt') == own\n    except OSError:\n        return False\n"
                                  "print(json.dumps([p for p in os.listdir('/proc') if p.isdigit() and int(p) != os.getpid() and its(p)]))", user="root"))
    return _search(host, secrets, "", [f"/proc/{pid}/{file}" for pid in pids for file in ("environ", "cmdline")], [])


def in_container(host, name: str, secrets: dict) -> dict:
    c = json.loads(host.docker("inspect", "--type", "container", name))[0]
    places = sorted({m["Destination"] for m in c["Mounts"] if m["Type"] != "tmpfs"} | {"/run", "/tmp", "/home"})
    return _search(host, secrets, f"/proc/{c['State']['Pid']}/root", places, [])


def named_in(text: str, secrets: dict) -> list[str]:
    return [what for what, forms in secrets.items() if any(form in text.encode() for form in forms)]
