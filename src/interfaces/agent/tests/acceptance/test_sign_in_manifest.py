"""AGT-92 (REQUIREMENTS.md › Agents › The agent interface): what an agent's manifest may say of its sign-in, which `tests/unit/test_manifests.py` checks, naming the manifest and the key where it is something else.

Seen through the check itself: a copy of this checkout (acceptance/architecture.py) with agents beside its own, copies of the stand-in, each with one thing wrong in its manifest, and one with those that are sound."""
import json
import os
import shutil
import subprocess
import sys

import pytest

from support.standins import AGENTS, AN_AGENT

from acceptance import architecture as arch

SOUND = {"signIn": ["its-cli", "enter"], "login": ".its/held.json"}  # nothing of it but the key says `login`: a line that names the key means it
WRONG = {  # {id: (what its manifest has, the key that is at fault)}
    "one": ({"signIn": ["its-cli", "enter"]}, "login"),
    "two": ({**SOUND, "login": "/home/node/.its/held.json"}, "login"),
    "three": ({**SOUND, "login": ".its/../../elsewhere.json"}, "login"),
    "four": ({**SOUND, "signInCode": "typed"}, "signInCode"),
    "five": ({**SOUND, "signInCode": True}, "signInCode"),
    "six": ({**SOUND, "userFiles": [{"default": "~/.its", "kind": "directory"}]}, "userFiles"),
}
RIGHT = {"asks": SOUND, "asks-as-said": {**SOUND, "signInCode": "asked"}, "shows": {**SOUND, "signInCode": "shown"}, "dots": {**SOUND, "login": ".its/a..b.json"}, "none": {}}


def with_agents(root, them: dict) -> None:
    for name, says in them.items():
        folder = root / "agents" / f"agt92-{name}"
        shutil.copytree(AGENTS / AN_AGENT, folder, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        sound = {k: v for k, v in json.loads((folder / "agent.json").read_text()).items() if k not in ("signIn", "signedIn", "login", "signInCode", "userFiles")}
        (folder / "agent.json").write_text(json.dumps({**sound, "name": folder.name, "title": f"Stand-in {name}", "settings": [], "authTypes": {}, **says}))


def checked(root) -> arch.Verdict:
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)  # the check reads the scripts' modes in git too
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "COV_"))}
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-vv", "--tb=short", "-p", "no:cacheprovider", "tests/unit/test_manifests.py"], cwd=root,
                          env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
    return arch.Verdict(done.returncode, done.stdout + done.stderr)


@pytest.fixture(scope="module")
def verdict(tmp_path_factory):
    root = arch.copy_checkout(tmp_path_factory.mktemp("agt92"))
    with_agents(root, {name: says for name, (says, _) in WRONG.items()})
    return checked(root)


@pytest.mark.parametrize("name", WRONG)
def test_AGT_92_a_manifest_that_says_something_else_of_its_sign_in_fails_the_check_naming_it_and_the_key(verdict, name):
    """AGT-92: a `signIn` without a `login`, a `login` that is absolute or holds `..`, a `signInCode` other than `asked` and `shown`, or a `userFiles`: the check fails, a line of what it says naming the manifest and the key."""
    says, key = WRONG[name]
    assert verdict.code != 0, f"AGT-92: the check passes, though a manifest says {says}"
    mine = [line for line in verdict.out.splitlines() if f"agt92-{name}" in line and "PASSED" not in line]
    assert [line for line in mine if key in line], f"AGT-92: no line of the check names agt92-{name} and `{key}`, though its manifest says {says}:\n" + "\n".join(mine)[-2000:]


def test_AGT_92_the_check_passes_on_sign_ins_that_are_sound(tmp_path):
    """AGT-92's other side: a `login` below the home, a name in it with dots of its own, with `signInCode` left out, `asked` or `shown`, and an agent without a sign-in: the check passes."""
    root = arch.copy_checkout(tmp_path / "sound")
    with_agents(root, RIGHT)
    found = checked(root)
    assert found.code == 0, found.out[-5000:]
