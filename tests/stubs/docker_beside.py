"""The runs' own containers (own_containers.py) beside a stand-in `docker` of a test's own, a script that knows its other containers alone (a page server's, say): support/web.py's
vscode_engine puts this module's command where that script is, at PATH, with the script at PATH.other.

    beside(path)            the command put there, which leaves what is asked of the runs' own containers and of the networks to fake_docker.py, whose directory is PATH.own, and
                            asks the script for all else, as if it were at PATH still; without a script, fake_docker.py for everything. Put again, it takes a script that has been written over it
    created(path, name, body)   a create of one of the runs' own, kept there: its id"""
import json
import os
import subprocess
import sys

import fake_engine
import own_containers

STUBS = os.path.dirname(os.path.abspath(__file__))
MARK = "# docker_beside.py's\n"
COMMAND = """#!{python}
{mark}import os, sys
sys.path.insert(0, {stubs!r})
{place}import docker_beside
docker_beside.main(os.path.realpath(__file__), sys.argv[1:])
"""


def beside(path: str) -> None:
    folder, other = f"{path}.own", f"{path}.other"
    os.makedirs(folder, exist_ok=True)
    try:
        with open(path) as f:
            text = f.read()
        if MARK in text:
            return
        _write(other, text)
    except FileNotFoundError:
        pass
    place = os.environ.get(own_containers.PLACE)
    _write(path, COMMAND.format(python=sys.executable, mark=MARK, stubs=STUBS, place=f"os.environ.setdefault({own_containers.PLACE!r}, {place!r})\n" if place else ""))


def _write(path: str, text: str) -> None:
    """In one step: a service may run it now."""
    with open(f"{path}.new", "w") as f:
        f.write(text)
    os.chmod(f"{path}.new", 0o755)
    os.replace(f"{path}.new", path)


def created(path: str, name: str, body: dict) -> str:
    beside(path)
    return fake_engine.fake_docker_create(f"{path}.own", name, body)


def _own(folder: str) -> set:
    try:
        with open(os.path.join(folder, "containers.json")) as f:
            return {ref for c in json.load(f) for ref in (c["Id"], c["Name"].lstrip("/"))}
    except FileNotFoundError:
        return set()


def main(path: str, args: list) -> None:
    folder, other = f"{path}.own", f"{path}.other"
    own, env = _own(folder), {**os.environ, "FAKE_DOCKER": folder}
    fake, theirs = [sys.executable, os.path.join(STUBS, "fake_docker.py")], [sys.executable, os.path.join(STUBS, "docker_beside.py"), path]
    if not os.path.exists(other) or args[0] == "network" or args[0] != "inspect" and own & set(args):
        os.execve(fake[0], [*fake, *args], env)
    if args[0] == "ps":
        code = subprocess.run([*fake, *args], env=env).returncode
        subprocess.run([*theirs, *args], stderr=subprocess.DEVNULL)  # one that fails, whatever it is asked, has none to tell of
        sys.exit(code)
    elif args[0] == "inspect" and own & set(args):  # some of them, or all
        head, refs = args[:3], args[3:]
        found = json.loads(subprocess.run([*fake, *head, *(r for r in refs if r in own)], env=env, stdout=subprocess.PIPE, check=True).stdout)
        if left := [r for r in refs if r not in own]:
            asked = subprocess.run([*theirs, *head, *left], stdout=subprocess.PIPE)
            if asked.returncode:
                sys.exit(asked.returncode)
            found += json.loads(asked.stdout)
        print(json.dumps(found))
        return
    os.execv(theirs[0], [*theirs, *args])


def _as_the_script(path: str, args: list) -> None:
    with open(f"{path}.other") as f:
        text = f.read()
    if "python" not in text.partition("\n")[0]:
        os.execv("/bin/sh", ["/bin/sh", f"{path}.other", *args])
    sys.argv = [path, *args]
    exec(compile(text, path, "exec"), {"__name__": "__main__", "__file__": path})  # which names its files after itself


if __name__ == "__main__":
    _as_the_script(sys.argv[1], sys.argv[2:])
