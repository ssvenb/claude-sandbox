"""src/services/sandbox/host/signing.py and what of sandbox.py finds and builds its image: an agent's command in a container of its own (SBX-57 to SBX-59, SEC-132), the runtime port stood in
for by processes of this machine: the container's program is a shell, its home a directory. On a real Docker: tests/acceptance/test_stack_sign_in.py."""
import base64
import logging
import os
import subprocess
import threading
import time
import types
from pathlib import Path

import pytest

from orchestration.host import image
from services.interface.wire import Error
from services.sandbox.host import sandbox, signing

ME = str(os.getuid())


class Port:
    """The runtime port: `.images`; a workload is a process here, whose /tmp/claude-sandbox is a directory of the test's; `.asked` each operation, `.built` the args of each build, `.prints` and `.status` a build's."""

    def __init__(self, tmp):
        self.tmp, self.images, self.asked, self.built, self.prints, self.status, self.procs, self.fails = tmp, [], [], [], b"Step 1\n", 0, {}, {}
        self.home = tmp / "home"
        self.home.mkdir()

    def _here(self, text):
        return text.replace(signing.PLACE, str(self.tmp / "place"))

    def __call__(self, op, args, said=None, gone=None, limit=None):
        self.asked.append((op, args))
        if op in self.fails:
            raise self.fails[op]
        if op == "image.list":
            return self.images
        if op == "image.build":
            self.built.append(args)
            said("out", self.prints)
            if not self.status:
                self.images.append(an_image(args["labels"], args["name"]))
            return {"exit": self.status}
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home)}
        if op == "workload.run":
            self.procs[args["name"]] = subprocess.Popen([args["command"], *(self._here(a) for a in args["args"])], env={**env, **args["env"]}, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                        stderr=subprocess.STDOUT, start_new_session=True)
        if op == "workload.attach":
            return Attached(self.procs[args["name"]])
        if op == "workload.exec":
            words = [self._here(w) for w in args["command"]]
            proc = subprocess.Popen(words, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
            if "input" in args:
                proc.stdin.write(args["input"])
            proc.stdin.close()
            while proc.poll() is None:
                if gone():
                    os.killpg(proc.pid, 9)
                time.sleep(0.01)
            return {"exit": proc.returncode, "stdout": proc.stdout.read(), "stderr": proc.stderr.read()}
        if op == "workload.remove":
            if (proc := self.procs.pop(args["name"], None)) is not None and proc.poll() is None:
                os.killpg(proc.pid, 9)
        if op in ("workload.list", "network.list"):
            return []

    def ops(self, op):
        return [a for o, a in list(self.asked) if o == op]


class Attached:
    def __init__(self, proc):
        self.proc = proc

    def __iter__(self):
        while data := os.read(self.proc.stdout.fileno(), 1 << 16):
            yield {"out": data}
        yield {"exit": self.proc.wait()}

    def send(self, what):
        self.proc.stdin.write(what["in"])
        self.proc.stdin.flush()

    def close(self):
        pass


def an_image(labels, *names, created="2026-01-01T00:00:00Z"):
    return {"id": f"sha256:{len(names)}{hash(str(labels) + created) & 0xffffff:x}", "names": list(names), "labels": labels, "created": created}


def of(agent, kind="project", **more):
    return an_image({image.AGENT_LABEL: agent, image.KIND_LABEL: kind, image.NAME_LABEL: "p"}, image.tag(agent, kind, "p"), **more)


@pytest.fixture
def port(tmp_path):
    p = Port(tmp_path)
    yield p
    for proc in p.procs.values():
        if proc.poll() is None:
            os.killpg(proc.pid, 9)


@pytest.fixture
def service(port, monkeypatch):
    monkeypatch.setattr(signing, "AGAIN", 0.01)
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    return signing.Signing(types.SimpleNamespace(_ask=port, stopping=threading.Event(), log=logging.getLogger("test"), contained=types.SimpleNamespace(home=lambda: "h")))


def b64(data):
    return base64.b64encode(data).decode()


def run(service, command, login=None, build=False, env=None, gone=lambda: False, typed=b""):
    its = service.command("mine", command, env or {}, {"path": ".mine/login.json", **({} if login is None else {"data": b64(login)})}, build, gone)
    if typed:
        its.heard({"in": b64(typed)})
    events = [*its.events()]
    return b"".join(base64.b64decode(e["out"]) for e in events if "out" in e).decode(), events


def until(what):
    end = time.monotonic() + 20
    while not (found := what()) and time.monotonic() < end:
        time.sleep(0.01)
    return found


def test_SBX_57_the_command_has_the_login_and_its_input_and_what_it_leaves_comes_back(service, port, tmp_path, monkeypatch):
    port.images = [of("mine")]
    (tmp_path / "ca.pem").write_text("AUTHORITIES")
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "ca.pem"))
    odd = "it's $HOME \"x\""
    said, events = run(service, ["sh", "-c", 'printf "%s|" "$0" "$HTTPS_PROXY"; cat ~/.mine/login.json; read code; echo "[$code]"; echo new >~/.mine/login.json; exit 3', odd],
                       login=b"old", env={"HTTPS_PROXY": "http://u:$p@p"}, typed=b"the-code\n")
    assert said == f"{odd}|http://u:$p@p|old[the-code]\n" and events[-1] == {"exit": 3, "login": b64(b"new\n")}
    [asked] = port.ops("workload.run")
    [network] = port.ops("network.create")
    assert asked["unprivileged"] and asked["reaper"] and asked["host_services"] and asked["user"] == "node" and "mounts" not in asked and "features" not in asked and asked["networks"] == [{"name": network["name"]}] and network["outbound"]
    assert set(asked["env"]) == set(signing.NAMING), "INST-95: a proxy's password in the container's definition"
    assert (tmp_path / "place/authorities.pem").read_text() == "AUTHORITIES"
    assert asked["name"].startswith("claude-sandbox-sign-in-") and not asked["name"].rpartition("-")[2].isdigit()
    lines = str([{k: v for k, v in a.items() if k != "input"} for o, a in port.asked if o.startswith("workload")])
    assert "old" not in lines and b64(b"old") not in lines and "it's" not in lines, "SEC-132: on a command line or in a definition"
    assert until(lambda: port.ops("workload.remove") and port.ops("network.remove")) and until(lambda: not service.mine)


def test_SEC_132_a_sign_in_that_leaves_no_login_says_so_and_one_is_handed_none(service, port):
    port.images = [of("mine")]
    said, events = run(service, ["sh", "-c", "ls -A ~"])
    assert said == "" and events[-1] == {"exit": 0}


def test_SBX_57_it_is_removed_once_who_asked_is_gone(service, port):
    port.images = [of("mine")]
    gone = threading.Event()
    its = service.command("mine", ["sh", "-c", "echo there; sleep 60"], {}, {"path": "x"}, False, gone.is_set)
    events = its.events()
    assert "out" in next(events)
    gone.set()
    assert [*events] == [] and until(lambda: port.ops("network.remove"))


def test_SBX_57_what_a_daemon_before_left_is_removed_and_nothing_of_this_ones(service, port, monkeypatch):
    service.mine = {"claude-sandbox-sign-in-s1"}
    removed = []
    port.fails["workload.list"] = Error("failed", "Docker is not there yet")
    answers = {"workload.list": [{"name": "claude-sandbox-sign-in-s1"}, {"name": "claude-sandbox-sign-in-s2"}], "network.list": [{"name": "sign-in-s2"}, {"name": "sign-in-s3"}]}

    def ask(op, args):
        if op in port.fails:
            raise port.fails.pop(op)
        if op in answers:
            assert args == {"labels": {signing.LABEL: "h"}}
            return answers[op]
        removed.append((op, args["name"]))
    monkeypatch.setattr(service.service, "_ask", ask)
    service.sweep()
    assert sorted(removed) == [(f"{what}.remove", f"{front}sign-in-s{n}") for what, front in (("network", ""), ("workload", "claude-sandbox-")) for n in (2, 3)]


@pytest.mark.parametrize("command, env, login", [([], {}, {"path": "x"}), (["a\0"], {}, {"path": "x"}), (["a"], {"PATH": "/x"}, {"path": "x"}), (["a"], {"HTTP_PROXY": 1}, {"path": "x"}), (["a"], {}, {}),
                                                 *((["a"], {}, {"path": p}) for p in ("/etc/x", "../x", "a/../../x", "a//b", ".", "")), (["a"], {}, {"path": "x", "data": "no base64!"})])
def test_what_is_no_command_of_an_agents_is_refused_and_nothing_made(service, port, command, env, login):
    port.images = [of("mine")]
    with pytest.raises(Error) as e:
        service.command("mine", command, env, login, True, lambda: False)
    assert e.value.kind == "bad_request" and "no base64" not in e.value.message and port.asked == []


def test_SBX_59_a_check_without_an_image_fails_at_once(service, port):
    port.images = [of("other"), an_image({image.AGENT_LABEL: "mine"}, "claude-agent:mine")]
    with pytest.raises(Error, match="no image of the agent mine") as e:
        service.command("mine", ["x"], {}, {"path": "x"}, False, lambda: False)
    assert e.value.kind == "failed" and port.built == [] and port.ops("workload.run") == []


def test_SBX_58_a_first_sign_in_builds_the_image_with_no_plugin_and_says_what_that_prints(service, port):
    said, events = run(service, ["echo", "hi"], build=True)
    assert events[0] == {"build": b64(b"Step 1\n")} and said == "hi\n"
    [built] = port.built
    assert built["name"] == image.sign_in_tag("mine") and built["newest_bases"] and built["args"]["AGENT"] == "mine"
    enabled, plugins = built["args"]["ENABLED_PLUGINS"], {p.parent.name for p in Path(sandbox.SANDBOX).glob("plugins/*/plugin.json")}
    assert enabled and enabled not in plugins and plugins
    said, events = run(service, ["echo", "hi"], build=True)
    assert len(port.built) == 1 and not [e for e in events if "build" in e]


def test_SBX_58_who_waits_for_another_build_is_told_so_and_that_the_image_is_there_by_an_empty_part(service, port):
    """Regression: with nothing said while another session's image was built, the sign-in's 60 s for its link ran out."""
    its = service.command("mine", ["echo", "hi"], {}, {"path": "x"}, True, lambda: False)
    with sandbox.BUILDING:
        events = its.events()
        assert "Waiting for another" in base64.b64decode(next(events)["build"]).decode() and port.built == []
    built = [e["build"] for e in events if "build" in e]
    assert built == [b64(b"Step 1\n"), ""]


def test_SBX_58_a_build_that_fails_is_answered_with_its_last_20_lines_and_starts_nothing(service, port):
    port.status, port.prints = 1, "".join(f"line {n}\n" for n in range(30)).encode()
    with pytest.raises(Error) as e:
        run(service, ["x"], build=True)
    assert e.value.kind == "failed" and e.value.message.splitlines()[1:] == [f"line {n}" for n in range(10, 30)] and port.ops("workload.run") == []


def test_SBX_57_the_newest_of_a_sessions_images_comes_before_a_sign_ins(port):
    own = an_image({image.AGENT_LABEL: "mine", image.KIND_LABEL: "sign-in"}, image.sign_in_tag("mine"), created="2026-03-01T00:00:00Z")
    old, new, others = of("mine"), of("mine", "group", created="2026-02-01T00:00:00Z"), of("other", created="2026-04-01T00:00:00Z")
    lost = {**of("mine", created="2026-05-01T00:00:00Z"), "names": []}  # the broker makes no container of an image without a name
    port.images = [own, old, others, new, lost]
    assert sandbox.of_agent(port, "mine") == new["id"]
    port.images = [others, own, lost]
    assert sandbox.of_agent(port, "mine") == own["id"]
    port.images = [others, {**own, "labels": {**own["labels"], image.OWNER: "1" + ME}}]
    assert sandbox.of_agent(port, "mine") is None


def test_INST_136_a_sign_ins_image_is_an_old_one_once_a_session_of_the_agent_has_its_own(port):
    own = an_image({image.AGENT_LABEL: "mine", image.KIND_LABEL: "sign-in"}, image.sign_in_tag("mine"))
    other = an_image({image.AGENT_LABEL: "other", image.KIND_LABEL: "sign-in"}, image.sign_in_tag("other"))
    env, known = {"AGENT": "mine", "PROJECT_CONFIG_FILE": "/p/p.json"}, {"projects": ["p"], "groups": [], "projects_dir": "/p"}
    port.images = [own, other]
    sandbox.remove_old(port, env, known, None)
    assert port.ops("image.remove") == []
    port.images = [own, other, of("mine")]
    sandbox.remove_old(port, env, known, None)
    assert port.ops("image.remove") == [{"ids": [own["id"]]}]


def test_SVC_27_the_op_is_an_agents_codes_without_a_run_alone(monkeypatch, tmp_path):
    from services.interface.server import caller_of
    from services.sandbox.host import daemon
    monkeypatch.setenv("HOME", str(tmp_path))
    service = daemon.Sandbox()
    allowed = service.ops["agent_command"].callers
    assert [who for who in ("driver", "plugin:p@0a1b2c", "agent:a@0a1b2c", "executor", "executor@0a1b2c", "holder@s", "agent:a", "plugin:p") if caller_of(who).kind in allowed] == ["agent:a", "plugin:p"]
    with pytest.raises(Error, match="plugin:p may not call agent_command"):
        next(service.agent_command(types.SimpleNamespace(caller=caller_of("plugin:p")), ["x"], {"path": "x"}))
