"""REQUIREMENTS.md › Services › The client half (SVC-47, SVC-48): the service client, layer 4's base
(src/interfaces/service, ARCHITECTURE.md › Layers): where it is, what it loads, and that it offers every op
each service's `hello` lists as a function of its own; and what a client does with a service that is not there, not
the user's, gone or slow (SVC-08, SVC-80, SVC-81, SEC-98, SEC-100). The services are started as their containers start
them, and stood in for (acceptance/services.py)."""
import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from support.harness import REPO

from acceptance.services import AGENT, CREDPROXY, DATA, POLL, SANDBOX, Daemon, data_folder, manifest, prepare

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

CLIENT = REPO / "src/interfaces/service"
SERVICES = [("credentials", "credentials"), (data_folder(), DATA), SANDBOX, AGENT, CREDPROXY, POLL, ("delegation", "delegation")]
LIFECYCLE = {"open_run", "hold_run", "close_run", "forget_run"}  # every service has them; the driver opens no run on one that keeps none (poll)


def modules() -> list[Path]:
    """The service client's Python files, on the host and in the image."""
    assert CLIENT.is_dir(), f"SVC-47: there is no service client of layer 4 at {CLIENT.relative_to(REPO)}"
    found = sorted(p for p in CLIENT.rglob("*.py") if "tests" not in p.parts)
    assert [p for p in found if "host" in p.relative_to(CLIENT).parts], f"SVC-47: no host side in {CLIENT.relative_to(REPO)}"
    return found


def test_SVC_47_the_client_half_is_layer_4s_and_no_longer_layer_3s():
    """SVC-47: the service interface's client half is src/interfaces/service; src/services/interface, layer
    3's base, has its server half and the wire alone."""
    modules()
    left = [p for p in (REPO / "src/services/interface").iterdir() if p.stem == "client" and (p.is_file() or list(p.glob("*.py")))]
    assert not left, f"SVC-47: layer 3 still has a client half: {left}"


def test_SVC_47_the_service_client_uses_pythons_standard_library_alone():
    """SVC-47: each module of the service client, loaded with no site-packages (python -I -S), loads nothing
    but the standard library and the sandbox's own code."""
    probe = ("import importlib.util, json, sys, sysconfig\n"
             "src, path = sys.argv[1:]\n"
             "sys.path.insert(0, src)\n"
             "if '/container/' in path:\n"
             "    spec = importlib.util.spec_from_file_location('probed', path)\n"
             "    spec.loader.exec_module(importlib.util.module_from_spec(spec))\n"
             "else:\n"
             "    name = path[len(src) + 1:-3].replace('/', '.')\n"
             "    importlib.import_module(name[:-9] if name.endswith('.__init__') else name)\n"
             "std = sysconfig.get_paths()['stdlib']\n"
             "print(json.dumps([m.__file__ for m in list(sys.modules.values()) if getattr(m, '__file__', None)\n"
             "                  and not m.__file__.startswith((std, src))]))\n")
    for module in modules():
        done = subprocess.run([sys.executable, "-I", "-S", "-c", "import importlib\n" + probe, str(REPO / "src"), str(module)],
                              capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, f"SVC-47: {module.relative_to(REPO)} does not load by itself:\n{done.stderr[-2000:]}"
        assert json.loads(done.stdout) == [], f"SVC-47: {module.relative_to(REPO)} loads more than the standard library: {done.stdout}"


@pytest.fixture(scope="module")
def ops():
    """{service: its ops as hello lists them}, of every service that declares its unit."""
    home = Path(tempfile.mkdtemp(prefix="sbc-", dir="/tmp"))
    prepare(home, {"PATH": os.environ["PATH"]})
    started = [Daemon(home, name=name, folder=folder).start(wait=False) for folder, name in SERVICES if manifest(folder) is not None]
    found = {}
    try:
        for d in started:
            from acceptance.services import until
            assert until(d.answers, 20, 0.1), f"the {d.name} service did not answer:\n{d.said()}"
            with d.wire() as w:
                found[d.name] = w.call("hello")["ok"]["ops"]
    finally:
        for d in started:
            d.stop()
        shutil.rmtree(home, ignore_errors=True)
    return found


@pytest.mark.parametrize("service", [name for _, name in SERVICES])
def test_SVC_48_each_op_of_a_service_has_a_function_of_the_service_client(service, ops):
    """SVC-48: for each op the service's hello lists for a caller on the host (a session's holder is the
    sandbox service's own code, and none of the client's callers, SVC-47), a function of the op's name in
    the service client, with a parameter for each arg the op requires."""
    functions = {}
    for module in modules():
        for node in ast.walk(ast.parse(module.read_text())):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                a = node.args
                names = [x.arg for x in (*a.posonlyargs, *a.args, *a.kwonlyargs) if x.arg not in ("self", "cls")]
                functions.setdefault(node.name, []).append(99 if a.vararg or a.kwarg else len(names))
    assert service in ops, f"ORC-58, SVC-02: the {service} service declares no unit of its own"
    missing = []
    for op, said in ops[service].items():
        if op in LIFECYCLE | {"hello", "ping"} or said["callers"] in (["container"], ["holder"]):
            continue
        needs = sum(1 for arg in said["args"].values() if arg["required"])
        if not any(n >= needs for n in functions.get(op, [])):
            missing.append(op)
    assert not missing, f"SVC-48: the service client has no function for the {service} service's {', '.join(missing)}"
