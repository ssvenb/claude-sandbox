"""The world of the delegation service's acceptance tests of an orchestrator's integration branch
(ORC-180..ORC-192): the whole way an orchestrator's `create_branch` and `merge_pull_request` go. The
orchestrator's agent (its MCP server, plugins/orchestrator/bin/orchestrator-mcp) with its container's token,
whose requests the delegation service takes as the run's host stage asks it; the forge operations the
orchestrator driver (drivers/orchestrator) asks for through the driver interface (`views.provided`,
PLG-58), which the polling service of this user runs from a checkout of the test's own as the one enabled provider's action:
a stand-in provider plugin of the test's own (FORGER, `orchestrator.provider(…)`), which names no
forge at all, or one that checkout has.

The run was created with its own branch name INTEGRATION kept with it (SET-78), which the driver
hands its host stages as RUN_BRANCH (SET-80) and with it the delegation service's open_run.
"""
import json
import os
import subprocess
import sys
import types
from contextlib import contextmanager
from pathlib import Path

from support.harness import REPO
from support.standins import AN_AGENT

from acceptance.delegation_service import Delegating, reaching, run_env
from acceptance.services import host_environment, needs_services, settings_of

MCP = REPO / "plugins/orchestrator/bin/orchestrator-mcp"

RUN_ID, RUN_DATE = "abc123", "20261210"  # the orchestrator's run: its id, the day it was created
PREFIX = "lead"  # the group's branchPrefix (SET-23) when the run was created
INTEGRATION = f"{PREFIX}/{RUN_DATE}-{RUN_ID}"  # the run's own branch name, kept with it (SET-78): its integration branch (ORC-180)
OWNER, NAME = "o", "app"


def orchestrating(*groups):
    """A role that orchestrates `groups` (ORC-222), with the orchestrator plugin's tools (ORC-02)."""
    return {"groupSettings": {g: {"orchestrates": True, "plugins": {"orchestrator": {"enabled": True}}} for g in groups}}


# A provider plugin of the test's own (PLG-56): it provides both forge operations (PLG-55), records each
# call (the operation, its argument, the processes it ran in) in CALLS, and answers what ANSWERS holds
# for the operation: {"raise": message} raises, anything else is its answer ("seconds": given so late).
FORGER = """
import json, os
CALLS, ANSWERS, NAME = {calls!r}, {answers!r}, {name!r}
DEFAULT = {{"forge.create-branch": {{"created": True, "message": "made it"}},
           "forge.merge": {{"merge_commit": "d00d" * 10, "message": "merged it"}}}}

def lineage():
    found, pid = [], os.getpid()
    while pid and pid > 1:
        try:
            cmd = open("/proc/%d/cmdline" % pid, "rb").read().replace(b"\\0", b" ").decode(errors="replace")
            pid_ = int(open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()[1])
        except OSError:
            break
        found.append([pid, cmd])
        pid = pid_
    return found

def op(name):
    def fn(view, arg):
        if isinstance(arg, str):
            arg = json.loads(arg)
        with open(CALLS, "a") as f:
            f.write(json.dumps({{"plugin": NAME, "op": name, "arg": arg, "lineage": lineage()}}) + "\\n")
        try:
            said = json.load(open(ANSWERS)).get(name, DEFAULT[name])
        except (OSError, ValueError):
            said = DEFAULT[name]
        if isinstance(said, dict) and "raise" in said:
            raise RuntimeError(said["raise"])
        if isinstance(said, dict) and "seconds" in said:  # answers late: its caller may be gone by then
            import time
            time.sleep(said.pop("seconds"))
        return said
    return fn

def register(api):
    api.provide("forge.create-branch", op("forge.create-branch"))
    api.provide("forge.merge", op("forge.merge"))
"""
PROVIDERS = ("forger", "smith")  # two stand-in providers: a second makes two (PLG-60)
# The forge operations as each provider's manifest declares them (PLG-56, PLG-68: the sandbox declares none).
OPERATIONS = {"forge.create-branch": {"takes": {"name": "string"}, "answers": {"created": "boolean", "message": "string"}},
              "forge.merge": {"takes": {"number": "integer", "base": "string"},
                              "answers": {"merge_commit": "string", "message": "string"}}}


def add_providers(plugins: Path, calls: Path, answers: Path) -> None:
    for name in PROVIDERS:
        (plugins / name).mkdir()
        (plugins / name / "plugin.json").write_text(json.dumps({"name": name, "scope": "group", "priority": 90, "operations": OPERATIONS}))
        (plugins / name / "plugin.py").write_text(FORGER.format(calls=str(calls), answers=str(answers), name=name))


def said(answer) -> str:
    """An answer, as text: what a test looks for in it."""
    return answer if isinstance(answer, str) else json.dumps(answer)


@contextmanager
def integrating(sb, short_tmp, monkeypatch, request, copy, group=None, **environ):
    """The whole way, of the checkout `copy` (with add_providers()'s): `.agent.tool(name, **args)` → (its answer, whether it
    is an error); project app of group work, its repo o/app; `.group`
    the group's file's settings (`group` over its branchPrefix), `.project` app's, `.write()` writes them again; `.answers` every
    answer the agent got (texts). `environ`: variables of the services and of the run."""
    needs_services()
    from support.poll import leave
    forge_log, answers = sb.tmp / "forge-calls.jsonl", sb.tmp / "forge-answers.json"
    add_providers(copy.plugins, forge_log, answers)
    settings = settings_of(sb)  # the settings directory (SET-31)
    home = short_tmp / "orch-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(settings))
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("CLAUDE_SANDBOX_BROKER", "")
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    for name in ("PROJECT_CONFIG_FILE", "RUN_ID", "RUN_DATE", "RESUME"):
        monkeypatch.delenv(name, raising=False)
    host_environment(home, os.environ)
    daemon = request.getfixturevalue("credentials_service")
    if daemon is not None:  # the credentials daemon (its service key) in the HOME these tests run with
        daemon.root = copy.root
        daemon.extra.update({n: os.environ[n] for n in ("HOME", "SANDBOX_SETTINGS_DIR", *environ)})
        # Answering before this fixture connects to HOME's session daemon (the sandbox service's,
        # INST-142), not only once the test's body runs: else the delegation service's first call
        # waits out the client's 10 s for a service that does not answer (SVC-08).
        daemon.start(wait=True)

    w = types.SimpleNamespace(answers=[])
    w.group = {"branchPrefix": PREFIX, "agent": AN_AGENT, "plugins": {}, **(group or {})}
    w.project = {"group": "work", "repo": f"https://github.com/{OWNER}/{NAME}"}
    w.roles = {"lead": orchestrating("work"), "coder": {}, "reviewer": {}}

    def write():
        (settings / "projects").mkdir(exist_ok=True)
        (settings / "groups").mkdir(exist_ok=True)
        (settings / "projects/app.json").write_text(json.dumps(w.project))
        (settings / "groups/work.json").write_text(json.dumps(w.group))
        (settings / "roles.json").write_text(json.dumps(w.roles))
        system = settings / "settings.json"
        known = json.loads(system.read_text()) if system.exists() else {}
        system.write_text(json.dumps({**known, "groups": ["work"]}))
        if daemon is not None:
            daemon.enter()
    w.write = write
    write()

    def provider(*names):
        """The group's forge providers: these stand-ins switched on (none: no provider)."""
        for name in PROVIDERS:
            w.group["plugins"][name] = {"enabled": name in names}
        write()
    w.provider = provider

    def forge_calls():
        """Each call a stand-in provider got: {plugin, op, arg, lineage}."""
        return [json.loads(line) for line in forge_log.read_text().splitlines()] if forge_log.exists() else []
    w.forge_calls = forge_calls

    def forge_answer(op, answer):
        """What the stand-in providers answer `op` with from now on ({"raise": message}: they raise)."""
        known = json.loads(answers.read_text()) if answers.exists() else {}
        answers.write_text(json.dumps({**known, op: answer}))
    w.forge_answer = forge_answer

    # The session daemon of HOME (INST-141), which no process of the sandbox starts (INST-142): the sandbox
    # service's, which the autouse fixture starts in this HOME where the checkout declares it.
    service = Delegating(home)
    w.service = service
    # The run's host stage's environment, as its driver opens the run: the run's id and the day it was created among it.
    # ... the run's own branch name, as the sandbox kept it with the run and hands every stage (SET-78, SET-80).
    env = run_env(os.environ, RUN_ID=RUN_ID, RUN_DATE=RUN_DATE, AGENT=AN_AGENT, RUN_BRANCH=INTEGRATION)
    # A run started on one of the group's projects (ORC-231; indirect parametrization, {"project": p,
    # "branch": b}): every stage gets that project's file and repo and RUN_BRANCH b (SET-80), its own
    # branch name INTEGRATION being kept with the run on the host as the sandbox keeps it (SET-78).
    started_on = getattr(request, "param", None)
    if started_on:
        on = started_on["project"]
        # A second project of the group, shop, to see the integration branch on any other project.
        (settings / "projects/shop.json").write_text(json.dumps({"group": "work", "repo": f"https://github.com/{OWNER}/shop"}))
        write()
        kept = home / ".local/state/claude-sandbox/runs" / f"{RUN_ID}.json"
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps({"agent": AN_AGENT, "profile": "", "created": RUN_DATE, "branch": INTEGRATION}))
        env = run_env(os.environ, RUN_ID=RUN_ID, RUN_DATE=RUN_DATE, AGENT=AN_AGENT, RUN_BRANCH=started_on["branch"],
                      PROJECT_CONFIG_FILE=str(settings / f"projects/{on}.json"), SANDBOX_PROJECT=on,
                      REPO_URL=json.loads((settings / f"projects/{on}.json").read_text())["repo"])
    w.container = service.driver.open(RUN_ID, env)
    proc = subprocess.Popen([sys.executable, str(MCP)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                            env=w.container.env())
    calls = iter(range(1, 10**6))

    def rpc(method, **params):
        mine = next(calls)
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": mine, "method": method, "params": params}) + "\n")
        proc.stdin.flush()
        while (reply := json.loads(proc.stdout.readline()))["id"] != mine:
            pass
        return reply

    offered = []

    def tool(name, **arguments):
        """Its answer, as the agent takes it; a refusal of one of this feature's tools counts only
        where the MCP server offers the tool (ORC-55): no "no such tool" passes for a refusal."""
        if not offered:
            offered.extend(t["name"] for t in rpc("tools/list")["result"]["tools"])
            reaching(tool)
            w.answers.clear()
        assert name in offered, f"the orchestrator's MCP server offers no tool {name!r} (ORC-55): {offered}"
        reply = rpc("tools/call", name=name, arguments=arguments)
        if "error" in reply:  # refused by the MCP server itself (an unknown tool, arguments not of its schema)
            w.answers.append(json.dumps(reply["error"]))
            return json.dumps(reply["error"]), True
        result = reply["result"]
        text = result["content"][0]["text"]
        w.answers.append(text)
        if result.get("isError"):
            return text, True
        try:
            return json.loads(text), False
        except ValueError:
            return text, False
    w.agent = types.SimpleNamespace(tool=tool, rpc=rpc)
    w.integration = INTEGRATION
    w.said = said
    yield w
    proc.stdin.close()
    proc.wait(10)
    service.stop()
    leave(dict(os.environ))
