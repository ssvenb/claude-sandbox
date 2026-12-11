"""The agent-status plugin's host side: the webhook host/notify.py tells when a session goes idle or
needs you, run by the web server on each change of a session's status —

    { "plugins": { "agent-status": { "webhook": "https://chat.googleapis.com/v1/spaces/…",
                                     "webhookType": "google-chat" } } }   # or "generic", the default

    webhook       its status command (on_status), host/notify.py with the webhook and its type, where
                  the project's configuration without a role names a webhook: a source, since
                  register(api) never sees a configuration. None → nothing is posted.

Its container side (root-init.sh, settings.json, bin/agent-status.py) tells the terminal run.sh
runs in whether the agent is working, idle or waiting on a question.
"""
import json

EVERY = 300  # seconds between two looks at the configuration: as often as its web.sh was polled (the polling service's default for one)


def register(api):
    api.source("webhook", EVERY, webhook)


def text(value) -> str:
    """A setting as plugin_config gives it: a string as it is, anything else as compact JSON."""
    return value if isinstance(value, str) else json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def webhook(view):
    url = text(view.config(".webhook", ""))
    if not url:
        return {}
    return {"on_status": ["host/notify.py", url, text(view.config(".webhookType", "generic"))]}
