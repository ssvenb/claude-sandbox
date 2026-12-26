#!/usr/bin/env python3
"""`docker` for a test whose runs start processes of their plugins (SBX-38): tests/stubs/fake_docker.py, but that the start of such a container runs its program, as a process of this machine. plugin_containers.py puts it in the
stand-in's place and says what a test has of it.

The process has what the container would have, by what was asked of Docker and nothing else: the program, `/opt/venv/bin/python` this Python and `/opt/claude-sandbox/` the checkout that the sandbox service runs from; the environment asked for over the image's, for which this
program's own stands in; the services at the addresses they have here; SANDBOX_HANDED the directory of the secret that is mounted at /run/claude-sandbox, where its programs look before that path (as delegation_service.py's); and an address of its own, one of 127.0.0.0/8, on which
alone it listens where it listens on every address (names.py)."""
import fcntl
import json
import os
import random
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STUBS = HERE.parent / "stubs"
NAME = re.compile(r"/claude-sandbox-plugin-.+")
THE_SERVICES = ("SANDBOX_SERVICE_TOKEN", "CLAUDE_SANDBOX_LOG", "INVOCATION_ID", "JOURNAL_STREAM")
IMAGES_PYTHON, IMAGES_CODE = "/opt/venv/bin/python", "/opt/claude-sandbox/"
CODE = re.compile(r"(.*/)src/(?:services|interfaces)/.*")
AT = "/run/claude-sandbox"


def process(body: dict, address: str) -> tuple[list, dict]:
    argv = [*(body.get("Entrypoint") or []), *(body.get("Cmd") or [])]
    code = next((m[1] for m in map(CODE.fullmatch, argv) if m), IMAGES_CODE)
    argv = [sys.executable if word == IMAGES_PYTHON else code + word[len(IMAGES_CODE):] if word.startswith(IMAGES_CODE) else word for word in argv]
    base, asked = dict(os.environ), dict(e.split("=", 1) for e in body.get("Env") or [])
    env = {k: v for k, v in base.items() if k not in THE_SERVICES} | asked
    env["PATH"] = os.pathsep.join(filter(None, [os.path.dirname(sys.executable), asked.get("PATH"), base.get("PATH")]))
    env["CLAUDE_SANDBOX_SERVICES"] = base.get("CLAUDE_SANDBOX_SERVICES", "")
    env["SANDBOX_HANDED"] = handed(body)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(HERE / "names"), asked.get("PYTHONPATH")]))
    env["FAKE_CONTAINER_ADDRESS"] = address
    return ["/bin/sh", "-c", 'cd / && exec "$@"', "sh", *argv], env


def handed(body: dict) -> str:
    return next((source for source, target, _ in (b.rsplit(":", 2) for b in body["HostConfig"].get("Binds") or []) if target == AT), "/nowhere")


def main(argv: list) -> int:
    here = Path(os.environ["FAKE_DOCKER"])
    found = None
    if argv[:1] == ["start"] and "--attach" not in argv:
        with open(here / "containers.lock", "w") as lock:  # as fake_docker.py's changing()
            fcntl.flock(lock, fcntl.LOCK_EX)
            file = here / "containers.json"
            containers = json.loads(file.read_text()) if file.exists() else []
            found = next((c for c in containers if argv[-1] in (c["Id"], c["Name"].lstrip("/")) and NAME.fullmatch(c["Name"])), None)
            if found is not None:
                networks = json.loads((here / "networks.json").read_text()) if (here / "networks.json").exists() else {}
                on = {found["create"]["HostConfig"].get("NetworkMode"), *(n["Name"] for n in networks.values() if found["Id"] in n["Containers"] or found["Name"].lstrip("/") in n["Containers"])} - {None, "none"}
                address = "127.%d.%d.%d" % (random.randint(1, 254), random.randint(0, 254), random.randint(1, 254))
                found["NetworkSettings"]["Networks"] = {n: {"IPAddress": address} for n in sorted(on)}
                found["State"] = {"Status": "running", "Running": True, "StartedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
                new = file.with_name(f"containers.json.{os.getpid()}.tmp")
                new.write_text(json.dumps(containers))
                new.replace(file)
    if found is None:
        os.execv(sys.executable, [sys.executable, str(STUBS / "fake_docker.py"), *argv])
    with open(here / "calls.jsonl", "a") as f:
        f.write(json.dumps(argv) + "\n")
    sys.path.insert(0, str(STUBS))
    import fake_engine
    ran, env = process(found["create"], address)
    with open(here / "plugin-containers.jsonl", "a") as f:  # what plugin_containers.py tells a test of, also once it is gone
        f.write(json.dumps({"id": found["Id"], "name": found["Name"].lstrip("/"), "body": found["create"], "address": address}) + "\n")
    fake_engine.ask(os.environ["DOCKER_HOST"], found["Id"], "start", argv=ran, env=env, tty=False)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
