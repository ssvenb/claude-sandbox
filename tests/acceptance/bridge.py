"""An agent's chat bridge, stood in for (REQUIREMENTS.md › Services › The sandbox service, SBX-44, SBX-45; ARCHITECTURE.md, A prompt on its way to the agent): what runs in a chat session's container, or, with no container,
as a session's process. It speaks src/services/sandbox/container/chat-wire.mjs's wire on its standard input and output, each event led by RS, and confirms as `commands()` there does from stage 4's part 4.3b1 on:

    hello         {"type": "hello", "agent": …, "confirms": true}: the service numbers the lines it sends such a one
    a line        a command with `n`, from 1 on in each session
    got           {"type": "got", "n": <the last it took>}, for each numbered line: one it has already is confirmed again and dropped, one that comes too early is answered with the last it took and dropped too
    a line cut short is no JSON, and dropped without a word

With "confirms" false it is a bridge of before that part: its hello says nothing of confirming, and it takes whatever comes, as it comes.

    argv(notes, **how)       its command line. `notes`: the file it says in what became of each line, one JSON object each: {"took": <the command>}, {"again": n}, {"early": n}, {"torn": <text>}, {"plain": <the command>}
                             (one without `n`); beside it, files the test makes: `<notes>.hold` (it reads nothing for as long as it is there), `<notes>.boot` (it is not ready yet) `<notes>.mute` (it takes what comes and
                             confirms nothing, as where its word is lost on the way) and `<notes>.end` (it ends, with the status that is in it).
        confirms=False       see above
    took(notes)              the prompts it took, their texts, in their order; commands(notes) every command
"""
import json
import os
import select
import sys
import threading
import time

RS = "\x1e"


def argv(notes, **how) -> list:
    return [sys.executable, "-I", os.path.abspath(__file__), str(notes), json.dumps(how)]


def said(notes) -> list:
    try:
        with open(notes) as f:
            return [json.loads(line) for line in f.read().split("\n")[:-1]]
    except FileNotFoundError:
        return []


def commands(notes) -> list:
    return [one.get("took") or one.get("plain") for one in said(notes) if "took" in one or "plain" in one]


def took(notes) -> list:
    return [c["text"] for c in commands(notes) if c.get("type") == "prompt"]


def main(notes: str, how: str) -> None:
    how = {"confirms": True, **json.loads(how)}
    writing = threading.Lock()

    def note(**what):
        with writing, open(notes, "a") as f:
            f.write(json.dumps(what) + "\n")

    def emit(**event):
        with writing:
            os.write(1, (RS + json.dumps(event) + "\n").encode())

    def there(what) -> bool:
        return os.path.exists(f"{notes}.{what}")

    def ending():
        while not there("end"):
            time.sleep(0.02)
        with open(f"{notes}.end") as f:
            os._exit(int(f.read() or 0))
    threading.Thread(target=ending, daemon=True).start()
    print("the sandbox boots", flush=True)
    emit(type="hello", agent="stand-in", **({"confirms": True} if how["confirms"] else {}))
    while there("boot"):
        time.sleep(0.02)
    emit(type="ready", agent="stand-in", version="1", model="one", models=[{"id": "one", "name": "One"}, {"id": "two", "name": "Two"}], efforts=["low", "high"], effort="low", commands=[])
    emit(type="status", state="idle")
    last, kept = 0, b""
    while True:
        while there("hold"):
            time.sleep(0.02)
        if not select.select([0], [], [], 0.05)[0]:
            continue
        data = os.read(0, 1 << 16)
        if not data:
            return
        kept += data
        *lines, kept = kept.split(b"\n")
        for line in lines:
            while there("hold"):
                time.sleep(0.02)
            try:
                command = json.loads(line)
            except ValueError:
                note(torn=line[:200].decode(errors="replace"))
                continue
            n = command.get("n")
            if n is None or not how["confirms"]:
                note(plain=command)
            elif n == last + 1:
                last = n
                note(took=command)
                if not there("mute"):
                    emit(type="got", n=last)
            else:
                note(**{"again" if n <= last else "early": n})
                emit(type="got", n=last)
                continue
            if command.get("type") == "prompt":
                emit(type="status", state="working")
                emit(type="text", id=f"a{n}-{time.monotonic_ns()}", kind="text", text=f"About {command['text']}")
                emit(type="status", state="idle")
            elif command.get("type") in ("model", "effort"):
                emit(**{k: v for k, v in command.items() if k != "n"})


if __name__ == "__main__":
    main(*sys.argv[1:])
