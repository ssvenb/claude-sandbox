"""Nobody names a component that it is not built on (REQUIREMENTS.md, "Components": CMP-07 to CMP-10): `tests/unit/test_mentions.py`, run as CI runs it,
fails naming the file, the line and the component.

Read through the check itself, on a copy of this checkout (architecture.py) that Git tracks, made once for the module: with a plugin, an agent and a
driver of the test's own, whose names nothing here has, a file for each way to name one, one line at a number the test knows, and beside them files that may
name what they name, so the check is seen to fail on the first and to say nothing of the others in the same run. That it passes on this checkout is
CI's own check.

A setting's key counts as a name by itself where it is compound: where it has a capital letter, `_` or `-` after its first character (`burrowDepth`,
`burrow_depth`); a plain word (`depth`) counts in its plugin's section of the settings alone."""
from __future__ import annotations

import json
import re
import subprocess
import sys

from pathlib import Path

import pytest

from support.harness import REPO

from acceptance import architecture as arch

CHECK = "tests/unit/test_mentions.py"
PAGES = Path("web/").name
PLUGIN = {"title": "Quokka Finder", "description": "A stand-in.", "requiredEnv": ["QUOKKA_HOME"], "settings": [
    {"key": "burrowDepth", "type": "integer", "label": "Depth"}, {"key": "depth", "type": "integer", "label": "Depth"}, {"key": "lantern", "type": "string", "label": "Its light"},
    {"key": "tunnels", "type": "list", "items": {"type": "object", "fields": [{"key": "candle", "type": "string", "label": "A light in it"}]}, "label": "Tunnels"}]}
MANIFESTS = {
    "plugins/quokka/plugin.json": PLUGIN,
    "plugins/lantern/plugin.json": {"title": "Lantern", "description": "A stand-in whose name is an ordinary word.", "ordinaryWord": True},
    "plugins/candle/plugin.json": {"title": "Candle", "description": "Another.", "ordinaryWord": True},
    "plugins/wallaby/plugin.json": {"title": "Wallaby", "description": "A stand-in on a driver.", "builtOn": "drivers/numbat"},
    "agents/bilby/agent.json": {"name": "bilby", "title": "Bilby Mind", "description": "A stand-in."},
    "drivers/numbat/driver.json": {"name": "numbat", "description": "A stand-in.", "flags": [{"name": "--numbat-port", "value": "N", "help": "its port"}, {"name": "--burrow", "value": "N", "help": "its burrow"}],
                                   "launchers": [{"name": "numbat-dig", "command": "run.sh"}]},
}
CI, EXAMPLES = ".github", "examples"
SPECS = {"plugins/quokka": "QKA-01", "agents/bilby": "BLB-01", "drivers/numbat": "NMB-01", PAGES: "ZWB-01", CI: "ZCI-01", EXAMPLES: "ZEX-01"}

# What names a component: {id: (the file, the line, the component as the check is to name it)}. `#` begins a comment in all of them.
OFFENDING = {
    # each name there is (CMP-08), and how it is written (CMP-09)
    "a plugin's name": ("src/common/host/zz_name.py", "# as quokka does", "quokka"),
    "an agent's name": ("src/common/host/zz_agent.py", "# as bilby does", "bilby"),
    "a driver's name": ("src/common/host/zz_driver.py", "# as numbat does", "numbat"),
    "a plugin's path": ("src/common/host/zz_path.py", 'WHERE = "plugins/quokka"', "quokka"),
    "a path in the pages": ("src/common/host/zz_pages.py", f"# {PAGES}/src has it", PAGES),
    "a title": ("src/common/host/zz_title.py", "# the Quokka Finder", "quokka"),
    "an agent's title": ("src/common/host/zz_agents_title.py", "# the Bilby Mind", "bilby"),
    "a variable": ("src/common/host/zz_variable.py", 'HOME = "QUOKKA_HOME"', "quokka"),
    "a setting's key": ("src/common/host/zz_key.py", "# its burrowDepth", "quokka"),
    "a launcher": ("src/common/host/zz_launcher.py", "# numbat-dig starts it", "numbat"),
    "a flag": ("src/common/host/zz_flag.py", "# --numbat-port N", "numbat"),
    "a section of the settings": ("src/common/host/zz_section.py", '# plugins.quokka.depth', "quokka"),
    "a section, as jq has it": ("src/common/host/zz_jq.py", """# .plugins["quokka"].depth""", "quokka"),
    "an agent's section, as jq has it": ("src/common/host/zz_agents_jq.py", """# .agents["bilby"].model""", "bilby"),
    "a plugin's requirement": ("src/common/host/zz_id.py", "# (QKA-01)", "quokka"),
    "an agent's requirement": ("src/common/host/zz_agents_id.py", "# (BLB-01)", "bilby"),
    "a driver's requirement": ("src/common/host/zz_drivers_id.py", "# (NMB-01)", "numbat"),
    "the pages' requirement": ("src/common/host/zz_pages_id.py", "# (ZWB-01)", PAGES),
    "a requirement of CI's": ("src/common/host/zz_ci_id.py", "# (ZCI-01)", CI),
    "a requirement of the examples'": ("src/common/host/zz_examples_id.py", "# (ZEX-01)", EXAMPLES),
    "a requirement of CI's, in a test of the root's": ("tests/acceptance/test_zz_ci.py", "# (ZCI-01)", CI),
    "a requirement of CI's, in the root's documents": ("spec/zz_ci.md", "It is so (ZCI-01).", CI),
    "a requirement of CI's, in a plugin": ("plugins/quokka/zz_ci.py", "# (ZCI-01)", CI),
    # an ordinary word (CMP-09)
    "an ordinary word in quotes": ("src/common/host/zz_quoted.py", 'NAME = "lantern"', "lantern"),
    "an ordinary word in backticks": ("src/common/host/zz_backticks.py", "# see `lantern`", "lantern"),
    "an ordinary word before its kind": ("src/common/host/zz_before.py", "# the lantern plugin", "lantern"),
    "an ordinary word after its kind": ("src/common/host/zz_after.py", "# the plugin lantern", "lantern"),
    "an ordinary word's path": ("src/common/host/zz_ordinary_path.py", "# plugins/lantern", "lantern"),
    "a setting of its own, beside its kind": ("plugins/quokka/zz_lantern.py", "# the lantern plugin", "lantern"),
    "a setting of its own, by the path": ("plugins/quokka/zz_lantern_path.py", "# plugins/lantern", "lantern"),
    "a setting of another's": ("plugins/wallaby/zz_lantern.py", 'KEY = "lantern"', "lantern"),
    # each kind of file, the root's and a component's (CMP-07)
    "code": ("src/interfaces/driver/host/zz_code.py", 'def look(settings): return settings["quokka"]', "quokka"),
    "a docstring": ("src/services/interface/zz_docstring.py", '"""What quokka asks for."""', "quokka"),
    "a component's test": ("src/common/tests/unit/test_zz.py", "# with quokka on", "quokka"),
    "an acceptance test": ("src/common/tests/acceptance/test_zz.py", "# with quokka on", "quokka"),
    "a test across components": ("tests/integration/zz_across.py", "# with quokka on", "quokka"),
    "a component's requirements": ("src/common/spec/zz.md", "It is what quokka asks for.", "quokka"),
    "the root's documents": ("spec/zz.md", "It is what quokka asks for.", "quokka"),
    "a component's model": ("src/common/spec/models/zz/zz.smt2", "; what quokka asks for", "quokka"),
    "a file at the root": ("zz.md", "Switch quokka on.", "quokka"),
    "a shell script": ("src/common/container/zz.sh", "# with quokka", "quokka"),
    "a page": (f"{PAGES}/src/lib/zz.ts", "// with quokka", "quokka"),
    "what a model of the root's says besides": ("spec/models/zz-says/zz.smt2", "; what quokka asks for", "quokka"),
    "what its README says besides": ("spec/models/zz-says/README.md", "It is what quokka asks for.", "quokka"),
    "a test of the root's, whatever its name": ("tests/acceptance/test_example_zz.py", "# with quokka on", "quokka"),
    # who names whom
    "another plugin": ("plugins/wallaby/zz.py", "# as quokka does", "quokka"),
    "an agent that names a plugin": ("agents/bilby/zz.py", "# as quokka does", "quokka"),
    "a driver that names a plugin": ("drivers/numbat/zz.py", "# as quokka does", "quokka"),
    "a driver that names what is built on it": ("drivers/numbat/zz_above.py", "# as wallaby asks", "wallaby"),
    "a plugin that names an agent": ("plugins/quokka/zz.py", "# bilby alone can", "bilby"),
    "a plugin that names a driver it is not built on": ("plugins/quokka/zz_driver.py", "# numbat starts it", "numbat"),
    "an example that names CI, which it is not built on": ("examples/zz_ci.md", "It is so (ZCI-01).", CI),
}
# What names nobody, or may: {id: (the file, the line)}.
ALLOWED = {
    "a plugin itself": ("plugins/quokka/zz_itself.py", "# quokka, plugins/quokka, QUOKKA_HOME, burrowDepth (QKA-01)"),
    "a plugin's own test": ("plugins/quokka/tests/unit/test_zz.py", "# quokka, QKA-01"),
    "a plugin that is built on the driver": ("plugins/wallaby/zz_on_it.py", "# numbat, drivers/numbat, --numbat-port (NMB-01)"),
    "a longer word": ("src/common/host/zz_longer.py", "# quokkas, aquokka, quokka_like"),
    "a flag that is a plain word": ("src/common/host/zz_plain_flag.py", "# --burrow N"),
    "a setting's key that is a plain word": ("src/common/host/zz_plain_key.py", "# its depth"),
    "an ordinary word that is a setting of its own": ("plugins/quokka/zz_own_key.py", 'KEYS = ("lantern", "burrowDepth")  # `lantern`'),
    "an ordinary word that is a field of a setting of its own": ("plugins/quokka/zz_own_field.py", 'KEY = "candle"'),
    "an ordinary word in a sentence": ("src/common/host/zz_ordinary.py", "# by the light of a lantern"),
    "the project's own name": ("src/common/host/zz_project.py", "# claude-sandbox, claude-sandbox-zz, claude-sandbox:zz"),
    "the folder of the pages, and the word": ("src/common/host/zz_the_pages.py", f"# the {PAGES} UI, {PAGES}, the folder {PAGES}/"),
    "the folders of the components": ("src/common/host/zz_folders.py", "# plugins/<name>, agents/, a plugin, an agent's"),
    "an experiment": ("lab/zz/README.md", "quokka, bilby and numbat"),
    "a page of research": ("research/zz.md", "quokka, bilby and numbat"),
    "an example, built on every other but CI": ("examples/zz.md", "quokka, bilby and numbat (QKA-01, ZEX-01)"),
    "a test of the examples": ("examples/tests/acceptance/test_zz.py", "# quokka, bilby and numbat (QKA-01)"),
    "a workflow: CI is built on every other": (".github/workflows/zz.yml", "# with quokka (QKA-01, ZEX-01, ZCI-01)"),
    "a test of CI's": (".github/tests/acceptance/test_zz.py", f"# quokka, bilby, numbat and {PAGES}/src (QKA-01)"),
    "the place of CI and of the examples": ("src/common/host/zz_places.py", "# .github/ci.py, .github/workflows/tests.yml, examples/roles/, `examples/README.md`"),
    "what a model of the root's holds against each other": ("spec/models/zz-holds/zz.smt2", "(clause QKA-01@0123456789ab (= a b) (x yes))"),
    "its README, by the IDs": ("spec/models/zz-holds/README.md", "| QKA-01, BLB-01 | what digs |"),
    "the highest IDs": ("spec/models/ids.txt", "QKA-01"),
    "a plugin that names a service": ("plugins/quokka/zz_service.py", "# src/services/sandbox, the sandbox service"),
    "a test of the real ones together": ("tests/real/zz.py", "# quokka, bilby and numbat (QKA-01)"),
}


@pytest.fixture(scope="module")
def checkout(tmp_path_factory):
    """The copy with the stand-in components and every file above."""
    root = arch.copy_checkout(tmp_path_factory.mktemp("mentions"))
    for path, manifest in MANIFESTS.items():
        arch.write(root / path, json.dumps(manifest, indent=2) + "\n")
    for component, rid in SPECS.items():
        file = root / component / "spec/REQUIREMENTS.md"
        arch.write(file, (file.read_text() if file.exists() else "# Requirements\n\n## Work\n") + f"\n- **{rid}** It shall dig.\n")
    for path, line, *_ in [*OFFENDING.values(), *ALLOWED.values()]:
        arch.write(root / path, f"\n\n{line}\n")
    for lock in ("uv.lock", f"{PAGES}/package-lock.json"):  # a file of locks (CMP-07)
        (root / lock).write_text((root / lock).read_text() + "\n# quokka\n")
    readme = (root / "README.md").read_text()
    notes = readme.index("## Release notes")
    (root / "README.md").write_text(readme[:notes] + "- Switch quokka on.\n\n" + readme[notes:].rstrip("\n") + "\n- quokka was added.\n")
    requirements = root / "spec/REQUIREMENTS.md"
    text = requirements.read_text()
    row = re.search(r"^\| Who names whom .*\n\|[-|]+\|\n", text, re.M)
    assert row, "CMP-10's table of who names whom"
    requirements.write_text(text[:row.end()] + "| `drivers/numbat`: `quokka` | a stand-in's |\n" + text[row.end():].rstrip("\n") + "\n\nIt is what quokka asks for.\n")
    return root


def run_check(root) -> arch.Verdict:
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    assert (root / CHECK).is_file(), f"there is no {CHECK}: nothing checks who names whom (CMP-07)"
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-vv", "--tb=short", "-p", "no:cacheprovider", CHECK], cwd=root, capture_output=True, text=True, timeout=600)
    return arch.Verdict(done.returncode, done.stdout + done.stderr)


@pytest.fixture(scope="module")
def verdict(checkout):
    return run_check(checkout)


def naming(verdict, path, line=None) -> list:
    """The lines of the check's output that name the file, at that line where one is given."""
    return [said for said in verdict.out.splitlines() if re.search(rf"(?<![\w/.-]){re.escape(path)}" + (rf":{line}(?!\d)" if line else r"(?![\w.-])"), said)]


@pytest.mark.parametrize("key", OFFENDING)
def test_cmp_07_naming_a_component_one_is_not_built_on_fails_with_the_file_the_line_and_the_component(verdict, key):
    """CMP-07, CMP-08, CMP-09."""
    path, line, name = OFFENDING[key]
    assert verdict.code == 1, f"the check passes, though {path} says {line!r}"
    said = naming(verdict, path, 3)
    assert said, f"{path}:3 says {line!r}, and the check does not name it:\n{verdict.out[-3000:]}"
    assert any(re.search(rf"(?<!\w){re.escape(name)}\b", one.replace(path, "").replace(line, "")) for one in said), f"the component {name} is not named: {said}"


@pytest.mark.parametrize("key", ALLOWED)
def test_cmp_09_cmp_10_what_names_nobody_or_may_is_not_reported(verdict, key):
    """CMP-07 (what is not read), CMP-09 (what names none), CMP-10 (who may)."""
    path, line = ALLOWED[key]
    assert naming(verdict, *OFFENDING["a plugin's name"][:1], 3), "the check says nothing of what it is to find, so its silence here says nothing"
    assert not naming(verdict, path), f"{path} says {line!r}"


@pytest.mark.parametrize("lock", ["uv.lock", f"{PAGES}/package-lock.json"])
def test_cmp_07_a_lock_file_is_not_read(verdict, lock):
    assert naming(verdict, *OFFENDING["a plugin's name"][:1], 3) and not naming(verdict, lock)


def test_cmp_07_of_the_readme_the_release_notes_alone_are_not_read(checkout, verdict):
    lines = (checkout / "README.md").read_text().splitlines()
    above, notes = (n for n, line in enumerate(lines, 1) if "quokka" in line)
    assert naming(verdict, "README.md", above), "the README names a plugin above its release notes"
    assert not naming(verdict, "README.md", notes), "the release notes are the history: they may name a plugin"


def test_cmp_10_the_table_of_the_exceptions_may_name_whom_it_excepts(checkout, verdict):
    lines = (checkout / "spec/REQUIREMENTS.md").read_text().splitlines()
    table, below = (n for n, line in enumerate(lines, 1) if "quokka" in line)
    assert naming(verdict, "spec/REQUIREMENTS.md", below), "the root's requirements name a plugin below the table"
    assert not naming(verdict, "spec/REQUIREMENTS.md", table), "CMP-10's own table says whom it lets name whom"


def test_cmp_08_a_new_component_is_covered_without_a_change_of_the_check(checkout):
    """CMP-08: the check itself holds none of the names there are."""
    names = [d.name for kind in ("plugins", "agents", "drivers") for d in (REPO / kind).iterdir() if d.is_dir() and d.name != PAGES]
    assert (REPO / CHECK).is_file(), f"there is no {CHECK}"
    others = [n for n in names if re.search(rf"[\"'/]{re.escape(n)}[\"'/]", (REPO / CHECK).read_text())]
    # The exceptions of CMP-10 name two of them: the default agent, and what is one thing in three layers.
    default = re.search(r"^ARG AGENT=([\w-]+)$", (REPO / "Dockerfile").read_text(), re.M)[1]
    in_layers = {d.name for d in (REPO / "drivers").iterdir()} & {d.name for d in (REPO / "plugins").iterdir()}
    assert set(others) <= {default, *in_layers}, f"{CHECK} names {others}"


def test_cmp_10_an_exception_that_nothing_needs_any_more_fails_the_check(checkout):
    """CMP-10: the recipe's default agent is an exception; once the recipe has none, the exception is one too many."""
    file = checkout / "Dockerfile"
    was = file.read_text()
    assert "Dockerfile" not in "\n".join(naming(run_check(checkout), "Dockerfile")), "the recipe names more than its default agent"
    try:
        file.write_text(re.sub(r"^ARG AGENT=[\w-]+$", "ARG AGENT", was, flags=re.M))
        verdict = run_check(checkout)
        assert verdict.code == 1 and naming(verdict, "Dockerfile"), f"the exception for the Dockerfile is needed by nothing:\n{verdict.out[-2000:]}"
    finally:
        file.write_text(was)
