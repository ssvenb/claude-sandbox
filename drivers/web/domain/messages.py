"""A tool call in a few words, for a session's row on the dashboard. A conversation itself (its events
folded, what a message carries checked) is the session daemon's, the sandbox service's."""


def tool_label(name, given):
    """A tool call in a few words, for a session's row: what it runs, reads or looks for."""
    given = given if isinstance(given, dict) else {}
    for key in ("description", "command", "file_path", "path", "pattern", "query", "url", "prompt"):
        if isinstance(given.get(key), str) and given[key].strip():
            return f"{name}: {given[key].strip().splitlines()[0]}"[:160]
    return name
