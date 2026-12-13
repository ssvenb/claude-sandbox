"""Acceptance tests: REQUIREMENTS.md › Settings › Sandbox and agent settings, › Agent profiles, › Model
and reasoning effort, › Mounts and ownership, and SECURITY.md › Settings › Sandbox and agent settings
(SET-02..04, 07..12, 35, 36, 43, 44, 48..52, 54, 55, 59, 60, 66..75), through the sandbox's run: the
run process every driver starts (runs.command(): what run.sh, the web UI and the orchestrator run),
with this machine's settings written where they belong (settings.json, groups/<name>.json, roles.json,
the project's file) and `docker` stood in for (tests/stubs/fake_docker.py; image_docker.py beside this
file where images must stay between runs). What the container then does with what it was handed is
the agent's container stage (launch.sh, agent-init.sh) and chat bridge (chat.mjs), run as the boot runs
them. What only the image shows (the agent's uid, SET-36, SET-74) is tests/e2e/acceptance's.

The npm registry is never reached unless a test says so: HTTPS_PROXY points at a port nobody listens
on, or at a proxy of the test's that records what was asked of it.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest
from support.harness import REPO, FakeDocker

from interfaces.driver.host import runs

HERE = Path(__file__).resolve().parent
SHIPPED = sorted(p.parent.name for p in (REPO / "agents").glob("*/agent.json"))
NOWHERE = "http://127.0.0.1:9"  # a proxy nobody listens on: the registry, GitHub's API, unreachable
PLACEHOLDERS = ("ANTHROPIC_BASE_URL", "CLAUDE_CODE_OAUTH_TOKEN", "COPILOT_GITHUB_TOKEN", "COPILOT_API_URL",
                "COPILOT_DEBUG_GITHUB_API_URL")


class Done:
    """What a run did: its exit status, what it said, and what it asked of Docker."""

    def __init__(self, proc, calls, routes):
        self.code, self.out = proc.returncode, proc.stdout + proc.stderr
        self.calls = calls
        self.routes = routes  # the credential proxy's routes while the container ran: {instance: [route]}

    @property
    def creates(self):
        return [c[2] for c in self.calls if c[0] == "create"]

    @property
    def builds(self):
        return [c for c in self.calls if c[0] == "build"]

    @property
    def env(self) -> dict:
        """The container's environment (the last create)."""
        assert self.creates, f"no container was created (exit {self.code}):\n{self.out}"
        return dict(e.split("=", 1) for e in self.creates[-1]["Env"])

    @property
    def binds(self) -> list:
        assert self.creates, f"no container was created (exit {self.code}):\n{self.out}"
        return self.creates[-1]["HostConfig"].get("Binds") or []

    def bind_of(self, target: str):
        """The host path mounted at `target`, or None."""
        found = [b.split(":")[0] for b in self.binds if b.split(":")[1] == target]
        return found[0] if found else None

    @property
    def build_args(self) -> dict:
        """The last build's --build-arg values."""
        assert self.builds, f"nothing was built (exit {self.code}):\n{self.out}"
        build = self.builds[-1]
        return dict(build[i + 1].split("=", 1) for i, a in enumerate(build) if a == "--build-arg")

    def while_running(self, path) -> Path:
        """`path`, a per-run copy on this machine, as it was while the container ran."""
        root, seen = self.state
        return seen / Path(path).relative_to(root)

    def ok(self):
        assert self.code == 0, f"exit {self.code}\n{self.out}"
        return self

    @property
    def refusal(self) -> str:
        """What the run said it refused (its ❌ lines)."""
        return "\n".join(line for line in self.out.splitlines() if "❌" in line)

    def refused(self, *words):
        assert self.code != 0, f"expected a refusal, got exit 0\n{self.out}"
        assert not self.creates, f"refused, yet a container was created:\n{self.out}"
        for word in words:
            assert word in self.refusal, f"{word!r} not said in the refusal:\n{self.out}"
        return self


class Machine:
    """This machine's settings for the sandbox, written where each belongs before every run: the
    sandbox's (settings.json: its project groups, each agent's login and profiles), each project
    group's (groups/<name>.json), the roles' (roles.json), the project's file; and its auth.json."""

    def __init__(self, sb, short_tmp):
        self.sb = sb
        sb.docker()
        sb.env.update(TMPDIR=str(short_tmp), HTTPS_PROXY=NOWHERE, https_proxy=NOWHERE, NO_PROXY="", no_proxy="")
        auth = sb.tmp / "auth.json"
        auth.write_text(json.dumps({"tok": {"type": "claude-token", "token": "claude-secret-one"},
                                    "tok2": {"type": "claude-token", "token": "claude-secret-two"},
                                    "ctok": {"type": "copilot-token", "token": "copilot-secret-one"},
                                    "dkey": {"type": "api-key", "key": "deepseek-secret-one"}}))
        auth.chmod(0o600)
        sb.env["SANDBOX_AUTH_FILE"] = str(auth)
        self.settings = {"groups": ["work"], "agents": {
            "claude": {"homeMount": False, "profiles": [{"name": "main", "auth": "tok", "agentVersion": "1.2.3"}]}}}
        self.groups = {"work": {"agentProfile": "main"}}
        self.roles = {}
        self.project = {"group": "work"}
        self.fresh_docker = True

    # --- what the settings say -------------------------------------------------------------------

    def agent(self, name: str) -> dict:
        """This machine's settings of agent `name` (.agents["<name>"]), made where there are none."""
        return self.settings["agents"].setdefault(name, {})

    def profiles(self, agent: str, *profiles) -> None:
        self.agent(agent)["profiles"] = list(profiles)

    def login(self, agent: str = "claude", directory: Path = None) -> Path:
        """Agent's login on this machine: homeMount on, and its config directory (`directory`, else
        the default ~/.claude or ~/.copilot) holding a login and some settings."""
        home = directory or self.sb.home / (".claude" if agent == "claude" else ".copilot")
        home.mkdir(parents=True, exist_ok=True)
        if agent == "claude":
            (home / "settings.json").write_text(json.dumps({"env": {"KEPT": "k", "MY_FLAG": "0"}}))
            (home / ".credentials.json").write_text(json.dumps(
                {"claudeAiOauth": {"accessToken": "login-secret", "refreshToken": "r", "expiresAt": 4102444800000}}))
        else:
            (home / "config.json").write_text(json.dumps({
                "theme": "dark", "lastLoggedInUser": {"host": "https://github.com", "login": "me"},
                "copilotTokens": {"https://github.com:me": "gho_login-secret"}}))
        (home / "marker").write_text(str(home))
        self.agent(agent)["homeMount"] = True
        if directory:
            self.agent(agent)["homeDir"] = str(directory)
        return home

    def write(self) -> None:
        sb = self.sb
        groups = sb.tmp / "groups"
        groups.mkdir(exist_ok=True)
        for old in groups.glob("*.json"):
            old.unlink()
        for name, data in self.groups.items():
            (groups / f"{name}.json").write_text(json.dumps(data))
        for name, data in {"settings": self.settings, "roles": self.roles, "project": self.project}.items():
            (sb.tmp / f"{name}.json").write_text(json.dumps(data))
        sb.env.update(PROJECT_CONFIG_FILE=str(sb.tmp / "project.json"), SANDBOX_SETTINGS_FILE=str(sb.tmp / "settings.json"),
                      SANDBOX_ROLES_FILE=str(sb.tmp / "roles.json"), SANDBOX_GROUPS_DIR=str(groups))

    # --- a run -----------------------------------------------------------------------------------

    def run(self, *args, timeout=90, **env) -> Done:
        """The sandbox's run, as a driver starts it, with these settings."""
        self.write()
        if self.fresh_docker:  # a Docker of no images: every run builds, its build args to see
            self.sb.docker()
        fake = FakeDocker(self.sb.tmp / "fake-docker")
        (fake.dir / "calls.jsonl").unlink(missing_ok=True)
        seen = self.sb.tmp / "routes-seen"
        shutil.rmtree(seen, ignore_errors=True)
        seen.mkdir()
        # While the container runs: the credential proxy's routes, as it was started with them.
        (fake.dir / "on-start").write_text(
            f'for f in "{self.sb.env["TMPDIR"]}"/credential-proxy-*/routes.json; do\n'
            f'  [ -f "$f" ] && cp "$f" "{seen}/$(basename "$(dirname "$f")").json"\ndone\n'
            # and the per-run copies of the agents' config directories, as the container has them
            f'cp -a "{self.sb.home}/.local/state/claude-sandbox" "{seen}/state" 2>/dev/null\ntrue\n')
        proc = subprocess.run([*runs.command(), *args], cwd=self.sb.cwd, env=self.sb._env(env),
                              capture_output=True, text=True, timeout=timeout, check=False)
        routes = {}
        for f in seen.glob("*.json"):
            for route in json.loads(f.read_text()):
                routes.setdefault(route["name"], route)
        done = Done(proc, fake.calls(), routes)
        done.state = (self.sb.home / ".local/state/claude-sandbox", seen / "state")
        return done


@pytest.fixture
def machine(sb, short_tmp):
    yield Machine(sb, short_tmp)
    for pid_file in Path(sb.env["TMPDIR"]).glob("credential-proxy-*/proxy.pid"):
        try:
            os.kill(int(pid_file.read_text()), 9)
        except (OSError, ValueError):
            pass


def auth_of(done: Done, route: str) -> dict:
    """The credentials the credential proxy adds on `route`: {"source": "token", "credential": NAME}
    or {"source": "login", …}."""
    assert route in done.routes, f"no route {route!r} was served: {sorted(done.routes)}\n{done.out}"
    return done.routes[route]["auth"]["options"]


class Registry:
    """An HTTPS proxy of the test's: records each CONNECT it is asked (host:port), then either
    hangs up (`hang` False: the registry unreachable) or never answers (`hang` True)."""

    def __init__(self, hang=False):
        self.asked, self.hang = [], hang
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(16)
        self.url = f"http://127.0.0.1:{self.server.getsockname()[1]}"
        self.held = []
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            data = b""
            conn.settimeout(5)
            try:
                while b"\r\n\r\n" not in data:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    data += chunk
            except OSError:
                pass
            line = data.split(b"\r\n", 1)[0].decode(errors="replace").split()
            if len(line) >= 2:
                self.asked.append((line[0], line[1]))
            if self.hang:
                self.held.append(conn)
            else:
                conn.close()

    def close(self):
        self.server.close()
        for conn in self.held:
            conn.close()


@pytest.fixture
def registry():
    made = []

    def make(hang=False):
        made.append(Registry(hang))
        return made[-1]
    yield make
    for r in made:
        r.close()


# --- SET-02, SET-72: the agent CLI's version ----------------------------------------------------

def test_set02_the_profiles_agent_version_is_the_version_run_and_the_registry_not_asked(machine, registry):
    """SET-02: the run's profile sets agentVersion: the image is built with that version of the agent
    CLI, and the npm registry is not asked."""
    asked = registry()
    done = machine.run(HTTPS_PROXY=asked.url, https_proxy=asked.url).ok()
    assert done.build_args["AGENT_VERSION"] == "1.2.3"
    assert not [a for a in asked.asked if "registry.npmjs.org" in a[1]], asked.asked


def test_set02_without_a_version_the_registry_is_asked_on_every_run(machine, registry):
    """SET-02: no agentVersion in the run's profile: the npm registry is asked for the latest release,
    on each run, not once."""
    machine.profiles("claude", {"name": "main", "auth": "tok"})
    asked = registry()
    for _ in range(2):
        machine.run(HTTPS_PROXY=asked.url, https_proxy=asked.url).ok()
    assert [a for a in asked.asked if a[1] == "registry.npmjs.org:443"] == [("CONNECT", "registry.npmjs.org:443")] * 2, asked.asked


def latest_release(package: str):
    try:
        with urllib.request.urlopen(f"https://registry.npmjs.org/{package}/latest", timeout=10) as r:
            return json.load(r)["version"]
    except Exception:  # noqa: BLE001 — offline: the test cannot tell
        return None


def test_set02_without_a_version_the_latest_release_is_run(machine):
    """SET-02: no agentVersion: the image is built with the release the npm registry names latest."""
    latest = latest_release("@anthropic-ai/claude-code")
    if latest is None:
        pytest.skip("the npm registry cannot be reached from here")
    machine.profiles("claude", {"name": "main", "auth": "tok"})
    proxies = {k: os.environ.get(k) for k in ("HTTPS_PROXY", "https_proxy", "NO_PROXY", "no_proxy")}
    done = machine.run(**proxies).ok()
    assert done.build_args["AGENT_VERSION"] == latest


def test_set72_a_registry_that_does_not_answer_within_10s_leaves_the_version_and_the_run_goes_on(machine, registry):
    """SET-72: no agentVersion, and the registry (behind a proxy that never answers) names no release
    within 10 seconds: the run warns that it could not reach the registry and goes on, the agent CLI
    left as it is (no version asked of the build)."""
    machine.profiles("claude", {"name": "main", "auth": "tok"})
    silent = registry(hang=True)
    start = time.monotonic()
    done = machine.run(HTTPS_PROXY=silent.url, https_proxy=silent.url, timeout=120).ok()
    took = time.monotonic() - start
    assert ("CONNECT", "registry.npmjs.org:443") in silent.asked
    assert "registry" in done.out and "⚠️" in done.out, done.out
    assert done.build_args.get("AGENT_VERSION", "") == "" and done.creates
    assert took < 10 + 20, f"the run waited {took:.0f} s for the registry"


def test_set72_an_unreachable_registry_leaves_the_version_the_sessions_image_has(machine, sb, registry):
    """SET-72: the session's image has a version of the agent CLI (built by an earlier run, pinned to
    9.9.9 then); now the profile pins none and the registry is unreachable: the run leaves the CLI at
    9.9.9: it does not rebuild the image with another version (none: npm's latest) of it."""
    machine.fresh_docker = False  # image_docker.py: the images stay from one run to the next
    sb.stub("docker", f'exec "{sys.executable}" "{HERE / "image_docker.py"}" "$@"\n')
    machine.profiles("claude", {"name": "main", "auth": "tok", "agentVersion": "9.9.9"})
    first = machine.run().ok()
    assert first.build_args["AGENT_VERSION"] == "9.9.9"
    machine.profiles("claude", {"name": "main", "auth": "tok"})
    gone = registry()
    done = machine.run(HTTPS_PROXY=gone.url, https_proxy=gone.url).ok()
    assert done.creates, done.out
    rebuilt = done.builds
    versions = [dict(b[i + 1].split("=", 1) for i, a in enumerate(b) if a == "--build-arg").get("AGENT_VERSION", "")
                for b in rebuilt]
    assert all(v == "9.9.9" for v in versions), \
        f"the image was rebuilt with the agent CLI's version {versions} instead of keeping 9.9.9:\n{done.out}"


# --- SET-03, SET-04, SET-43, SET-70: the claude agent's credentials ----------------------------

@pytest.mark.parametrize("home_mount", [False, True])
def test_set03_a_profiles_auth_is_what_claude_code_runs_with_even_with_the_login_mounted(machine, home_mount):
    """SET-03: the run's profile sets auth: the credential proxy adds that claude-token, whether
    homeMount is off or on (a login on this machine notwithstanding)."""
    if home_mount:
        machine.login("claude")
    done = machine.run().ok()
    assert auth_of(done, "anthropic") == {"source": "token", "credential": "tok"}
    assert done.env["CLAUDE_CODE_OAUTH_TOKEN"] == "proxied-on-the-host"
    assert "claude-secret-one" not in json.dumps(done.calls) and "login-secret" not in json.dumps(done.calls)


def provider_plugin(sb) -> Path:
    """A plugin root: the shipped plugins and `creds`, which brings the agent's credentials
    (agent_auth_provide) and mounts nothing."""
    root = sb.tmp / "plugins"
    root.mkdir(exist_ok=True)
    for p in (REPO / "plugins").iterdir():
        if not (root / p.name).exists():
            (root / p.name).symlink_to(p)
    (root / "creds").mkdir(exist_ok=True)
    (root / "creds/plugin.json").write_text(json.dumps({"name": "creds", "description": "Brings the agent's credentials."}))
    (root / "creds/plugin.py").write_text("def register(api):\n    api.on_start(lambda run: run.agent_auth_provide())\n")
    return root


def test_set03_a_profiles_auth_wins_over_a_plugin_that_brings_the_credentials(machine, sb):
    """SET-03: the run's profile sets auth, and a plugin provides the agent's credentials too: Claude
    Code still runs with the profile's claude-token."""
    root = provider_plugin(sb)
    machine.project["plugins"] = {"creds": {"enabled": True}}
    done = machine.run(PLUGIN_ROOT=str(root)).ok()
    assert auth_of(done, "anthropic") == {"source": "token", "credential": "tok"}


@pytest.mark.parametrize("agent, token, mount", [("claude", "claude-token", "homeMount"),
                                                  ("copilot", "copilot-token", "homeMount")])
@pytest.mark.parametrize("profile", ["none", "without auth"])
def test_set04_set10_no_credentials_at_all_refuse_the_run_saying_what_to_pick(machine, agent, token, mount, profile):
    """SET-04 (claude), SET-10 (copilot): no profile, or one without auth; homeMount off; no plugin
    brings the credentials: the run is refused, saying to pick a claude-token (copilot-token) for the
    profile or to switch homeMount on."""
    machine.settings["agents"] = {agent: {"homeMount": False}}
    machine.groups["work"] = {"agent": agent}
    if profile == "without auth":
        machine.profiles(agent, {"name": "bare", "agentVersion": "1.2.3"})
        machine.groups["work"]["agentProfile"] = "bare"
    done = machine.run().refused(token)
    said = done.refusal.lower()
    assert "profile" in said, f"does not say to pick the {token} for the profile:\n{done.out}"
    assert mount.lower() in said or "mount ~/." in said, f"does not say to switch {mount} on:\n{done.out}"


@pytest.mark.parametrize("profile", ["none", "without auth"])
def test_set43_with_the_login_mounted_and_no_auth_claude_code_runs_on_the_login_through_the_proxy(machine, profile):
    """SET-43 (SECURITY.md): homeMount on, and no profile or one without auth: the credential proxy
    adds the user's login (that of the ~/.claude copied); the container gets a placeholder, and the
    login itself never reaches Docker."""
    home = machine.login("claude")
    if profile == "none":
        machine.settings["agents"]["claude"].pop("profiles")
        machine.groups["work"] = {}
    else:
        machine.profiles("claude", {"name": "main", "agentVersion": "1.2.3"})
    done = machine.run().ok()
    assert auth_of(done, "anthropic") == {"source": "login", "credentials": str(home / ".credentials.json")}
    assert (done.env["ANTHROPIC_BASE_URL"], done.env["CLAUDE_CODE_OAUTH_TOKEN"]) == ("http://127.0.0.1:47920", "proxied-on-the-host")
    assert "login-secret" not in json.dumps(done.calls)


@pytest.mark.parametrize("agent", ["claude", "copilot"])
@pytest.mark.parametrize("profile", ["none", "without auth"])
def test_set70_a_plugin_that_brings_the_credentials_is_left_to_it(machine, sb, agent, profile):
    """SET-70: a plugin provides the agent's credentials, there is no profile or it sets no auth, and
    homeMount is off: the claude (copilot) agent adds none of its own: no credential proxy route of
    its own, no placeholder credentials in the container."""
    root = provider_plugin(sb)
    machine.settings["agents"] = {agent: {"homeMount": False}}
    machine.groups["work"] = {"agent": agent}
    if profile == "without auth":
        machine.profiles(agent, {"name": "bare", "agentVersion": "1.2.3"})
        machine.groups["work"]["agentProfile"] = "bare"
    machine.project["plugins"] = {"creds": {"enabled": True}}
    done = machine.run(PLUGIN_ROOT=str(root)).ok()
    assert done.routes == {}, done.routes
    assert not [k for k in PLACEHOLDERS if k in done.env], done.env
    assert not [b for b in done.binds if "/run/credential-proxy/" in b], done.binds


# --- SET-07, SET-08, SET-11, SET-12, SET-68: the agent's config directory -----------------------

def test_set07_set08_the_login_mounted_is_a_per_run_copy_of_homedir_without_its_credentials(machine, sb):
    """SET-07 (SECURITY.md), SET-08: homeMount on, homeDir a directory of its own: the container gets a
    copy of it as ~/.claude, the run's own (not homeDir itself), without .credentials.json."""
    home = machine.login("claude", sb.tmp / "my-claude")
    done = machine.run().ok()
    copy = done.bind_of("/home/node/.claude")
    assert copy is not None, done.binds
    assert Path(copy) != home and not any(b.split(":")[0] == str(home) for b in done.binds)
    seen = done.while_running(copy)
    assert (seen / "marker").read_text() == str(home), "the copy is not of homeDir"
    assert json.loads((seen / "settings.json").read_text())["env"]["KEPT"] == "k"
    assert not (seen / ".credentials.json").exists(), "the copy holds the credentials"
    # Another run gets a copy of its own.
    assert machine.run().ok().bind_of("/home/node/.claude") != copy


def test_set07_set11_with_homemount_off_no_config_is_mounted(machine, sb):
    """SET-07, SET-11 (SECURITY.md): homeMount false: no ~/.claude (~/.copilot) is mounted, even with one
    on this machine."""
    machine.login("claude")
    machine.agent("claude")["homeMount"] = False
    done = machine.run().ok()
    assert done.bind_of("/home/node/.claude") is None, done.binds
    machine.login("copilot")
    machine.agent("copilot")["homeMount"] = False
    machine.groups["work"] = {"agent": "copilot", "agentProfile": "c"}
    machine.profiles("copilot", {"name": "c", "auth": "ctok", "agentVersion": "1.2.3"})
    done = machine.run().ok()
    assert done.bind_of("/home/node/.copilot") is None, done.binds


def test_set11_set12_the_copilot_login_mounted_is_a_per_run_copy_of_homedir_without_its_login(machine, sb):
    """SET-11 (SECURITY.md), SET-12: homeMount on, homeDir a directory of its own: the container gets a
    copy of it as ~/.copilot, the run's own, whose config.json keeps the settings but not the login's
    tokens."""
    machine.settings["agents"] = {}
    home = machine.login("copilot", sb.tmp / "my-copilot")
    machine.groups["work"] = {"agent": "copilot"}
    done = machine.run().ok()
    copy = done.bind_of("/home/node/.copilot")
    assert copy is not None, done.binds
    assert Path(copy) != home and not any(b.split(":")[0] == str(home) for b in done.binds)
    seen = done.while_running(copy)
    assert (seen / "marker").read_text() == str(home), "the copy is not of homeDir"
    config = json.loads((seen / "config.json").read_text())
    assert config["theme"] == "dark" and "gho_login-secret" not in json.dumps(config)


@pytest.mark.parametrize("agent", ["claude", "copilot"])
@pytest.mark.parametrize("auth", [False, True])
def test_set68_homemount_on_and_homedir_no_directory_refuses_the_run_naming_it(machine, sb, agent, auth):
    """SET-68: homeMount true and homeDir names no directory: the run is refused, naming the
    directory, whether or not the profile sets auth."""
    missing = sb.tmp / "no-such-dir"
    machine.settings["agents"] = {agent: {"homeMount": True, "homeDir": str(missing)}}
    machine.groups["work"] = {"agent": agent}
    if auth:
        machine.profiles(agent, {"name": "p", "auth": "tok" if agent == "claude" else "ctok", "agentVersion": "1.2.3"})
        machine.groups["work"]["agentProfile"] = "p"
    machine.run().refused(str(missing))


# --- SET-09, SET-44: the copilot agent's credentials --------------------------------------------

@pytest.mark.parametrize("home_mount", [False, True])
def test_set09_a_profiles_auth_is_what_copilot_runs_with_even_with_the_login_mounted(machine, home_mount):
    """SET-09: the run's profile sets auth: the credential proxy adds that copilot-token on Copilot's
    routes, whether homeMount is off or on."""
    machine.settings["agents"] = {}
    if home_mount:
        machine.login("copilot")
    else:
        machine.agent("copilot")["homeMount"] = False
    machine.profiles("copilot", {"name": "c", "auth": "ctok", "agentVersion": "1.2.3"})
    machine.groups["work"] = {"agent": "copilot", "agentProfile": "c"}
    done = machine.run().ok()
    assert auth_of(done, "github") == auth_of(done, "copilot-api") == {"source": "token", "credential": "ctok"}
    assert "gho_login-secret" not in json.dumps(done.calls) and "copilot-secret-one" not in json.dumps(done.calls)


def test_set09_a_profiles_auth_wins_over_a_plugin_that_brings_the_credentials(machine, sb):
    """SET-09: the run's profile sets auth, and a plugin provides the agent's credentials too: Copilot
    still runs with the profile's copilot-token."""
    root = provider_plugin(sb)
    machine.settings["agents"] = {"copilot": {"homeMount": False}}
    machine.profiles("copilot", {"name": "c", "auth": "ctok", "agentVersion": "1.2.3"})
    machine.groups["work"] = {"agent": "copilot", "agentProfile": "c"}
    machine.project["plugins"] = {"creds": {"enabled": True}}
    done = machine.run(PLUGIN_ROOT=str(root)).ok()
    assert auth_of(done, "github") == {"source": "token", "credential": "ctok"}


@pytest.mark.parametrize("profile", ["none", "without auth"])
def test_set44_with_the_login_mounted_and_no_auth_copilot_runs_on_the_login_through_the_proxy(machine, profile):
    """SET-44 (SECURITY.md): homeMount on, and no profile or one without auth: the credential proxy adds
    the login of the config.json copied; the container gets a placeholder, never the login."""
    machine.settings["agents"] = {}
    home = machine.login("copilot")
    machine.groups["work"] = {"agent": "copilot"}
    if profile == "without auth":
        machine.profiles("copilot", {"name": "c", "agentVersion": "1.2.3"})
        machine.groups["work"]["agentProfile"] = "c"
    done = machine.run().ok()
    assert auth_of(done, "github") == {"source": "login", "config": str(home / "config.json")}
    assert "gho_login-secret" not in json.dumps(done.calls)
    assert done.env.get("COPILOT_GITHUB_TOKEN") not in (None, "gho_login-secret")


# --- SET-55: the profile's environment variables ------------------------------------------------

def container_stage(sb, env: dict, snippet: str):
    """The agent's container stage `snippet`, sourced as the boot's agent stage does, with the
    container's environment `env` (what the run handed Docker)."""
    handed = {k: v for k, v in env.items() if k not in ("HOME", "PATH")}
    return sb.sh(snippet, **handed)


def test_set55_the_profiles_env_is_what_claude_code_runs_with_over_the_copied_settings(machine, sb):
    """SET-55: the profile's env reaches Claude Code's settings (~/.claude/settings.json's env), over
    the same variables of the copied settings.json, the others of it kept."""
    machine.profiles("claude", {"name": "main", "auth": "tok", "agentVersion": "1.2.3",
                                "env": {"MY_FLAG": "1", "BASH_DEFAULT_TIMEOUT_MS": "60000"}})
    done = machine.run().ok()
    (sb.home / ".claude").mkdir()
    (sb.home / ".claude/settings.json").write_text(json.dumps({"model": "x", "env": {"MY_FLAG": "0", "KEPT": "k"}}))
    container_stage(sb, done.env, "agent_run_stage agent-init").ok()
    settings = json.loads((sb.home / ".claude/settings.json").read_text())
    assert settings["env"] == {"MY_FLAG": "1", "KEPT": "k", "BASH_DEFAULT_TIMEOUT_MS": "60000"}


def test_set55_a_profiles_env_with_a_variable_refused_runs_with_none_of_it(machine):
    """SET-55, SET-56: one variable of the profile's env refused: the run is refused, naming it, and
    no container runs with the rest."""
    machine.profiles("claude", {"name": "main", "auth": "tok", "agentVersion": "1.2.3",
                                "env": {"MY_FLAG": "1", "ANTHROPIC_API_KEY": "sk"}})
    machine.run().refused("ANTHROPIC_API_KEY")


# --- SET-48, SET-69: the group's agent ----------------------------------------------------------

@pytest.mark.parametrize("named, agent", [(None, "claude"), ("claude", "claude"), ("copilot", "copilot")])
@pytest.mark.parametrize("own_run", [False, True])
def test_set48_every_run_of_a_group_runs_the_groups_agent(machine, named, agent, own_run):
    """SET-48: a run of the group, its own run (--group) among them, runs the agent its `agent` names,
    claude by default."""
    machine.settings["agents"] = {"claude": {"homeMount": False}, "copilot": {"homeMount": False}}
    machine.profiles("claude", {"name": "p", "auth": "tok", "agentVersion": "1.2.3"})
    machine.profiles("copilot", {"name": "p", "auth": "ctok", "agentVersion": "1.2.3"})
    machine.groups["work"] = {"agentProfile": "p", **({"agent": named} if named else {})}
    done = machine.run(*(["--group", "work"] if own_run else [])).ok()
    assert done.build_args["AGENT"] == agent and done.env["AGENT"] == agent


@pytest.mark.parametrize("named", ["nope", "Claude"])
def test_set69_an_agent_not_shipped_refuses_the_run_naming_those_shipped(machine, named):
    """SET-69: the run's agent is none of the agents shipped: the run is refused, naming them."""
    machine.groups["work"] = {"agent": named}
    machine.run().refused(*SHIPPED)


# --- SET-49, SET-50, SET-51, SET-52, SET-66: profiles -------------------------------------------

def two_profiles(machine):
    machine.profiles("claude", {"name": "a", "auth": "tok", "agentVersion": "1.0.0"},
                     {"name": "b", "auth": "tok2", "agentVersion": "2.0.0"})


def test_set49_the_groups_agent_profile_is_what_its_runs_start_with(machine):
    """SET-49: the group's agentProfile names the second of the agent's profiles: its runs start with
    it (its auth, its agentVersion), not the first."""
    two_profiles(machine)
    machine.groups["work"] = {"agentProfile": "b"}
    done = machine.run().ok()
    assert done.build_args["AGENT_VERSION"] == "2.0.0"
    assert auth_of(done, "anthropic") == {"source": "token", "credential": "tok2"}


def test_set50_a_group_naming_no_profile_starts_its_runs_on_the_defaults(machine, registry):
    """SET-50: the group sets no agentProfile, the agent has profiles: its runs take none of them:
    the latest version (asked of the registry), this machine's login."""
    two_profiles(machine)
    home = machine.login("claude")
    machine.groups["work"] = {}
    asked = registry()
    done = machine.run(HTTPS_PROXY=asked.url, https_proxy=asked.url).ok()
    assert done.build_args.get("AGENT_VERSION", "") not in ("1.0.0", "2.0.0")
    assert ("CONNECT", "registry.npmjs.org:443") in asked.asked
    assert auth_of(done, "anthropic") == {"source": "login", "credentials": str(home / ".credentials.json")}


def test_set51_a_group_naming_no_profile_of_its_agent_refuses_the_run_naming_its_profiles(machine):
    """SET-51: the group's agentProfile names no profile of its agent (one of another agent's, say):
    the run is refused, naming the agent's profiles."""
    two_profiles(machine)
    machine.profiles("copilot", {"name": "c", "auth": "ctok"})
    machine.groups["work"] = {"agentProfile": "c"}
    done = machine.run().refused("c")
    assert "a" in done.out and "b" in done.out and "a, b" in done.out, done.out


def test_set52_the_login_is_the_agents_the_same_for_every_profile(machine, sb):
    """SET-52: homeMount and homeDir are set once per agent: a run with either profile (neither sets
    auth) takes the same login, from the same homeDir."""
    home = machine.login("claude", sb.tmp / "my-claude")
    machine.profiles("claude", {"name": "a", "agentVersion": "1.0.0"}, {"name": "b", "agentVersion": "2.0.0"})
    seen = []
    for name in ("a", "b"):
        machine.groups["work"] = {"agentProfile": name}
        done = machine.run().ok()
        seen.append(auth_of(done, "anthropic"))
        assert done.bind_of("/home/node/.claude") is not None
    assert seen == [{"source": "login", "credentials": str(home / ".credentials.json")}] * 2


@pytest.mark.parametrize("key", ["homeMount", "homeDir"])
def test_set52_set66_a_profile_holding_the_login_settings_refuses_the_run(machine, key):
    """SET-52, SET-66: a profile holding homeMount or homeDir (the agent's, not a profile's): the run is
    refused, naming the profile and the key."""
    machine.profiles("claude", {"name": "main", "auth": "tok", "agentVersion": "1.2.3",
                                key: True if key == "homeMount" else "/tmp"})
    machine.run().refused("main", key)


@pytest.mark.parametrize("agent, key", [("claude", "bogus"), ("claude", "apiUrl"), ("copilot", "env"),
                                        ("copilot", "apiUrl"), ("deepseek", "env")])
def test_set66_a_profile_holding_a_key_no_profile_of_its_agent_has_refuses_the_run(machine, agent, key):
    """SET-66: the run's profile holds a key other than name, model, effort and its agent's profile
    settings (auth, agentVersion; deepseek's apiUrl; claude's env): the run is refused, naming the
    profile and the key."""
    auth = {"claude": "tok", "copilot": "ctok", "deepseek": "dkey"}[agent]
    machine.settings["agents"] = {agent: {"homeMount": False} if agent != "deepseek" else {}}
    machine.profiles(agent, {"name": "odd", "auth": auth, "agentVersion": "1.2.3",
                             key: {"X": "1"} if key == "env" else "https://example.com" if key == "apiUrl" else "x"})
    machine.groups["work"] = {"agent": agent, "agentProfile": "odd"}
    machine.run().refused("odd", key)


@pytest.mark.parametrize("agent, extra", [("claude", {"env": {"X": "1"}}), ("deepseek", {"apiUrl": "https://example.com"}),
                                          ("claude", {"model": "haiku", "effort": "low"})])
def test_set66_a_profile_holding_only_its_agents_settings_runs(machine, agent, extra):
    """SET-66 (its other side): name, auth, agentVersion, the agent's own (claude's env, deepseek's
    apiUrl), and a model and an effort left in it (SET-62): the run goes on."""
    auth = {"claude": "tok", "deepseek": "dkey"}[agent]
    machine.settings["agents"] = {agent: {"homeMount": False} if agent != "deepseek" else {}}
    machine.profiles(agent, {"name": "fine", "auth": auth, "agentVersion": "1.2.3", **extra})
    machine.groups["work"] = {"agent": agent, "agentProfile": "fine"}
    machine.run().ok()


# --- SET-54, SET-67, SET-73, SET-75: a resumed run ----------------------------------------------

def start_run(machine, run_id="0a1b2c"):
    """A run started (and ended) under `run_id` with the group's agent and profile as set."""
    machine.run("--run-id", run_id).ok()


def test_set54_a_resumed_run_keeps_the_agent_and_profile_it_started_with(machine):
    """SET-54: a run started on copilot with profile c; the group then names claude and its profile b:
    resumed, it runs copilot with c again."""
    machine.settings["agents"] = {"claude": {"homeMount": False}, "copilot": {"homeMount": False}}
    machine.profiles("claude", {"name": "b", "auth": "tok", "agentVersion": "1.0.0"})
    machine.profiles("copilot", {"name": "c", "auth": "ctok", "agentVersion": "3.0.0"})
    machine.groups["work"] = {"agent": "copilot", "agentProfile": "c"}
    start_run(machine)
    machine.groups["work"] = {"agent": "claude", "agentProfile": "b"}
    done = machine.run("--resume", "0a1b2c").ok()
    assert done.env["AGENT"] == "copilot" and done.env["RESUME"] == "1"
    assert done.build_args["AGENT_VERSION"] == "3.0.0"
    assert auth_of(done, "github") == {"source": "token", "credential": "ctok"}


def test_set54_a_run_started_with_no_profile_is_resumed_with_none(machine):
    """SET-54: a run started with no profile (the group named none); the group then names one: resumed,
    it runs with none (the login, not the profile's token)."""
    home = machine.login("claude")
    machine.profiles("claude", {"name": "b", "auth": "tok", "agentVersion": "1.0.0"})
    machine.groups["work"] = {}
    start_run(machine)
    machine.groups["work"] = {"agentProfile": "b"}
    done = machine.run("--resume", "0a1b2c").ok()
    assert auth_of(done, "anthropic") == {"source": "login", "credentials": str(home / ".credentials.json")}
    assert done.build_args.get("AGENT_VERSION", "") != "1.0.0"


def test_set67_a_resumed_run_whose_profile_is_gone_is_refused_naming_it_and_the_agents_profiles(machine):
    """SET-67: a run started with profile a; a is then removed (b, c remain): resumed, the run is
    refused, naming a and the agent's profiles."""
    machine.profiles("claude", {"name": "a", "auth": "tok", "agentVersion": "1.0.0"})
    machine.groups["work"] = {"agentProfile": "a"}
    start_run(machine)
    machine.profiles("claude", {"name": "b", "auth": "tok"}, {"name": "c", "auth": "tok2"})
    machine.groups["work"] = {"agentProfile": "b"}
    machine.run("--resume", "0a1b2c").refused("'a'", "b, c")


def test_set73_a_resumed_run_that_kept_nothing_takes_its_groups_agent_and_profile_now(machine):
    """SET-73: a run resumed that kept no agent and no profile (started before runs kept them: nothing
    of it on this machine): it runs the agent and profile its group names by then."""
    machine.settings["agents"] = {"copilot": {"homeMount": False}}
    machine.profiles("copilot", {"name": "c", "auth": "ctok", "agentVersion": "3.0.0"})
    machine.groups["work"] = {"agent": "copilot", "agentProfile": "c"}
    done = machine.run("--resume", "0a1b2c").ok()
    assert done.env["AGENT"] == "copilot" and done.build_args["AGENT_VERSION"] == "3.0.0"
    assert auth_of(done, "github") == {"source": "token", "credential": "ctok"}


def test_set73_a_resumed_run_that_kept_nothing_is_refused_as_a_new_one_would_be(machine):
    """SET-73 (with SET-51): it kept nothing, and its group names a profile its agent does not have:
    refused as a run that is not resumed would be, naming the agent's profiles."""
    machine.profiles("claude", {"name": "a", "auth": "tok"}, {"name": "b", "auth": "tok2"})
    machine.groups["work"] = {"agentProfile": "gone"}
    machine.run("--resume", "0a1b2c").refused("gone", "a, b")


def role(machine, **settings):
    """The one role, `dev`, setting these for the group (model, effort)."""
    machine.roles = {"dev": {"groupSettings": {"work": settings}}}


def pick(sb, run_id, key, value):
    """What the run's composer picks (WEB-216), as a driver keeps it through the driver interface."""
    from interfaces.driver.host import config
    config.pick(sb._env({}), run_id, key, value)


def test_set75_a_resumed_run_runs_on_the_model_and_effort_it_started_with_whatever_its_role_says_now(machine):
    """SET-75: started on the role's sonnet at high; the role then says haiku at low: resumed from a
    terminal, it runs on sonnet at high."""
    role(machine, model="sonnet", effort="high")
    start_run(machine)
    role(machine, model="haiku", effort="low")
    done = machine.run("--resume", "0a1b2c").ok()
    assert (done.env.get("CLAUDE_MODEL"), done.env.get("CLAUDE_EFFORT")) == ("sonnet", "high")


def test_set75_a_resumed_run_runs_on_what_its_composer_picked_last(machine, sb):
    """SET-75: started on sonnet at high; its composer then picked opus at max; the role says haiku at
    low by then: resumed from a terminal, it runs on opus at max."""
    role(machine, model="sonnet", effort="high")
    start_run(machine)
    pick(sb, "0a1b2c", "model", "opus")
    pick(sb, "0a1b2c", "effort", "max")
    role(machine, model="haiku", effort="low")
    done = machine.run("--resume", "0a1b2c").ok()
    assert (done.env.get("CLAUDE_MODEL"), done.env.get("CLAUDE_EFFORT")) == ("opus", "max")


def test_set75_a_resumed_run_that_kept_no_agent_runs_on_what_its_composer_picked(machine, sb):
    """SET-75 (with SET-73): a run that kept no agent and no profile (started before runs kept them),
    whose composer picked opus at max since; its role says haiku at low: resumed from a terminal, it
    runs on opus at max, as a chat would."""
    role(machine, model="haiku", effort="low")
    pick(sb, "0a1b2c", "model", "opus")
    pick(sb, "0a1b2c", "effort", "max")
    done = machine.run("--resume", "0a1b2c").ok()
    assert (done.env.get("CLAUDE_MODEL"), done.env.get("CLAUDE_EFFORT")) == ("opus", "max")


# --- SET-59, SET-60: a new claude run's effort and model ----------------------------------------

def launched(sb, env: dict) -> list:
    """Claude Code's argv as the container's launch stage starts it, with the container's `env`."""
    out = sb.tmp / "argv"
    sb.stub("fake-agent", f'printf "%s\\0" "$@" >"{out}"\n')
    container_stage(sb, {**env, "AGENT_LAUNCH_CMD": "fake-agent"}, "agent_run_stage launch").ok()
    return out.read_text().split("\0")[:-1]


def flag(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def test_set59_set60_a_new_claude_run_starts_at_the_roles_effort_on_the_roles_model(machine, sb):
    """SET-59, SET-60: the role sets effort high and model sonnet for the group: Claude Code starts at
    high, on sonnet."""
    role(machine, model="sonnet", effort="high")
    done = machine.run().ok()
    argv = launched(sb, done.env)
    assert (flag(argv, "--effort"), flag(argv, "--model")) == ("high", "sonnet")


def test_set59_set60_without_the_roles_a_new_claude_run_starts_at_medium_on_opus(machine, sb):
    """SET-59, SET-60: the role sets neither (or there is no role): Claude Code starts at medium, on
    opus, whatever the user's own Claude settings say."""
    done = machine.run().ok()
    argv = launched(sb, done.env)
    assert (flag(argv, "--effort"), flag(argv, "--model")) == ("medium", "opus")


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
@pytest.mark.parametrize("settings, expected", [({"model": "sonnet", "effort": "high"}, ("high", "sonnet")),
                                                ({}, ("medium", "opus"))])
def test_set59_set60_a_new_claude_chat_starts_at_the_roles_effort_else_medium_on_its_model_else_opus(
        machine, sb, bridge, tmp_path, settings, expected):
    """SET-59, SET-60, behind the chat bridge (--chat): Claude Code is started at the role's effort,
    else medium, on its model, else opus."""
    role(machine, **settings)
    done = machine.run("--chat").ok()
    taken = {k: v for k, v in done.env.items() if k in ("CLAUDE_EFFORT", "CLAUDE_MODEL")}
    work = tmp_path / "bridge"
    work.mkdir()
    b = bridge("claude", work, [], **taken)
    try:
        b.until(lambda e: e["type"] == "ready")
        options = b.calls()[0]["options"]
        assert (options["effort"], options["model"]) == expected
    finally:
        b.proc.kill()


# --- SET-71: the role's model --------------------------------------------------------------------

@pytest.mark.parametrize("model", ["-opus", "opus 4", "a" * 129, "op$us", ""])
def test_set71_a_role_model_not_a_models_name_refuses_the_run_naming_the_setting(machine, model):
    """SET-71: the role's model for the group is not 1 to 128 letters, digits, '.', '_', ':', '/', '[',
    ']' or '-' starting with a letter or a digit: the run is refused, naming the setting."""
    role(machine, model=model)
    machine.run().refused("model")


@pytest.mark.parametrize("model", ["claude-opus-5-5", "opus", "us.anthropic.claude-opus-5-5:0", "claude-opus-5-5[1m]",
                                   "a" * 128, "org/model_1"])
def test_set71_a_role_model_that_is_a_models_name_runs(machine, model):
    """SET-71 (its other side): such a name runs, on that model."""
    role(machine, model=model)
    assert machine.run().ok().env["CLAUDE_MODEL"] == model


# --- SET-35, SET-36: mounts and the agent's user ------------------------------------------------

def bare_agent_root(sb) -> Path:
    """An agent root of the shipped agents and `bare`, an agent whose host side registers nothing."""
    root = sb.tmp / "agents"
    root.mkdir(exist_ok=True)
    for p in (REPO / "agents").iterdir():
        if not (root / p.name).exists():
            (root / p.name).symlink_to(p)
    (root / "bare").mkdir(exist_ok=True)
    (root / "bare/agent.json").write_text(json.dumps({"name": "bare", "title": "Bare", "scope": "project",
                                                      "section": "agents", "git": {"branchPrefix": "bare", "userName": "Bare"}}))
    (root / "bare/agent.py").write_text("def register(api):\n    pass\n")
    return root


def mounting_plugin(sb) -> Path:
    root = sb.tmp / "plugins"
    root.mkdir(exist_ok=True)
    for p in (REPO / "plugins").iterdir():
        if not (root / p.name).exists():
            (root / p.name).symlink_to(p)
    (root / "mounter").mkdir(exist_ok=True)
    (root / "mounter/plugin.json").write_text(json.dumps({"name": "mounter", "description": "Mounts one directory."}))
    (sb.tmp / "mounted").mkdir(exist_ok=True)
    (root / "mounter/plugin.py").write_text(
        f"def register(api):\n    api.on_start(lambda run: run.pass_mount({str(sb.tmp / 'mounted')!r}, '/mnt/mine', 'ro'))\n")
    return root


def test_set35_the_core_adds_no_mounts(machine, sb):
    """SET-35: an agent whose host hooks mount nothing, no plugin: the container has no volume mount at
    all (not the project's checkout, nor the home, nor Docker's socket)."""
    agents = bare_agent_root(sb)
    machine.settings["agents"] = {}
    machine.groups["work"] = {"agent": "bare"}
    done = machine.run(AGENT_ROOT=str(agents)).ok()
    assert done.creates[-1]["HostConfig"].get("Binds") in (None, []), done.creates[-1]["HostConfig"]
    assert not done.creates[-1]["HostConfig"].get("Mounts"), done.creates[-1]["HostConfig"]


def test_set35_mounts_come_only_from_the_hooks_pass_mount(machine, sb):
    """SET-35: that agent, and a plugin whose host hook passes one mount: that mount is the container's
    only one."""
    agents, plugins = bare_agent_root(sb), mounting_plugin(sb)
    machine.settings["agents"] = {}
    machine.groups["work"] = {"agent": "bare"}
    machine.project["plugins"] = {"mounter": {"enabled": True}}
    done = machine.run(AGENT_ROOT=str(agents), PLUGIN_ROOT=str(plugins)).ok()
    assert [b.split(":")[:2] for b in done.binds] == [[str(sb.tmp / "mounted"), "/mnt/mine"]], done.binds


def test_set36_the_agents_user_is_given_the_uid_of_whoever_runs_the_run(machine):
    """SET-36 (the run's part; the image's is tests/e2e/acceptance's): the run, not root's, hands the
    container the uid of whoever runs it, for the agent's user to take."""
    if os.getuid() == 0:
        pytest.skip("run as root: SET-74's case")
    assert machine.run().ok().env["HOST_UID"] == str(os.getuid())
