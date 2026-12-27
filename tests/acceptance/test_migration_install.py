"""What the command that moves an earlier version's home into the stack's volume asks of the Docker broker, and in which order (REQUIREMENTS.md › The services' containers: STK-23 to STK-26, STK-12), over the host of stand-ins of test_stack_install.py; and what the data-mounts plugin and the README say of it (DM-05).

**These tests wait for their requirements** (test_migration.py says why): the command is `moves` alone, and nothing else depends on this file."""
import json
import os
import re
import shutil

import pytest

from support.harness import REPO

from acceptance.installers import calls, tree
from acceptance.migrating import about, sizes
from acceptance.stack_stub import ADOPTS
from acceptance.test_stack_install import DATA, OLD_UNITS, STATE, WORKSPACES, OfBefore, before, ok, stops, user, with_units  # noqa: F401  (its fixtures)

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")


def moves(user):  # noqa: F811
    """The command that moves an installation, run: ./install.sh as STK-23 has it, a migration script's later."""
    return user.go()


def held(home, size: int = 12_000_000) -> None:
    """What an earlier version kept in the three directories, `size` bytes of it, in each a third."""
    for at in (f"{STATE}/agent/homes/claude/0a1b2c", f"{WORKSPACES}/widget-20261201-0a1b2c", f"{DATA}/data/widget"):
        (home / at).mkdir(parents=True, exist_ok=True)
        (home / at / "file").write_bytes(os.urandom(size // 3))
    for folder in (home / STATE, home / WORKSPACES, home / DATA):
        folder.chmod(0o700)


def too_little(user) -> None:  # noqa: F811
    held(user.home)
    user.stack.volume.update(complete=False, free=3_000_000)


def test_STK_25_too_little_free_space_stops_it_naming_both_sizes_before_the_stack_or_a_unit_changes(user):  # noqa: F811
    """STK-25: the stack's volume has not its content yet, the home holds 12 MB and 3 MB are free where Docker keeps its volumes: exit status 1 and a message that names both sizes; the units of before are as they were and no `stack.up` was asked for, nor anything of the home changed. With enough free, or with the content there already,
    however little is free, it goes on."""
    too_little(user)
    units = with_units(user)
    was = tree(user.home / WORKSPACES) | tree(user.home / DATA)
    done = moves(user)
    said = stops(done)
    assert about(12_000_000, said) and about(3_000_000, said), f"STK-25: it names {sizes(said)}, and there are 12 MB, and 3 MB free:\n{said}"
    assert "stack.up" not in user.stack.ops() and "stack.restart" not in user.stack.ops(), f"STK-25: {user.stack.ops()}"
    assert all((units / u).exists() for u in OLD_UNITS) and not [c for c in calls(done, "systemctl --user stop", "systemctl --user disable") if any(u in c for u in OLD_UNITS)], "STK-25: a unit was ended"
    assert tree(user.home / WORKSPACES) | tree(user.home / DATA) == was, "STK-25: something in the home is another"
    user.stack.volume["free"] = 50_000_000
    ok(moves(user))
    user.stack.volume.update(complete=True, free=1000)
    ok(moves(user))


def test_STK_23_install_sh_has_the_home_copied_while_the_volume_has_not_its_content_and_never_after(user):  # noqa: F811
    """STK-23, STK-12 (ARCHITECTURE.md, The stack's options: `adopt`): the volume has not its content yet: install.sh asks for `stack.up` with `adopt`, once, with the units of before gone by then; run again, the volume complete, it asks for `stack.up` and does not say so. It copies nothing itself: what the home holds is as it was."""
    held(user.home, 3000)
    units, there, answer = with_units(user), [], user.stack._answer
    user.stack.volume["complete"] = False
    was = tree(user.home / WORKSPACES) | tree(user.home / DATA)
    user.stack._answer = lambda op, *a: (there.append([u for u in OLD_UNITS if (units / u).exists()]) if op == "stack.up" else None) or answer(op, *a)
    ok(moves(user))
    ups = [a["args"] for a in user.stack.asked if a["op"] == "stack.up"]
    assert len(ups) == 1 and ups[0] in ADOPTS and there == [[]], f"STK-23: asked for were {ups}, with these units there: {there}"
    ok(moves(user))
    ups = [a["args"] for a in user.stack.asked if a["op"] == "stack.up"]
    assert len(ups) == 1 and "adopt" not in json.dumps(ups).replace("false", ""), f"STK-23: with the content there it asked for {ups}"
    assert tree(user.home / WORKSPACES) | tree(user.home / DATA) == was, "STK-24, STK-26: something in the home is another"


def test_STK_24_a_copy_that_fails_is_what_install_sh_stops_with(user):  # noqa: F811
    """STK-24: the broker answers `stack.up` with why the copy failed: install.sh stops with that and exit status 1, and the home is as it was; it says of nothing that it may be removed."""
    held(user.home, 3000)
    user.stack.volume["complete"] = False
    was = tree(user.home / WORKSPACES) | tree(user.home / DATA)
    user.stack.fails["stack.up"] = {"error": "the copy ended early: of-the-test"}
    done = moves(user)
    stops(done, "of-the-test")
    assert tree(user.home / WORKSPACES) | tree(user.home / DATA) == was and "rm -rf" not in done.stdout + done.stderr, f"STK-24, STK-26: {done.stdout[-1500:]}"


def test_STK_26_the_old_directories_are_named_with_their_size_and_how_to_remove_them_for_as_long_as_they_are_there(user):  # noqa: F811
    """STK-26: the content copied, install.sh prints one line with the paths of the three directories, their size and `sudo rm -rf` with each path, in that run and the next, and leaves all in them as it is, the service key and the tokens, which the processes of the host go by until step 5.11, among it; with two of the three gone, those are not
    named."""
    ok(moves(user))
    held(user.home)
    user.stack.volume["complete"] = False
    was = tree(user.home / STATE) | tree(user.home / WORKSPACES) | tree(user.home / DATA)
    for when in ("the run that copied", "the next"):
        done = ok(moves(user))
        lines = [line for line in (done.stdout + done.stderr).splitlines() if "sudo rm -rf" in line]
        assert len(lines) == 1, f"STK-26: {when}: not one line with the command: {lines}"
        command = lines[0].partition("sudo rm -rf")[2]
        assert all(str(user.home / at) in command for at in (STATE, WORKSPACES, DATA)), f"STK-26: {when}: the command does not name each: {lines[0]}"
        assert about(12_000_000, lines[0]), f"STK-26: {when}: they hold 12 MB: {lines[0]}"
        assert tree(user.home / STATE) | tree(user.home / WORKSPACES) | tree(user.home / DATA) == was, f"STK-26: {when} changed something in them"
    shutil.rmtree(user.home / WORKSPACES), shutil.rmtree(user.home / DATA)
    [line] = [line for line in ok(moves(user)).stdout.splitlines() if "sudo rm -rf" in line] or [""]
    assert str(user.home / STATE) in line and str(user.home / WORKSPACES) not in line and str(user.home / DATA) not in line, f"STK-26: named is what is gone: {line!r}"


def test_STK_25_STK_19_with_too_little_free_space_no_session_is_ended(before):  # noqa: F811
    """STK-25 ("before it ends a session"): two sessions of an earlier version run, and there is too little free space: exit status 1, and neither was told to stop; the units of before are as they were."""
    units, old = with_units(before), OfBefore(before, 2)
    too_little(before)
    stops(moves(before))
    assert not old.did("stop") and all((units / u).exists() for u in OLD_UNITS), f"STK-25: the sessions were ended for nothing: {old.log}"


@pytest.mark.parametrize("which", ["the plugin's description", "the README"])
def test_DM_05_that_what_lay_in_the_home_is_copied_in_once_is_said(which):
    """DM-05: the data-mounts plugin's description and the README say that what lay in ~/.local/share/claude-sandbox/data before is copied in once, at the update."""
    text = json.loads((REPO / "plugins/data-mounts/plugin.json").read_text())["description"] if which != "the README" else (REPO / "README.md").read_text()
    found = [p for p in re.split(r"\n\s*\n", text) if "~/.local/share/claude-sandbox/data" in p and re.search(r"\bcop(y|ied|ies)\b", p) and re.search(r"\bonce\b", p)]
    assert found, f"DM-05: {which} does not say so"
