"""Acceptance tests of what the services do with a setting or an authentication that another service keeps (REQUIREMENTS.md: USR-04, USR-05, USR-09, CRED-12, CPX-09), step 6.2 of stage 6: each asks the
stack's executor for it, is told by it of each save, and goes by nothing it derived from what was there before. The services and the executor are the real ones, in a HOME of the test's; what changes is
entered as a driver enters it (entered.py). The polling service's part is in its test_polling_service.py, a login's in the credential proxy's own tests."""
import json
import os
import time

import pytest

from acceptance import entered
from acceptance.checkout import stood_in
from acceptance.credproxy import Upstream, open_run, request, served
from acceptance.services import CREDPROXY, SANDBOX, Daemon, Processes, UsersExecutor, ask, holds, stand_in_docker, state_dir, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN = "0a1b2c-1a2b3c4d"
KEYS = {"title": "keys", "scope": "project", "priority": 50, "settings": [], "authTypes": {
    "api-key": {"required": ["key"], "optional": [], "secrets": ["key"]},
    "oauth2-client": {"required": ["tokenUrl", "clientId", "clientSecret"], "optional": ["audience"], "secrets": ["clientSecret"]}}}
# A provider of tokens of its own type, each another, which may be used again for half an hour (CRED-12).
VAULT = """
import os

def register(api):
    api.provide_token("vault-token", mint, answers=("repo",))

def mint(request):
    log = os.path.join(os.environ["HOME"], "minted")
    with open(log, "a") as f:
        f.write("x")
    return {"token": f"of-{request.env.get('VAULT_AUTH')}-{os.path.getsize(log)}", "reuse": 1800}
"""
VAULTS = {"title": "vault", "scope": "project", "priority": 50, "authTypes": {"vault-key": {"required": ["key"], "optional": [], "secrets": ["key"]}},
          "settings": [{"key": "auth", "env": "VAULT_AUTH", "type": "auth", "auth": "vault-key", "label": "Vault", "fills": {"key": "VAULT_KEY"}}]}
SYSTEM = {"groups": ["g"], "agents": {}}


class World:
    """`.save(…)` some of what is entered, by the names of an export's form (entered.py), the rest as it is; `.executor`, `.credentials`, `.sandbox`, `.credproxy`."""

    def __init__(self, home, root, docker: dict):
        self.home, self.env = home, {"PATH": os.environ["PATH"], "HOME": str(home)}
        self.sandbox = Daemon(home, {**self.env, **docker}, name=SANDBOX[1], folder=SANDBOX[0], root=root).start()
        self.credentials = Daemon(home, self.env, root=root).start()
        self.credproxy = Daemon(home, self.env, name=CREDPROXY[1], folder=CREDPROXY[0], root=root).start()
        self.executor = UsersExecutor(home, self.env, root=root).start()

    def save(self, **what) -> None:
        for name, value in what.items():
            if name == "authentications":
                entered.ok(entered.authentications(self.home, save="auth", value=value), "USR-19")
            else:
                entered.ok(entered.settings(self.home, save=name.replace("__", ":"), value=value), "USR-19")

    def stop(self) -> None:
        for one in (self.executor, self.credproxy, self.credentials, self.sandbox):
            one.stop()


@pytest.fixture
def world(home, tmp_path):
    copy = stood_in(tmp_path / "checkout")
    copy.plugin("keys", KEYS, "def register(api):\n    pass\n")
    copy.plugin("vault", VAULTS, VAULT)
    with stand_in_docker() as docker:
        w = World(home, copy.root, docker)
        yield w
        w.stop()


# --- the credentials service: a token of a project's view -----------------------------------------------------------------------

def minting(world) -> None:
    world.save(authentications={"v1": {"type": "vault-key", "key": "one"}, "v2": {"type": "vault-key", "key": "two"}, "unnamed": {"type": "vault-key", "key": "three"}}, system=SYSTEM,
               project__p={"group": "g", "plugins": {"vault": {"enabled": True, "auth": "v1"}}})


def token_of(world, within: float = 30) -> str:
    said = until(lambda: (got := ask(world.home, "token", {"type": "vault-token", "project": "p"}, "plugin:keys", "credentials")) and "ok" in got and got, within, 0.5)
    assert said, f"CRED-12: {ask(world.home, 'token', {'type': 'vault-token', 'project': 'p'}, 'plugin:keys', 'credentials')}"
    return said["ok"]["token"]


@pytest.mark.parametrize("what", ["the project", "its group", "this machine", "the authentication it names", "the same once more"])
def test_USR_05_CRED_12_a_token_is_used_again_until_something_it_was_minted_by_is_saved(world, what):
    """USR-04, USR-05, CRED-12: a token of a project's view, which may be used again for half an hour, is the same for each request; once the project, its group's settings, this machine's or the authentication the project
    names is saved, a request that comes 2 s later has another. One that is saved again with what it held counts too."""
    minting(world)
    before = token_of(world)
    assert token_of(world) == before, "CRED-12: not used again though nothing changed"
    if what == "the project":
        world.save(project__p={"group": "g", "plugins": {"vault": {"enabled": True, "auth": "v2"}}})
    elif what == "its group":
        world.save(group__g={"branchPrefix": "x"})
    elif what == "this machine":
        world.save(system={**SYSTEM, "groups": ["g", "h"]})
    elif what == "the authentication it names":
        entries = entered.ok(entered.authentications(world.home, read="auth"))["config"]
        world.save(authentications={**entries, "v1": {"type": "vault-key", "key": "another"}})
    else:
        world.save(project__p={"group": "g", "plugins": {"vault": {"enabled": True, "auth": "v1"}}})
    time.sleep(2)
    after = token_of(world)
    assert after != before, f"USR-05: a token of before {what} was saved is used again"
    assert what != "the project" or after.startswith("of-v2-")
    assert token_of(world) == after


def test_USR_09_what_was_saved_while_no_executor_told_of_it_counts_once_one_is_back(world):
    """USR-09: with the stack's executor away the token there is is used on; meanwhile the project becomes another; once an executor is there again a request has another token."""
    minting(world)
    before = token_of(world)
    port = entered.store(world.home, "sandbox")
    kept = port.ask("record.get", {"collection": "settings", "key": ["project/p"]})
    assert kept, "CFG-29: the sandbox service keeps no project in its collection `settings`"
    world.executor.stop()
    world.sandbox.stop()
    assert token_of(world) == before, "USR-09: with no executor connected the token there is is not used"
    port.ask("record.put", {"collection": "settings", "key": ["project/p"], "value": {**kept["value"], "plugins": {"vault": {"enabled": True, "auth": "v2"}}}})
    world.sandbox.start()
    world.executor.start()
    assert until(lambda: token_of(world).startswith("of-v2-"), 30, 1), f"USR-09: {token_of(world)}"


def test_USR_04_a_token_of_a_project_that_was_removed_is_answered_to_nobody(world):
    """USR-04, USR-05: the project is removed: a request 2 s later has no token of it."""
    minting(world)
    token_of(world)
    entered.ok(entered.settings(world.home, remove="project:p"))
    time.sleep(2)
    said = ask(world.home, "token", {"type": "vault-token", "project": "p"}, "plugin:keys", "credentials")
    assert "ok" not in said or not said["ok"].get("token"), f"USR-05: {said}"


# --- the credential proxy: a route's entry -----------------------------------------------------------------------------------------

@pytest.fixture
def upstream():
    u = Upstream(b"{}")
    yield u
    u.close()


class Routed:
    """A run open on the credential proxy whose route `api` names the entry `k`; in the run's environment a settings directory whose auth.json has another key
    for it than is entered: what the run's plan had. `.ask()` a request over the route: its status, and the key it reached the upstream with."""

    def __init__(self, world, upstream, tmp):
        self.upstream = upstream
        (tmp / "plan").mkdir()
        (tmp / "plan/auth.json").write_text(json.dumps({"k": {"type": "api-key", "key": "the-plans-key"}}))
        env = {**world.env, "SANDBOX_SETTINGS_DIR": str(tmp / "plan")}
        open_run(world.home, RUN, env, entries=["k"])
        self.door = served(world.home, f"plugin:keys@{RUN}", "a-set", [{"name": "api", "port": 18080, "upstream": upstream.url, "containers": "sandbox",
                                                                              "auth": {"credential": "k"}}], env)["api"]

    def ask(self):
        before = len(self.upstream.seen)
        got = request(self.door, "GET", "/v1", timeout=60)
        seen = self.upstream.seen[before:]
        return got.status, seen[0]["headers"].get("authorization", "").removeprefix("Bearer ") if seen else None, got.body.decode()


def test_USR_04_a_route_goes_with_the_entry_as_it_is_kept_now_and_never_the_plans(world, upstream, tmp_path):
    """USR-04: a route's credential is the entry as the credentials service keeps it then, not that of the run's plan, which was made as the run started; saved anew, it goes with the very next request, each time.
    The entry gone: 502, nothing relayed."""
    world.save(authentications={"k": {"type": "api-key", "key": "key-0"}})
    route = Routed(world, upstream, tmp_path)
    for n in range(4):
        world.save(authentications={"k": {"type": "api-key", "key": f"key-{n}"}})
        status, key, _ = route.ask()
        assert (status, key) == (200, f"key-{n}"), f"USR-05: request {n} went with {key} ({status})"
    world.save(authentications={})
    assert route.ask()[:2] == (502, None), "USR-05: relayed though the entry is gone"
    world.save(authentications={"k": {"type": "api-key", "key": "back-again"}})
    assert route.ask()[:2] == (200, "back-again")


def test_USR_04_without_the_stacks_executor_a_route_answers_502(world, upstream, tmp_path):
    """USR-04, JOB-06: the stack's executor is not there: the proxy relays nothing: 502; the executor back, the next request goes on."""
    world.save(authentications={"k": {"type": "api-key", "key": "the-key"}})
    world.executor.stop()
    route = Routed(world, upstream, tmp_path)
    status, key, _ = route.ask()
    assert (status, key) == (502, None), f"USR-04: relayed with {key}, which no executor gave"
    world.executor.start()
    assert until(lambda: route.ask()[:2] == (200, "the-key"), 30, 0.5), "JOB-06: not answered once the executor is there"


def test_USR_04_a_routes_credential_is_in_the_proxys_memory_alone(world, upstream, tmp_path):
    """USR-04: the entry's key, which a request went with, and an oauth2-client's secret: on no command line and in no environment
    of any process, in no file the proxy keeps, in nothing that a service or the executor says, nor in a 502's body."""
    key, secret = (f"secret-{os.urandom(12).hex()}" for _ in range(2))
    client = {"type": "oauth2-client", "tokenUrl": "http://127.0.0.1:9/token", "clientId": "c", "clientSecret": secret}
    with Processes() as seen:
        world.save(authentications={"k": {"type": "api-key", "key": key}})
        route = Routed(world, upstream, tmp_path)
        assert until(lambda: route.ask()[:2] == (200, key), 30, 0.5), f"{route.ask()}"
        world.save(authentications={"k": client})
        status, went, body = route.ask()
        assert (status, went) == (502, None), "relayed though no token can be had"
    kept = [p for p in state_dir(world.home, CREDPROXY[1]).rglob("*") if p.is_file()]
    everywhere = "\n".join([*seen.lines, *seen.environs, *(one.said() for one in (world.credproxy, world.credentials, world.sandbox, world.executor)), body, *(p.read_text(errors="replace") for p in kept)])
    for what, held in (("key", key), ("client's secret", secret)):
        assert not holds(everywhere, held), f"USR-04: an entry's {what} is on a command line, in an environment, a file, a log or an answer"
