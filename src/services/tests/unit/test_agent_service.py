"""src/services/agent: how plugins and the agent reach each other without knowing each other. The
container's half (the briefing, the managed policy, the launch command, who the agent is) is
sourced by `sh`; the host's (the agent's home, credentials a plugin brings) is host/service.py."""
import base64
import concurrent.futures
import io
import json
import os
import subprocess
import tarfile
import types
from pathlib import Path

import pytest
from support.harness import REPO

from acceptance.services import Executor, token
from interfaces.service.host import agent as service
from interfaces.service.host.client import TOKEN_VARIABLE, Error
from interfaces.service.host.helpers import Helpers, HookSpec as Spec
from services.agent.host import daemon
from services.interface.server import jobs

SERVICE = REPO / "src/services/agent/container/agent-service.sh"


def sh(snippet, tmp_path, **env):
    """snippet in a container shell with the service sourced, and nothing else: no briefing open."""
    return subprocess.run(["sh", "-c", f'set -e\n. "{SERVICE}"\n{snippet}'], capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin", "TMPDIR": str(tmp_path), "SANDBOX_LIB": str(REPO / "src"), **env})


# --- the briefing --------------------------------------------------------------------------------

def test_the_briefing_opens_with_what_it_is_given_and_closes_into_the_agents_prompt(tmp_path):
    """The role's briefing first (never run: it is text), then what was added, as $AGENT_PROMPT."""
    done = sh('agent_briefing_open "$ROLE"\nagent_brief "from a plugin" "a second line"\nprintf "piped, " | agent_brief\n'
              'agent_brief <<TEXT\nand a heredoc\nTEXT\nfile=$AGENT_PROMPT_FILE\nagent_briefing_close\n'
              'printf "%s" "$AGENT_PROMPT"; [ ! -e "$file" ] && [ -z "${AGENT_PROMPT_FILE:-}" ] && echo " [closed]"',
              tmp_path, ROLE="## Rules\n\nBe careful. $(not run)")
    assert done.returncode == 0, done.stderr
    assert done.stdout == "## Rules\n\nBe careful. $(not run)\nfrom a plugin\na second line\npiped, and a heredoc [closed]\n"


def test_without_a_role_the_briefing_starts_empty(tmp_path):
    assert sh('agent_briefing_open\ncat "$AGENT_PROMPT_FILE"; agent_briefing_close; echo "[$AGENT_PROMPT]"', tmp_path).stdout == "[]\n"


def test_what_is_said_where_no_briefing_is_open_goes_nowhere(tmp_path):
    """A container with no agent in it (dev-server's demo) runs plugins' stages all the same."""
    done = sh('agent_briefing_is_open && echo open\nagent_brief "lost"\necho "also lost" | agent_brief\n'
              'agent_briefing_open\nagent_briefing_is_open && echo open', tmp_path)
    assert (done.returncode, done.stdout, done.stderr) == (0, "open\n", "")
    assert list(tmp_path.iterdir()) != []  # only the briefing that was opened


# --- the launch command, who the agent is --------------------------------------------------------

def test_a_wrapper_replaces_the_agents_launch_command_for_what_it_starts(tmp_path):
    assert sh('agent_launch_wrap "strace -f agent"\nsh -c \'echo "$AGENT_LAUNCH_CMD"\'', tmp_path).stdout == "strace -f agent\n"


def test_who_the_agent_is_reaches_the_plugins_and_what_they_start(tmp_path):
    done = sh('agent_identity_set name copilot\nagent_identity_set gitName "GitHub Copilot CLI"\nagent_identity_set gitEmail ""\n'
              'echo "$(agent_identity name)|$(agent_identity gitName)|$(agent_identity gitEmail)|$(agent_identity branchPrefix)"\n'
              f'sh -c \'. "{SERVICE}"; agent_identity gitName\'', tmp_path)
    assert done.stdout == "copilot|GitHub Copilot CLI||\nGitHub Copilot CLI"


@pytest.mark.parametrize("call", ['agent_identity_set "x; touch pwned" v', 'agent_identity "x; touch pwned"', "agent_identity_set '' v"])
def test_a_field_that_is_no_name_is_refused_not_evaluated(tmp_path, call):
    done = sh(f"cd {tmp_path}\n{call}", tmp_path)
    assert done.returncode != 0 and "is not a field's name" in done.stderr and not (tmp_path / "pwned").exists()


# --- the managed policy --------------------------------------------------------------------------

def test_the_fragments_are_merged_over_the_base_policy_where_the_agent_reads_it(tmp_path):
    one, two = tmp_path / "one.json", tmp_path / "two.json"
    one.write_text(json.dumps({"hooks": {"Stop": [{"from": "one"}]}, "env": {"A": "1"}}))
    two.write_text(json.dumps({"hooks": {"Stop": [{"from": "two"}]}, "env": {"A": "2"}}))
    target = tmp_path / "etc/agent/managed-settings.json"
    done = sh(f'agent_settings_add "{one}"\nagent_settings_add "{two}"\nagent_settings_write "{target}"\nstat -c %a "{target}"', tmp_path)
    assert done.returncode == 0 and done.stdout == "444\n", done.stderr
    merged = json.loads(target.read_text())
    base = json.loads((REPO / "src/services/agent/container/settings-base.json").read_text())
    assert merged["hooks"]["Stop"] == [{"from": "one"}, {"from": "two"}] and merged["env"]["A"] == "2"
    assert all(merged[k] == v for k, v in base.items() if k not in ("hooks", "env"))


def test_without_fragments_the_policy_is_the_base(tmp_path):
    target = tmp_path / "managed.json"
    assert sh(f'agent_settings_add\nagent_settings_write "{target}"', tmp_path).returncode == 0
    assert json.loads(target.read_text()) == json.loads((REPO / "src/services/agent/container/settings-base.json").read_text())


def test_sourcing_it_twice_keeps_what_was_said(tmp_path):
    """Both interfaces source it: the second time must not empty the fragments handed so far."""
    done = sh(f'agent_settings_add /a.json\n. "{SERVICE}"\necho "[$AGENT_SETTINGS_FRAGMENTS]"', tmp_path)
    assert done.stdout == "[ /a.json]\n"


# --- the host's half -----------------------------------------------------------------------------

@pytest.fixture
def served(env, serve):
    """The agent service's daemon in this process: `served.env`; `served.open(run)` opens a run on it as the driver."""
    d = serve(daemon.Agent())
    d.env = env
    d.open = lambda run: service.AgentService(None, env).open_run(run, {**env, "RUN_ID": run[:6]})
    return d


class Hook(Helpers):
    """A hook's helpers, as `identity` (plugin:<name>@<run>, agent:<name>@<run>)."""

    def __init__(self, identity, env):
        super().__init__(Spec(), "Plugin 'demo'", {**env, TOKEN_VARIABLE: token(env["HOME"], identity)})
        self.who_am_i = identity

    def identity(self):
        return self.who_am_i


RUN, OTHER = "0a1b2c-00000000", "0d1e2f-00000000"


def test_the_agents_home_is_kept_for_a_plugin_of_the_run_to_take(served):
    """AGS-01: what the agent's home stage handed is what a plugin of the run takes, a copy."""
    served.open(RUN)
    agent, plugin = Hook(f"agent:a@{RUN}", served.env), Hook(f"plugin:p@{RUN}", served.env)
    assert service.agent_home_spec(plugin) == []
    service.agent_home_handed(agent, ["volume:rw:/home/node:home/a/0a1b2c", "env:X=a b"])
    taken = service.agent_home_spec(plugin)
    assert taken == ["volume:rw:/home/node:home/a/0a1b2c", "env:X=a b"]
    taken.append("env:PLANTED=1")  # a copy: what a plugin does with it is not the agent's home
    assert service.agent_home_spec(plugin) == ["volume:rw:/home/node:home/a/0a1b2c", "env:X=a b"]
    service.agent_home_handed(agent, [])
    assert service.agent_home_spec(plugin) == []


def test_the_agents_home_is_the_runs_own(served):
    served.open(RUN)
    served.open(OTHER)
    service.agent_home_handed(Hook(f"agent:a@{RUN}", served.env), ["env:X=1"])
    assert service.agent_home_spec(Hook(f"plugin:p@{OTHER}", served.env)) == []


def test_a_plugin_may_bring_the_agents_credentials(served):
    """What an agent's agent.py asks before it demands credentials of its own (AGT-50), within the run (AGS-01)."""
    served.open(RUN)
    served.open(OTHER)
    agent = Hook(f"agent:a@{RUN}", served.env)
    assert not service.agent_auth_provided(agent)
    service.agent_auth_provide(Hook(f"plugin:p@{RUN}", served.env))
    assert service.agent_auth_provided(agent)
    assert not service.agent_auth_provided(Hook(f"agent:a@{OTHER}", served.env))
    assert service.agent_auth_provided(Hook(f"agent:a@{OTHER}", {**served.env, "AGENT_AUTH_PROVIDED": "1"}))  # or the stage's environment says so


def test_a_runs_home_copy_is_made_written_through_no_link_and_forgotten_with_the_run(served, play, tmp_path):
    """AGS-02..AGS-05, AGS-10, over the daemon's ops."""
    from interfaces.service.host.agent import AgentService
    served.open(RUN)
    agent = service.service(Hook(f"agent:a@{RUN}", served.env))
    assert agent.agent_home() == agent.agent_home() == "home/a/0a1b2c"  # a volume of the runtime port
    copy = os.path.join(served.env["HOME"], ".local/state/claude-sandbox/agent/homes/a/0a1b2c")  # where that is (RTM-13)
    assert oct(os.stat(copy).st_mode & 0o777) == "0o700"
    agent.agent_home_put("d/f.txt", "x")
    os.symlink(tmp_path, os.path.join(copy, "out"))  # what a container of the run left
    for path in ("/abs", "a/../../b", "out/f.txt"):
        with pytest.raises(Error) as refused:
            agent.agent_home_put(path, "pwned")
        assert refused.value.kind == "bad_request"
    assert list(tmp_path.iterdir()) == []
    agent.agent_home_put("out", "now a file")  # the link replaced, not written through
    assert open(os.path.join(copy, "out")).read() == "now a file" and list(tmp_path.iterdir()) == []
    agent.agent_home_prune(["d"])
    assert os.listdir(copy) == ["d"]
    AgentService(None, served.env).close_run(RUN)
    assert os.path.isdir(copy)  # kept past the run (AGS-06)
    play("agent", lambda job: [])  # no agent has a forget-run hook
    assert AgentService(None, served.env).forget_run(RUN) == []
    assert not os.path.exists(copy)  # AGS-05


# --- a copy that the user's executor reads (AGS-03) ----------------------------------------------------------------------

def tarred(*members) -> io.BytesIO:
    """A tar of (name, type, what it holds or links to) in that order."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, kind, of in members:
            info = tarfile.TarInfo(name)
            info.type, info.mode, info.mtime = kind, 0o750 if kind == tarfile.DIRTYPE else 0o640, 1_600_000_000
            if kind == tarfile.REGTYPE:
                info.size = len(of)
                tar.addfile(info, io.BytesIO(of))
            else:
                info.linkname = of
                tar.addfile(info)
    out.seek(0)
    return out


@pytest.fixture
def folder(tmp_path):
    """A descriptor of the directory tmp_path/in."""
    (tmp_path / "in").mkdir()
    fd = os.open(tmp_path / "in", os.O_RDONLY)
    yield fd
    os.close(fd)


def test_a_copy_is_unpacked_as_it_was(folder, tmp_path):
    assert daemon.unpack(tarred((".", tarfile.DIRTYPE, ""), ("./d", tarfile.DIRTYPE, ""), ("./d/f", tarfile.REGTYPE, b"x"),
                                      ("./l", tarfile.SYMTYPE, "/etc/passwd")), folder, "copy") is True
    made = tmp_path / "in/copy"
    assert (made / "d/f").read_bytes() == b"x" and os.readlink(made / "l") == "/etc/passwd"
    assert ((made / "d/f").stat().st_mode & 0o777, (made / "d/f").stat().st_mtime, made.stat().st_mode & 0o777) == (0o640, 1_600_000_000, 0o750)
    assert daemon.unpack(tarred((".", tarfile.REGTYPE, b"one")), folder, "file") is False
    assert (tmp_path / "in/file").read_bytes() == b"one" and (tmp_path / "in/file").stat().st_mtime == 1_600_000_000
    assert daemon.unpack(tarred((".", tarfile.SYMTYPE, "gone")), folder, "link") is False and os.readlink(tmp_path / "in/link") == "gone"


@pytest.mark.parametrize("member", [("../out", tarfile.REGTYPE, b"x"), ("/tmp/out", tarfile.REGTYPE, b"x"), ("./a/../../out", tarfile.REGTYPE, b"x"),
                                    ("./to/out", tarfile.REGTYPE, b"x"), ("./hard", tarfile.LNKTYPE, "../../secret")])
def test_nothing_of_a_copy_is_written_outside_it_nor_linked_into_it(folder, tmp_path, member):
    """Whatever the tar holds: a name that leads out, one through a link of the copy, a second name of a file outside."""
    (tmp_path / "secret").write_text("s")
    with pytest.raises(tarfile.TarError):
        daemon.unpack(tarred((".", tarfile.DIRTYPE, ""), ("./to", tarfile.SYMTYPE, str(tmp_path)), member), folder, "copy")
    assert not (tmp_path / "out").exists() and (tmp_path / "secret").stat().st_nlink == 1


@pytest.mark.parametrize("coming", [io.BytesIO(b""), tarred((".", tarfile.FIFOTYPE, ""))])
def test_a_copy_of_nothing_or_of_no_file_is_none(folder, coming):
    with pytest.raises(tarfile.TarError):
        daemon.unpack(coming, folder, "copy")


# --- the agents' commands on this machine, jobs of the user's executor (AGS-11, AGS-12) --------------------------------

def test_AGS_11_an_agents_command_is_a_job_of_the_users_executor_as_that_agent(served, play):
    executor = play("agent", lambda job: {"agent-signed-in": True, "agent-suggest": {"model": ["m"]}, "agent-models": {"m": 1}}[job["kind"]])
    driver = service.AgentService(None, served.env)
    assert driver.signed_in("claude") is True and driver.suggest("claude") == {"model": ["m"]} and driver.models("claude", "work") == {"m": 1}
    assert [(job["kind"], job["args"], set(job["tokens"]), job["timeout"]) for job in executor.started] == [
        ("agent-signed-in", ["claude"], {"agent:claude"}, 60), ("agent-suggest", ["claude"], {"agent:claude"}, 60),
        ("agent-models", ["claude", "work"], {"agent:claude"}, 60)]
    for no_agent in ("../x", "", "A"):
        with pytest.raises(Error, match="there is no agent") as e:
            driver.signed_in(no_agent)
        assert e.value.kind == "not_found"
    assert len(executor.started) == 3


def test_AGS_12_what_failed_of_the_agents_forget_hooks_is_answered_each_agents_named(served, play):
    """The home copy is gone whatever they do (AGS-05); no agents to ask is said too."""
    def answer(job):
        if job["kind"] == "agents":
            return ["claude", "copilot", "../x"]
        if job["args"][0] == "copilot":
            raise SystemExit("the forge is away")
    executor = play("agent", answer)
    driver = service.AgentService(None, served.env)
    assert driver.forget_run(RUN) == ["copilot: the forge is away"]
    assert sorted(job["args"] for job in executor.started if job["kind"] == "agent-forget") == [["claude", "0a1b2c"], ["copilot", "0a1b2c"]]


def test_without_an_executor_a_run_is_forgotten_all_the_same_and_the_hooks_that_did_not_run_are_said(served, monkeypatch):
    monkeypatch.setattr(jobs, "CONNECT", 0.2)
    served.open(RUN)
    copy = service.service(Hook(f"agent:a@{RUN}", served.env)).agent_home()
    [said] = service.AgentService(None, served.env).forget_run(RUN)
    assert "forget-run hooks" in said and "claude-sandbox-user-executor" in said and not Path(copy).exists()


@pytest.fixture
def signing(served):
    """The user's executor, the test's: `.driver`, `.e` the executor, `.link(text)` the next sign-in's job, its link printed."""
    e = Executor(served.home, "agent").ok()

    def link(text):
        job = e.job()
        assert (job["kind"], set(job["tokens"])) == ("agent-sign-in", {"agent:claude"})
        e.tell(job, out=base64.b64encode(json.dumps({"link": text}).encode() + b"\n").decode())
        return job

    def sign_in(agent):
        """The events of the stream (WEB-339)."""
        with service.AgentService(None, served.env).sign_in(agent) as stream:
            return [one["event"] for one in stream if "event" in one]
    pool = concurrent.futures.ThreadPoolExecutor(4)
    yield types.SimpleNamespace(driver=service.AgentService(None, served.env), e=e, link=link, sign_in=sign_in, later=pool.submit)
    e.close()
    pool.shutdown(wait=False)


def test_AGS_11_a_sign_in_answers_its_link_and_waits_for_its_code(signing):
    asked = signing.later(signing.sign_in, "claude")
    job = signing.link("https://x/1")
    assert asked.result(10) == [{"link": "https://x/1"}]
    asked = signing.later(signing.driver.sign_in_code, "claude", " good \n")
    assert signing.e.said() == {"say": {"id": job["id"], "line": "good"}}
    signing.e.tell(job, out=base64.b64encode(b'"its hook failed"\n').decode(), exit=0, last=True)
    assert asked.result(10) == "its hook failed"
    with pytest.raises(Error, match="no sign-in under way") as e:
        signing.driver.sign_in_code("claude", "again")
    assert e.value.kind == "conflict"


def test_WEB_339_what_the_build_of_its_image_prints_comes_before_the_link_as_it_is_printed(signing):
    with signing.driver.sign_in("claude") as stream:
        said = iter(stream)
        next(said)
        job = signing.e.job()
        for text in ("Step 1\n", "Step 2\n"):
            signing.e.tell(job, out=base64.b64encode(json.dumps({"building": text}).encode() + b"\n").decode())
            assert next(said) == {"event": {"building": text}}
        signing.e.tell(job, out=base64.b64encode(b'{"link": "https://x"}\n').decode())
        assert [*said] == [{"event": {"link": "https://x"}}, {"end": True}]


def test_WEB_339_the_time_for_the_link_begins_once_the_image_is_there(signing, monkeypatch):
    """An empty part says that it is built: until then a step may be silent for longer than a program has for its link."""
    from services.agent.host import daemon
    waits, real = [], daemon.Talking.line
    monkeypatch.setattr(daemon.Talking, "line", lambda self, timeout, what, **more: waits.append(timeout) or real(self, timeout, what, **more))
    asked = signing.later(signing.sign_in, "claude")
    job = signing.e.job()
    for said in ({"building": "Step 1"}, {"building": ""}, {"link": "x"}):
        signing.e.tell(job, out=base64.b64encode(json.dumps(said).encode() + b"\n").decode())
    assert asked.result(10) == [{"building": "Step 1"}, {"building": ""}, {"link": "x"}] and waits == [daemon.HOOK, daemon.BUILD, daemon.HOOK]


def test_a_sign_in_whose_asker_went_before_the_link_is_ended(signing):
    stream = signing.driver.sign_in("claude")
    job = signing.e.job()
    stream.close()
    assert signing.e.said() == {"end": job["id"]}


def test_another_sign_in_of_an_agent_ends_the_one_before_and_a_wrong_code_says_why(signing):
    asked = signing.later(signing.sign_in, "claude")
    first = signing.link("https://x/1")
    asked.result(10)
    asked = signing.later(signing.sign_in, "claude")
    assert signing.e.said() == {"end": first["id"]}
    second = signing.link("https://x/2")
    assert asked.result(10) == [{"link": "https://x/2"}]
    with pytest.raises(Error, match="no code"):
        signing.driver.sign_in_code("claude", "  ")
    asked = signing.later(signing.driver.sign_in_code, "claude", "bad")
    assert "say" in signing.e.said()
    signing.e.tell(second, err=base64.b64encode(b"Bad code\n").decode(), exit=1, last=True)
    with pytest.raises(Error, match="Bad code"):
        asked.result(10)


# --- the tools it is given -----------------------------------------------------------------------

def test_mcp_servers_are_collected_for_the_agents_launch(tmp_path):
    """Each a name, a command and its arguments (dashes and spaces kept as they are); a second of a
    name replaces the first."""
    done = sh('agent_mcp_server dev-server python3 -I "/opt/plugins/dev-server/bin/mcp-server"\n'
              'agent_mcp_server gcp_vm first\nagent_mcp_server gcp_vm vm --flag "two words" -n\n'
              'sh -c \'echo "$AGENT_MCP_SERVERS"\'', tmp_path)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {
        "dev-server": {"command": "python3", "args": ["-I", "/opt/plugins/dev-server/bin/mcp-server"]},
        "gcp_vm": {"command": "vm", "args": ["--flag", "two words", "-n"]}}


def test_an_mcp_server_may_have_the_agent_wait_longer_for_its_tool_calls(tmp_path):
    """ORC-102: --timeout SECONDS, as the agents' configs take it (milliseconds); without, the agent's own."""
    done = sh('agent_mcp_server --timeout 900 orchestrator python3 /opt/o\nagent_mcp_server plain cmd\n'
              'sh -c \'echo "$AGENT_MCP_SERVERS"\'', tmp_path)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {"orchestrator": {"command": "python3", "args": ["/opt/o"], "timeout": 900000},
                                       "plain": {"command": "cmd", "args": []}}


def test_an_agent_says_how_long_it_gives_a_tool_call_for_a_plugin_to_read(tmp_path):
    """ORC-102: agent_mcp_tool_limit SECONDS (the agent's stage) and agent_mcp_tool_limit (a plugin's)."""
    done = sh('printf "[%s]" "$(agent_mcp_tool_limit)"\nagent_mcp_tool_limit 60\nprintf "[%s]" "$(agent_mcp_tool_limit)"', tmp_path)
    assert done.returncode == 0 and done.stdout == "[][60]", done.stderr
    done = sh("agent_mcp_tool_limit soon", tmp_path)
    assert done.returncode != 0 and "takes seconds" in done.stderr


@pytest.mark.parametrize("call, message", [
    ("agent_mcp_server --timeout soon name cmd", "--timeout takes seconds"),
    ("agent_mcp_server --timeout", "--timeout takes seconds"),
    ('agent_mcp_server "x; touch pwned" cmd', "is not a server's name"),
    ("agent_mcp_server '' cmd", "is not a server's name"),
    ("agent_mcp_server name", "name has no command"),
])
def test_an_mcp_server_without_a_name_or_a_command_is_refused(tmp_path, call, message):
    done = sh(f"cd {tmp_path}\n{call}\necho \"[${{AGENT_MCP_SERVERS:-}}]\"", tmp_path)
    assert done.returncode != 0 and message in done.stderr and not (tmp_path / "pwned").exists()
