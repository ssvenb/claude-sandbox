"""src/interfaces/service/host/helpers.py and the spec beneath it (src/services/sandbox/host/spec.py): what
a host stage's hooks hand the sandbox with (the pass_ helpers, sibling_pass, the spec's owners), the
runtime and the containers tied to the session, and what runs later (after_host_stages, on_exit)."""
import json
import os
import re

import pytest

from common.host import Die
from interfaces.service.host import helpers as helpers_module
from interfaces.service.host.client import Error
from interfaces.service.host.helpers import Helpers, HookSpec as Spec, Refused, workload


def helpers(env=None, who="Plugin 'demo'", spec=None):
    return Helpers(spec or Spec(), who, {"PATH": os.environ["PATH"], **(env or {})})


def test_pass_helpers_fill_the_sandboxs_spec_with_typed_entries(tmp_path):
    h = helpers({"SET": "value", "EMPTY": ""})
    h.pass_env("SET", "EMPTY", "UNSET")
    h.pass_value("COMPUTED", "a b")
    h.pass_feature("tun")
    h.pass_mount(tmp_path, "/data", "ro")
    h.pass_mount(tmp_path, "/rw")
    h.pass_port(3000)
    h.pass_port(8080, 18080, "0.0.0.0")
    h.pass_build_arg("EXTRA", "x y")
    assert h.spec.entries == ["env:SET=value", "env:COMPUTED=a b", "feature:tun", f"mount:ro:/data:{tmp_path}",
                              f"mount:rw:/rw:{tmp_path}", "port:3000::127.0.0.1", "port:8080:18080:0.0.0.0"]
    assert h.spec.build == ["--build-arg", "EXTRA=x y"]


def test_the_spec_is_a_workloads_fields(tmp_path):
    """The entries as the runtime port takes them (ARCHITECTURE.md), a value with colons, equals signs or
    newlines included."""
    h = helpers()
    h.pass_value("TOKEN", "a:b=c\nd")
    h.pass_feature("sysbox")
    h.pass_mount(tmp_path, "/data", "ro")
    h.pass_port(5173)
    h.pass_port(80, 8080, "0.0.0.0")
    assert workload(h.spec.entries) == {
        "env": {"TOKEN": "a:b=c\nd"}, "features": ["nested_containers"],
        "mounts": [{"source": {"host_path": str(tmp_path)}, "target": "/data", "readonly": True}],
        "ports": [{"port": 5173, "host_ip": "127.0.0.1"}, {"port": 80, "host_ip": "0.0.0.0", "host_port": 8080}]}
    with pytest.raises(Refused, match="not an entry"):
        workload(["volume:x"])


@pytest.mark.parametrize("call, message", [
    (lambda h: h.pass_feature("privileged"), "Plugin 'demo' wants the feature 'privileged': there are tun, net_admin, kvm and sysbox"),
    (lambda h: h.pass_port("80x"), "Plugin 'demo': pass_port takes port numbers"),
    (lambda h: h.pass_port(80, "x"), "Plugin 'demo': pass_port takes port numbers"),
    (lambda h: h.pass_mount(os.environ["HOME"], "/data", "shared"), "Plugin 'demo': pass_mount's mode is ro or rw, not 'shared'"),
    (lambda h: h.pass_mount(os.environ["HOME"], "data"), "'data' is not an absolute path without ':'"),
    (lambda h: h.pass_mount(os.environ["HOME"], "/a:b"), "'/a:b' is not an absolute path without ':'"),
    (lambda h: h.pass_mount("/no/such/path", "/x"), "Plugin 'demo' wants to mount '/no/such/path'"),
    (lambda h: h.pass_value("X", "a\0b"), "Plugin 'demo': a value handed the sandbox holds no NUL"),
    (lambda h: h.after_host_stages("nope"), "Plugin 'demo': after_host_stages takes a function"),
    (lambda h: h.on_exit(None), "Plugin 'demo': on_exit takes a function"),
    (lambda h: h.die("boom"), "Plugin 'demo': boom"),
])
def test_what_a_hook_cannot_hand_the_sandbox_is_refused_naming_it(call, message):
    h = helpers()
    with pytest.raises(Refused) as refused:
        call(h)
    assert message in str(refused.value) and isinstance(refused.value, Die)
    assert h.spec.entries == []


def test_later_hooks_are_kept_in_order_and_run_by_whoever_holds_the_spec():
    """after_host_stages: what it raises stops the run, the caller named; on_exit: said, the others go on."""
    spec, said = Spec(), []
    one, two = helpers(spec=spec, who="Plugin 'one'"), helpers(spec=spec, who="Plugin 'two'")
    one.after_host_stages(lambda: said.append("one"))
    two.after_host_stages(lambda: said.append("two"))
    two.after_host_stages(lambda: [][1])
    spec.afters[0](), spec.afters[1]()
    with pytest.raises(Refused, match="Plugin 'two': list index out of range"):
        spec.afters[2]()
    assert said == ["one", "two"]


def test_a_failing_exit_hook_is_said_naming_its_caller(capsys):
    h = helpers()
    h.on_exit(lambda: 1 / 0)
    h.spec.exits[0]()
    assert "⚠️  demo: its exit hook failed: division by zero" in capsys.readouterr().err


def test_nothing_later_by_default():
    assert (Spec().afters, Spec().exits) == ([], [])


@pytest.mark.parametrize("call, message", [
    (lambda h: h.sibling_pass("echo", "hi"),
     "sibling_pass takes a pass_ helper (pass_env, pass_value, pass_mount, pass_feature, pass_port), not 'echo'"),
    (lambda h: h.sibling_pass("pass_build_arg", "X", "1"), "not 'pass_build_arg'"),
    (lambda h: h.sibling_pass("pass_feature", "bogus"), "wants the feature 'bogus'"),
])
def test_sibling_pass_takes_only_the_pass_helpers(call, message):
    h = helpers()
    with h.spec.own("demo", "Plugin 'demo'"), pytest.raises(Refused, match=re.escape(message)):
        call(h)
    assert h.spec.siblings == [] and h.spec.entries == []


def test_entries_are_their_owners_and_a_sibling_takes_them_by_owner():
    """own / spec_of: whoever runs a hook says whose entries follow; a container beside the sandbox
    takes an owner's, or only what that owner passed through sibling_pass."""
    spec = Spec()
    h = helpers({"VIA_ENV": "e"}, spec=spec)
    h.pass_value("NOBODY", 0)
    with spec.own("one", "Plugin 'one'"):
        h.pass_value("A", 1)
        h.pass_feature("tun")
    with spec.own("two", "Plugin 'two'"):
        assert not spec.staged("two")
        h.pass_value("B", 2)
        h.sibling_pass(h.pass_value, "ONLY_SIBLINGS", 3)
        h.sibling_pass("pass_env", "VIA_ENV")
    h.pass_value("AFTER", 4)
    assert spec.spec_of("one") == ["env:A=1", "feature:tun"]
    assert spec.spec_of("two") == ["env:ONLY_SIBLINGS=3", "env:VIA_ENV=e"]
    assert spec.spec_of("one", "two") == ["env:A=1", "feature:tun", "env:ONLY_SIBLINGS=3", "env:VIA_ENV=e"]
    assert spec.staged("one") and not spec.staged("three")
    assert spec.entries == ["env:NOBODY=0", "env:A=1", "feature:tun", "env:B=2", "env:AFTER=4"]
    with pytest.raises(Refused, match="'nobody' handed the sandbox nothing yet: its stage has not run"):
        spec.spec_of("nobody")


def test_an_owner_that_called_sibling_pass_with_nothing_hands_siblings_nothing():
    spec = Spec()
    h = helpers(spec=spec)
    with spec.own("quiet", "Plugin 'quiet'"):
        h.pass_value("A", 1)
        h.sibling_pass()
    assert spec.spec_of("quiet") == [] and spec.entries == ["env:A=1"]


def test_an_owner_owning_again_starts_afresh():
    spec = Spec()
    h = helpers(spec=spec)
    with spec.own("claude", "Agent 'claude'", siblings=False):
        h.pass_value("HOME", 1)
    with spec.own("claude", "Agent 'claude'", siblings=False):
        h.pass_value("HOST", 2)
    assert spec.spec_of("claude") == ["env:HOST=2"]


def test_an_owner_may_be_kept_from_handing_siblings_anything():
    """An agent's stages: the sandbox service does not know what an agent is, only that this owner
    has no say there."""
    spec = Spec()
    h = helpers(spec=spec, who="Agent 'claude'")
    with spec.own("claude", "Agent 'claude'", siblings=False), pytest.raises(Refused, match="sibling_pass is for a plugin's host stage"):
        h.sibling_pass("pass_value", "X", 1)
    with pytest.raises(Refused, match="sibling_pass is for a plugin's host stage"):  # nor nobody
        h.sibling_pass("pass_value", "X", 1)
    assert spec.siblings == [] and spec.entries == []


def test_the_spec_keeps_what_the_services_keep_of_the_run():
    spec = Spec()
    spec.state.setdefault("x", []).append(1)
    assert spec.state == {"x": [1]} and Spec().state == {}


# --- the run's job's spec: each helper the sandbox service's op too (SBX-03, SBX-08) -----------------

class FakeService:
    """The sandbox service as the job reaches it: each call [identity, op, args]; `refuse` an op's refusal."""

    def __init__(self, calls, identity, refuse=None):
        self.calls, self.identity, self.refuse = calls, identity, refuse or {}

    def __getattr__(self, op):
        def call(*given, **args):
            self.calls.append([self.identity, op, *given, *([args] if args or not given else [])])
            if op in self.refuse:
                raise Error("bad_request", self.refuse[op])
            return "answered" if op in ("runtime", "register_container") else None
        return call


class Hook(Helpers):
    def identity(self):
        return "plugin:demo@r"


def test_a_jobs_helpers_hand_the_sandbox_service_what_they_hand_and_whose_turn_it_is(tmp_path):
    from interfaces.service.host.helpers import RemoteSpec
    calls = []
    spec = RemoteSpec(lambda identity: FakeService(calls, identity or "agent:a@r"))
    h = Hook(spec, "Plugin 'demo'", {"PATH": os.environ["PATH"], "SET": "v"})
    with spec.own("demo", "Plugin 'demo'"):
        h.pass_env("SET", "UNSET")
        h.pass_mount(tmp_path, "/data", "ro")
        h.sibling_pass("pass_value", "S", 1)
        h.pass_build_arg("B", 2)
    assert h.runtime("workload.inspect", {"name": "x"}) == h.register_container({"name": "y"}) == "answered"  # SBX-11, SBX-13
    assert spec.entries == ["env:SET=v", f"mount:ro:/data:{tmp_path}"] and spec.siblings == ["env:S=1"]  # its own copy
    assert calls == [
        ["agent:a@r", "turn", {"owner": "demo", "label": "Plugin 'demo'", "siblings": True}],
        ["plugin:demo@r", "pass_env", {"values": {"SET": "v"}}],
        ["plugin:demo@r", "pass_mount", {"host_path": str(tmp_path), "container_path": "/data", "mode": "ro"}],
        ["plugin:demo@r", "sibling_pass", {"helper": "pass_value", "args": ["S", "1"]}],
        ["plugin:demo@r", "pass_build_arg", {"name": "B", "value": "2"}],
        ["agent:a@r", "turn", {}],
        ["plugin:demo@r", "runtime", "workload.inspect", {"name": "x"}],
        ["plugin:demo@r", "register_container", {"name": "y"}]]


def test_a_refusal_of_the_runtime_keeps_its_kind():
    """RTM-04: runtime() and register_container() raise the service's own error, not a stopped run."""
    spec = Spec()
    h = Hook(spec, "Plugin 'demo'", {})
    with pytest.raises(Refused, match="Plugin 'demo': runtime needs the sandbox service"):
        h.runtime("runtime.info")
    spec.state[helpers_module.SANDBOX] = lambda identity: FakeService([], identity, {"runtime": "no", "register_container": "no"})
    for call in (lambda: h.runtime("runtime.info"), lambda: h.register_container({})):
        with pytest.raises(Error) as raised:
            call()
        assert (raised.value.kind, raised.value.message) == ("bad_request", "no")


def test_what_the_sandbox_service_refuses_stops_the_run_with_its_message():
    from interfaces.service.host.helpers import RemoteSpec
    spec = RemoteSpec(lambda identity: FakeService([], identity, {"pass_value": "Plugin 'demo': no"}))
    with pytest.raises(Refused, match="Plugin 'demo': no"):
        Hook(spec, "Plugin 'demo'", {}).pass_value("X", "1")


def test_a_spec_is_taken_back_as_it_was_left(tmp_path):
    """SVC-37: what a restarted daemon takes a run's spec back from."""
    spec = Spec()
    h = helpers(spec=spec)
    with spec.own("one", "Plugin 'one'"):
        h.pass_value("A", "1")
        h.sibling_pass("pass_value", "B", "2")
    spec.begin("two", "Plugin 'two'", False)
    h.pass_build_arg("C", "3")
    again = Spec.load(json.loads(json.dumps(spec.dump())))
    assert (again.entries, again.siblings, again.build) == (spec.entries, spec.siblings, spec.build)
    assert again.owner == spec.owner and again.staged("one") and not again.staged("two")
    assert again.spec_of("one") == ["env:B=2"]
    again.end()
    assert again.staged("two")
