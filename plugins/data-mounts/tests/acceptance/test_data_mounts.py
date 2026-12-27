"""Acceptance tests of REQUIREMENTS.md's Plugins › data-mounts (DM-01, DM-02), through the plugin
interface it is written against: its plugin.py's register(api) and the start hook it registers, handed
a run that records each call of the plugin API. DM-01: it asks the sandbox service for the project's
data directory with `run.pass_data_dir("/data", read_only)` (SBX-09), passing no host path and making no
directory itself (SVC-50). What the sandbox service then makes and mounts, and a bad project name it
refuses (DM-04), are src/services/tests/acceptance/test_data_dir.py's."""
import json
import re

import pytest
from support.harness import REPO, load

PLUGIN = REPO / "plugins/data-mounts"


class Calls:
    """A run of the plugin API that records what the hook calls of it: `env`, `name`, `dir` and
    `config` answer; every other attribute is a call recorded, answering None."""

    def __init__(self, env: dict, settings: dict):
        self.env, self.name, self.dir = env, "data-mounts", str(PLUGIN)
        self._settings, self.calls = settings, []

    def config(self, key, default=None):
        self.calls.append(("config", (key, default), {}))
        return self._settings.get(key.lstrip("."), default)

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)

        def call(*args, **kwargs):
            self.calls.append((name, args, kwargs))
        return call

    def made(self) -> list:
        return [c for c in self.calls if c[0] != "config"]


def started(tmp_path, settings: dict, **env) -> Calls:
    """data-mounts' start hook, as register(api) hands it, run with a recording run; HOME and
    XDG_DATA_HOME in tmp_path."""
    hooks = {}

    class Api:
        def __getattr__(self, name):
            return lambda fn, *a, **k: hooks.setdefault(name, fn)
    load("plugins/data-mounts/plugin.py").register(Api())
    assert "on_start" in hooks, f"data-mounts registers no start hook: {sorted(hooks)}"
    home = tmp_path / "home"
    home.mkdir()
    run = Calls({"HOME": str(home), "RUN_ID": "abc123", "PROJECT_CONFIG_FILE": str(tmp_path / "project.json"),
                 **{k: str(v) for k, v in env.items()}}, settings)
    hooks["on_start"](run)
    return run


def read_only_of(call) -> bool:
    _, args, kwargs = call
    return kwargs["read_only"] if "read_only" in kwargs else args[1]


@pytest.mark.parametrize("settings, read_only", [({}, False), ({"readOnly": False}, False), ({"readOnly": True}, True),
                                                 ({"readOnly": "true"}, True)])
def test_DM_01_DM_02_data_mounts_asks_the_sandbox_service_for_data_with_pass_data_dir(tmp_path, settings, read_only):
    """DM-01, DM-02, SBX-09: data-mounts' hook calls run.pass_data_dir("/data", read_only) once, read_only
    true where readOnly is true, and calls nothing else of the plugin API that hands the sandbox a mount
    (no pass_volume, no sibling_pass: the sandbox service mounts it, in the siblings too)."""
    run = started(tmp_path, settings)
    asked = [c for c in run.made() if c[0] == "pass_data_dir"]
    assert len(asked) == 1, f"DM-01: data-mounts did not call run.pass_data_dir once: {run.made()}"
    _, args, kwargs = asked[0]
    target = kwargs.get("container_dir", args[0] if args else None)
    assert target == "/data", f"DM-01: pass_data_dir at {target!r}, not /data"
    assert read_only_of(asked[0]) is read_only, f"DM-02: readOnly {settings}: read_only {read_only_of(asked[0])!r}"
    others = [c for c in run.made() if c[0] in ("pass_volume", "sibling_pass")]
    assert others == [], f"DM-01: data-mounts mounts something itself: {others}"


@pytest.mark.parametrize("env", [{}, {"XDG_DATA_HOME": "xdg"}, {"REPO_URL": "https://github.com/me/my-repo.git"}])
def test_DM_01_data_mounts_passes_no_host_path_and_makes_no_directory(tmp_path, env):
    """DM-01, SVC-50: the hook passes no host path (no argument of any call names the data directory or
    anything under HOME or XDG_DATA_HOME) and makes no directory: nothing appears on the host."""
    env = {k: (str(tmp_path / v) if k == "XDG_DATA_HOME" else v) for k, v in env.items()}
    before = sorted(p for p in tmp_path.rglob("*"))
    run = started(tmp_path, {}, **env)
    after = sorted(p for p in tmp_path.rglob("*") if p != tmp_path / "home")
    assert after == [p for p in before if p != tmp_path / "home"], \
        f"DM-01, SVC-50: data-mounts made on the host: {sorted(set(after) - set(before))}"
    host_paths = [c for c in run.made() for a in (*c[1], *c[2].values())
                  if isinstance(a, str) and (a.startswith(str(tmp_path)) or "claude-sandbox/data" in a)]
    assert host_paths == [], f"DM-01: data-mounts passes a host path: {host_paths}"


# --- what is said of it: DM-05, SEC-20 ---------------------------------------------------------------------------------------------------

DESCRIPTION, README = json.loads((PLUGIN / "plugin.json").read_text())["description"], (REPO / "README.md").read_text()
OLD = "~/.local/share/claude-sandbox/data"  # where a project's data lay before step 5.1 of stage 5


def passages(text: str) -> list[str]:
    """A text's paragraphs and list items about a project's data, each in one line."""
    parts = [" ".join(p.split()) for p in re.split(r"\n\s*\n|\n(?=\s*(?:[-*] |\|))", text)]
    return [p for p in parts if re.search(r"/data\b", p) or "data-mounts" in p]


@pytest.mark.parametrize("text", [DESCRIPTION, README], ids=["the plugin's description", "the README"])
def test_DM_05_where_a_projects_data_lies_and_who_can_get_at_it_from_the_host_is_said(text):
    """DM-05: the plugin's description and the README say that a project's data lies in the stack's volume, that from the host nobody but root can put a file there or take one out, and that what lay in ~/.local/share/claude-sandbox/data before is copied in once, at the update."""
    said = " ".join(passages(text))
    assert re.search(r"\bvolume\b", said), f"DM-05: not said that it lies in the stack's volume: {said[:1500]}"
    assert re.search(r"\broot\b", said) and re.search(r"\bhost\b", said), f"DM-05: not said that from the host root alone gets at it: {said[:1500]}"
    assert OLD in said and re.search(r"\bcop(y|ied|ies)\b", said) and re.search(r"\bonce\b", said) and re.search(r"\bupdat", said), f"DM-05: not said that what lay in {OLD} is copied in once, at the update: {said[:1500]}"


def test_DM_03_the_description_does_not_say_that_the_data_lands_on_the_host():
    """DM-03, DM-05: what the agent writes is kept in the stack's volume and no longer lands on the host: the description does not say so."""
    assert not re.search(r"lands on (your|the) host|claude-sandbox/data/<project> on the host", DESCRIPTION), f"DM-03: {DESCRIPTION}"


def test_SEC_20_what_a_run_finds_in_the_data_and_when_to_switch_it_on_is_documented():
    """SEC-20: the plugin's description or the README says that each run of a project finds what any agent of an earlier run left in its data, and that the plugin should be switched on only where the user would let the agent have and change all of that."""
    said = " ".join([DESCRIPTION, *passages(README)])
    assert re.search(r"\b(earlier|previous) (run|session)", said) and re.search(r"\bagent", said), f"SEC-20: not said that a run finds what an earlier one's agent left: {said[:1500]}"
    assert re.search(r"\bonly (where|if|when)\b[^.]*\bagent\b[^.]*\b(have|read|see)\b[^.]*\bchange\b", said), f"SEC-20: not said where to switch it on: {said[:1500]}"
