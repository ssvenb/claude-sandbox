#!/usr/bin/env python3
"""Stands in for run.sh under the web UI's tests (and for looking at the pages without Docker).

A session (`--chat`) is a sandbox that boots (a few lines of output, STUB_BOOT seconds apart), then an
agent behind a chat bridge, speaking src/services/sandbox/container/chat-wire.mjs on stdio (the boot waits for as long
as a file `hold` lies next to this one): each prompt gets a turn
that thinks, runs tools and answers. What the prompt says picks the turn:

    "ask"   it asks a question with two choices and says which was picked
    "fail"  a tool fails and the turn ends in an error
    "long"  it waits on a command until interrupted, the command is stopped or sent to the background
    "background"  it leaves two tasks running in the background, until each is stopped
    "exit"  the sandbox goes away with status 3

Each line it is sent it confirms as chat-wire.mjs does (`got`), and takes once; `commands` has them, a line each, without their numbers.
A new run's record is kept as its plan has it. With STUB_OPENS_RUN set, its run is open on HOME's sandbox service before the agent speaks.

It takes side chats: a question there is answered in a line ("long": once interrupted), and a
resumed run has one from before.
"""
import base64
import hashlib
import hmac
import json
import os
import queue
import re
import shutil
import socket
import ssl
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(os.environ.get("STUB_DIR") or Path(__file__).resolve().parent)  # where it keeps its files
args = sys.argv[1:]
while args[:1] in (["--project"], ["--group"]):  # which project, or project group, or both: all the same to the stub
    args = args[2:]


speaking = threading.Lock()


def emit(**event):
    with speaking:
        sys.stdout.write("\x1e" + json.dumps(event) + "\n")
        sys.stdout.flush()


def say(block, text, **more):
    for word in text.split(" "):
        emit(type="delta", id=block, kind=more.get("kind", "text"), text=word + " ")
        time.sleep(PACE)
    if more.get("whole", True):
        emit(type="text", id=block, kind=more.get("kind", "text"), text=text)


BOOT = float(os.environ.get("STUB_BOOT", "0.05"))
PACE = float(os.environ.get("STUB_PACE", "0"))
run_id, resumed = args[1], args[0] == "--resume"


def ask(op, asked, identity="driver"):
    """HOME's sandbox service's answer, and the connection it came on, left open."""
    host, port = dict(e.split("=") for e in os.environ["CLAUDE_SANDBOX_SERVICES"].split(","))["sandbox"].rsplit(":", 1)
    key = (Path.home() / ".local/state/claude-sandbox/service.key").read_bytes()
    token = f"{identity}.{hmac.new(key, identity.encode(), hashlib.sha256).hexdigest()}"
    # Sealed with the key the token gives there (SEC-97), by the standard library alone: this file is copied to where nothing of the tests' is.
    psk = hmac.new(token.rpartition(".")[2].encode(), b"sandbox", hashlib.sha256).digest()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version, context.check_hostname = ssl.TLSVersion.TLSv1_3, False
    context.set_psk_client_callback(lambda hint: (identity, psk))
    service = context.wrap_socket(socket.create_connection((host, int(port))))
    answers = service.makefile("rb")
    for request in ({"v": 2, "op": "hello", "args": {}}, {"v": 2, "op": op, "args": asked}):
        service.sendall(json.dumps(request).encode() + b"\n")
        said = json.loads(answers.readline())
        assert "ok" in said, said
    return said["ok"], service


def planned() -> dict:
    """What the run's plan says for its process, in the secret its container was handed; {} without one."""
    handed = Path(os.environ.get("SANDBOX_HANDED") or "/nowhere") / "plan"
    return json.loads(handed.read_text())["run"] if handed.exists() else {}


def keep_the_record(kept):
    """A new run's record, as its plan has it, kept as a run's process keeps it: what it is resumed by. One that a
    test wrote before stays; none is kept with STUB_KEEPS_NO_RECORD set, for a test that writes those there are."""
    at = {"collection": "run-records", "key": [run_id]}
    if kept and not os.environ.get("STUB_KEEPS_NO_RECORD") and not ask("records", {"op": "record.get", "args": at})[0]:
        ask("records", {"op": "record.put", "args": {**at, "value": kept}})


PLAN = planned()
keep_the_record(PLAN.get("record"))
for line in ("🤖 Agent: claude", "🔌 Plugins: token-auth git-workspace", "#1 [internal] load build definition",
             "#2 [5/9] RUN npm install -g @anthropic-ai/claude-code", "#3 exporting to image", "🔐 gh auth login",
             f"📥 Cloning into /workspace on claude-code/20261113-{run_id}"):
    print(line, flush=True)
    time.sleep(BOOT)
while (HERE / "hold").exists():  # a test holds the boot here, to act while the sandbox still starts
    time.sleep(0.02)
if os.environ.get("STUB_BOOT_FAILS"):
    print("❌ GH_PRIVATE_KEY_FILE not found: /nowhere/key.pem", flush=True)
    sys.exit(1)
if os.environ.get("STUB_OPENS_RUN"):  # open on HOME's sandbox service, as a run's process opens and holds it: its plugins then reach it
    RUN = PLAN.get("id") or f"{run_id}-{os.getpid():08x}"  # its own on the services, the same each time it is resumed, which its plan has
    PLUGINS = ["git-workspace", "vs-code"]
    executor = HERE / "src/interfaces/driver/host/executor.py"
    ours = {k: v for k, v in os.environ.items() if k not in ("SANDBOX_HANDED", "SANDBOX_SESSION")}  # its container's own, not the run's
    opening = {"run": RUN, "agent": "claude", **({"session": os.environ["SANDBOX_SESSION"]} if "SANDBOX_SESSION" in os.environ else {}), "plugins": [{"name": n, "sibling": False} for n in PLUGINS],
               "env": {**ours, "RUN_ID": run_id, "AGENT": "claude", "ENABLED_PLUGINS": " ".join(PLUGINS)},
               **({"executor": [sys.executable, "-I", str(executor)]} if executor.exists() else {})}
    for tries in range(100):
        try:
            ask("open_run", opening)
            break
        except AssertionError as e:  # its process of before is gone, and the service about to hear of it (SVC-77)
            if tries == 99 or "a process holds it" not in str(e):
                raise
            time.sleep(0.1)
    holding = ask("hold_run", {"run": RUN})  # for as long as this process runs
    if executor.exists():  # its job starts once nothing of the run before still ends (SBX-26), and no hook acts before that: its mirror goes till then
        try:
            while ask("declarations", {"run": RUN, "wait": 5})[0] is None:
                pass
        except AssertionError:  # its job is there, and could not load what this run names: no matter to a stand-in
            pass
    for mirror in (Path.home() / ".agent-workspaces").glob(f"*-{run_id}"):  # emptied for the run (MIR-03), whose clone then fills it
        with tempfile.TemporaryDirectory() as clone:
            shutil.copytree(mirror, clone, symlinks=True, dirs_exist_ok=True)
            ask("workspace_mirror", {}, f"plugin:git-workspace@{RUN}")
            shutil.copytree(clone, mirror, symlinks=True, dirs_exist_ok=True)
    # What vs-code's hook hands its container (plugins/vs-code/plugin.py), which starts with nothing it was not handed (SBX-42).
    ask("turn", {"owner": "vs-code"}, f"agent:claude@{RUN}")
    program = HERE / "plugins/vs-code/host/vscode.py"
    for folder, name, data in (("/data/data/User", "settings.json", b"{}"), ("/opt/vscode", "vscode.py", program.read_bytes())):
        ask("sibling_pass", {"helper": "pass_files", "args": [folder, {name: base64.b64encode(data).decode()}]}, f"plugin:vs-code@{RUN}")
    ask("turn", {}, f"agent:claude@{RUN}")
    at = {"collection": "run-records", "key": [run_id]}
    record, _ = ask("records", {"op": "record.get", "args": at})
    if record:  # its id on the services, kept with the run's record as run.sh keeps it
        ask("records", {"op": "record.put", "args": {**at, "value": {**record["value"], "services": [RUN]}, "expect": record["version"]}})
emit(type="hello", agent="claude", confirms=True)
time.sleep(BOOT)
if resumed:
    emit(type="user", text="What was said before the resume")
    emit(type="text", id="h1", kind="text", text="An earlier answer.")
    emit(type="user", side="1", text="What was asked beside it")
    emit(type="text", side="1", id="sh1", kind="text", text="An earlier side answer.")
MODELS = [{"id": "fable", "name": "Fable", "description": "Fable 5.2 · Most capable"},
          {"id": "opus", "name": "Opus", "description": "Opus 5.5 · Everyday work"}]
EFFORTS = ["low", "medium", "high"]
on = {"model": "fable"}
emit(type="ready", agent="claude", sides=True, version="9.9.9", model="fable", effort="medium", efforts=EFFORTS, models=MODELS,
     commands=[{"name": "compact", "description": "Summarise the conversation so far", "hint": "[instructions]"},
               {"name": "review", "description": "Review the changes on this branch", "hint": ""},
               {"name": "context", "description": "Show what fills the context window", "hint": ""}])
emit(type="status", state="idle")

stop = threading.Event()
held = {"call": None}  # the call a "long" turn waits on, and why it stopped waiting
answers = {}
tasks = []  # what runs in the background
turns = 0


def turn(text):
    global turns
    turns += 1
    n = turns
    emit(type="status", state="working")
    # In a "long" turn its thinking only streams, never sent whole, as Claude's sometimes is.
    say(f"t{n}", "The user wants this done; look at the code first.", kind="thinking", whole="long" not in text)
    emit(type="tool", id=f"r{n}", name="Read", input={"file_path": "/workspace/src/app.py"})
    time.sleep(PACE * 3)
    emit(type="result", id=f"r{n}", output="def main():\n    return 1\n", error=False)
    if "exit" in text:
        os._exit(3)
    if "long" in text:
        emit(type="tool", id=f"b{n}", name="Bash", input={"command": "sleep 600", "description": "Wait a long time"})
        held.update(call=f"b{n}", task=f"fg{n}", why=None)
        emit(type="foreground", id=f"b{n}", task=f"fg{n}")
        stop.wait()
        stop.clear()
        why, held["call"] = held["why"], None
        if why == "background":
            emit(type="result", id=f"b{n}", output="Command running in background with ID: " + f"fg{n}", error=False)
            tasks.append({"id": f"fg{n}", "kind": "shell", "text": "Wait a long time"})
            emit(type="tasks", items=tasks)
            say(f"a{n}", "It runs on in the background.")
        elif why == "stopped":
            emit(type="result", id=f"b{n}", output="Stopped", error=True)
            say(f"a{n}", "The command was stopped.")
        else:
            emit(type="result", id=f"b{n}", output="Interrupted", error=True)
            emit(type="notice", level="info", text="Interrupted.")
    elif "background" in text:
        emit(type="tool", id=f"b{n}", name="Bash", input={"command": "npm run dev", "run_in_background": True})
        emit(type="result", id=f"b{n}", output="Command running in background", error=False)
        tasks.extend([{"id": f"bg{n}a", "kind": "shell", "text": "npm run dev"},
                      {"id": f"bg{n}b", "kind": "agent", "text": "Check the callers", "note": "Reading src/app.py"}])
        emit(type="tasks", items=tasks)
        say(f"a{n}", "Both run in the background.")
    elif "ask" in text:
        emit(type="ask", id=f"q{n}", questions=[{"question": "Which database?", "header": "Storage", "multi": False,
             "options": [{"label": "SQLite", "description": "One file, no server."},
                         {"label": "Postgres", "description": "A server of its own."}]}])
        emit(type="status", state="question")
        while f"q{n}" not in answers:
            time.sleep(0.02)
        emit(type="asked", id=f"q{n}")
        emit(type="status", state="working")
        picked = answers[f"q{n}"]
        say(f"a{n}", "Dismissed, so I chose myself." if picked is None else f"Going with **{picked.get('Which database?')}**.")
    elif "fail" in text:
        emit(type="tool", id=f"b{n}", name="Bash", input={"command": "npm test"})
        emit(type="result", id=f"b{n}", output="1 failing\n  AssertionError: expected 1 to equal 2", error=True)
        emit(type="turn", duration=1200, cost=0.1 * n, error="The API did not answer.")
        return emit(type="status", state="idle")
    else:
        emit(type="todos", items=[{"text": "Read the code", "status": "done"}, {"text": "Changing main()", "status": "active"},
                                  {"text": "Run the tests", "status": "pending"}])
        emit(type="tool", id=f"e{n}", name="Edit", input={"file_path": "/workspace/src/app.py",
             "old_string": "def main():\n    return 1\n", "new_string": "def main():\n    return 2\n"})
        emit(type="result", id=f"e{n}", output="The file has been updated.", error=False)
        emit(type="tool", id=f"s{n}", name="Agent", input={"description": "Check the callers", "prompt": "Find every caller of main()"})
        emit(type="tool", id=f"s{n}g", name="Grep", input={"pattern": "main\\(", "path": "src"}, parent=f"s{n}")
        emit(type="result", id=f"s{n}g", output="src/app.py:1", error=False)
        emit(type="result", id=f"s{n}", output="One caller, in src/app.py.", error=False)
        emit(type="tool", id=f"b{n}", name="Bash", input={"command": "python -m pytest -q", "description": "Run the tests"})
        time.sleep(PACE * 3)
        emit(type="result", id=f"b{n}", output="3 passed in 0.12s", error=False)
        emit(type="todos", items=[{"text": "Read the code", "status": "done"}, {"text": "Change main()", "status": "done"},
                                  {"text": "Run the tests", "status": "done"}])
        say(f"a{n}", f"Done with “{text}”.\n\n## What changed\n\n- `main()` now returns **2**\n- the tests pass\n\n"
                     "| File | Change |\n|---|---|\n| `src/app.py` | one line |\n\n```python\ndef main():\n    return 2\n```\n\n"
                     "See [the docs](https://example.com/docs) for more.")
    emit(type="turn", duration=4200, cost=0.1 * n, context={"used": 30000 * n, "max": 1000000})
    emit(type="status", state="idle")


asides = {}  # side chat → set to interrupt its turn


def aside(sid, text):
    global turns
    turns += 1
    block = f"side{turns}"
    if "long" in text:
        asides.setdefault(sid, threading.Event()).wait()
        asides[sid].clear()
    for word in f"About “{text}”: it changed `main()`.".split(" "):
        emit(type="delta", side=sid, id=block, kind="text", text=word + " ")
        time.sleep(PACE)
    emit(type="turn", side=sid, duration=800, cost=0.01)
    emit(type="status", side=sid, state="idle")


# One turn at a time, as an agent takes them: a prompt sent meanwhile waits for its own.
prompts = queue.Queue()
threading.Thread(target=lambda: [turn(text) for text in iter(prompts.get, None)], daemon=True).start()

DIGEST = re.compile(r'\{"n": "([0-9a-f]{64})", ')  # how a line with a number begins: of what follows it
last = 0  # the number of the last line it took

for line in sys.stdin:
    try:
        command = json.loads(line)
    except ValueError:
        continue
    if "n" in command:
        digest = DIGEST.match(line)
        whole = digest is None or hashlib.sha256(line.rstrip("\n")[digest.end():].encode()).hexdigest() == digest[1]
        new = command["n"] == last + 1 and whole
        last += new
        emit(type="got", n=last)
        if not new:
            continue
        del command["n"]
    with open(HERE / "commands", "a") as f:
        f.write(json.dumps(command) + "\n")
    if command["type"] == "prompt":
        prompts.put(command["text"])
    elif command["type"] == "side":
        if not command.get("close"):
            threading.Thread(target=aside, args=(command["id"], command["text"]), daemon=True).start()
    elif command["type"] == "interrupt" and "side" in command:
        asides.setdefault(command["side"], threading.Event()).set()
    elif command["type"] == "interrupt":
        stop.set()
    elif command["type"] == "answer":
        answers[command["id"]] = None if command.get("cancel") else command.get("answers")
    elif command["type"] == "model" and any(m["id"] == command.get("id") for m in MODELS):
        on["model"] = command["id"]
        emit(**command)
    elif command["type"] == "model":  # one it no longer offers (WEB-219): it stays on its own
        emit(type="notice", level="warning", text=f"The model {command.get('id')} is no longer offered: this session runs on {on['model']}.")
        emit(type="model", id=on["model"])
    elif command["type"] == "effort" and command.get("level") in EFFORTS:  # picked, or start_session's
        emit(**command)
    elif command["type"] == "background" and command.get("id") == held["call"]:
        held["why"] = "background"
        stop.set()
    elif command["type"] == "task" and command.get("id") == held.get("task") and held["call"]:
        held["why"] = "stopped"
        stop.set()
    elif command["type"] == "task":
        tasks[:] = [t for t in tasks if t["id"] != command["id"]]
        emit(type="tasks", items=tasks)
