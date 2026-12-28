"""A stand-in plugin's host side: each registration of the plugin interface once, on nothing but its own settings."""
import json


def register(api):
    api.on_start(start)
    api.on_exit(lambda run: run.data.remove("run", "items"))
    api.source("things", 10, things)
    api.events("things", new_things)
    api.action("close", close)
    api.provide("things.close", lambda view, arg: {"closed": close(view, arg["name"])})
    api.credential("a-plugin-token", 2400, lambda run: run.token("a-token"))
    api.command("look", ["host/look.py", "{arg}"])
    api.server(["host/serve.py"])
    api.on_status(["host/look.py"])


def start(run):
    if not isinstance(run.config(".careful", True), bool):
        run.die('.plugins["a-plugin"].careful must be true or false.')
    if note := run.config(".roleNote"):
        run.pass_value("A_PLUGIN_ROLE_NOTE", note)
    if command := run.config(".command"):
        run.pass_value("A_PLUGIN_COMMAND", command)
    if port := run.config(".port"):
        run.start_process("worker", ["host/serve.py", str(port)], serves=port)
        run.data.put("run", "items", json.dumps([{"title": "A thing", "live": True}]))


def things(view):
    names = view.config(".names", [])
    items = [{"title": name, "on_delete": {"action": "close", "arg": name}} for name in names]
    return {"lists": [{"title": "Things", "items": items}], "names": names, "notes": [] if names else ["there are no things"]}


def new_things(previous, current):
    return [{"name": "a-plugin.thing.new", "branch": None, "fields": {"thing": t}} for t in current["names"] if t not in previous["names"]]


def close(view, arg):
    if arg not in view.config(".names", []):
        raise RuntimeError(f"there is no thing {arg}")
    return True
