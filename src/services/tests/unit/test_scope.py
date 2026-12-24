"""src/services/sandbox/host/scope.py: the systemd scope a session's holder and a run's executor are started in (SVC-38)."""
import os
import subprocess
import types

import pytest

from services.sandbox.host import scope


@pytest.fixture
def systemd(monkeypatch):
    """systemd-run on the PATH, its status `.status` (or what it raises); `.asked` each command it was asked."""
    found = types.SimpleNamespace(status=0, asked=[], program="/usr/bin/systemd-run")

    def run(cmd, env=None, **_):
        found.asked.append((cmd, env))
        if isinstance(found.status, Exception):
            raise found.status
        return types.SimpleNamespace(returncode=found.status)
    monkeypatch.setattr(scope, "_found", {})
    monkeypatch.setattr(scope.shutil, "which", lambda name, path=None: found.program)
    monkeypatch.setattr(scope.subprocess, "run", run)
    return found


WORDS = ["/usr/bin/systemd-run", "--user", "--scope", "--quiet", "--collect", "--"]


def test_what_is_started_goes_into_a_scope_of_the_users_systemd_which_is_asked_once(systemd):
    env = {"PATH": "/usr/bin", "XDG_RUNTIME_DIR": "/r"}
    assert scope.words(env) == WORDS
    scope.words(env).append("x")  # a copy: the next one's are as they were
    assert scope.words({}) == WORDS and [cmd for cmd, _ in systemd.asked] == [[*WORDS, "true"]]
    assert systemd.asked[0][1]["XDG_RUNTIME_DIR"] == "/r"


@pytest.mark.parametrize("status, program", [(1, "/usr/bin/systemd-run"), (0, None), (OSError("no"), "/usr/bin/systemd-run"),
                                             (subprocess.TimeoutExpired("x", 15), "/usr/bin/systemd-run")],
                         ids=["it does not answer", "there is none", "it does not start", "it hangs"])
def test_where_the_users_systemd_does_not_answer_it_is_started_as_it_is(systemd, status, program):
    """A container, CI: and that is found once too."""
    systemd.status, systemd.program = status, program
    assert scope.words({"PATH": "/usr/bin"}) == [] == scope.words({})
    assert len(systemd.asked) == (1 if program else 0)


def test_the_user_systemd_is_reached_at_the_runtime_directory_where_the_environment_names_none(monkeypatch):
    """SVC-38: a daemon started without a login's variables still reaches the user's systemd, at
    /run/user/<uid> where that is there; the environment's own wins."""
    monkeypatch.setattr(scope.os.path, "isdir", lambda path: path == f"/run/user/{os.getuid()}")
    assert scope.bus({}) == {"XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}
    given = {"XDG_RUNTIME_DIR": "/r", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/r/bus"}
    assert scope.bus({**given, "OTHER": "x"}) == given
    monkeypatch.setattr(scope.os.path, "isdir", lambda path: False)
    assert scope.bus({}) == {}
