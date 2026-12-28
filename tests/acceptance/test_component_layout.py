"""Each component stands on its own (REQUIREMENTS.md, "Components": CMP-01, CMP-02, CMP-12, CMP-14; "Tests in CI": CI-01, CI-55): what lies with it, that its
unit tests pass without the plugins, agents and drivers that it is not built on, that its tests take nothing of another's, that the compose file
has a driver's containers from its manifest, and that each service says its ops in its shared part.

What is built on what is .github/ci.py's to say, which reads it from the architecture check's rules and the manifests (CI-53)."""
import ast
import importlib.util
import json
import re
import shutil
import subprocess
import sys

import pytest

from support.harness import REPO

from acceptance.ci_tree import PAGES
from acceptance import architecture as arch
from acceptance.services import Daemon, prepare

_spec = importlib.util.spec_from_file_location("ci", REPO / ".github/ci.py")
ci = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci)

KINDS = ("plugins", "agents", "drivers")


def components() -> list:
    """CMP-01, from the tree."""
    def inside(folder, but=()):
        return [f"{folder}/{d.name}" for d in sorted((REPO / folder).iterdir()) if d.is_dir() and d.name not in ("tests", "__pycache__", *but)]
    return [*(c for kind in KINDS for c in inside(kind)), PAGES, *inside("src", ("services", "interfaces")), *inside("src/services"), *inside("src/interfaces")]


COMPONENTS = components()
SERVICES = [c for c in COMPONENTS if c.startswith("src/services/") and c != "src/services/interface"]


def tracked(under="") -> list:
    listed = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "--", under or "."], cwd=REPO, capture_output=True, text=True, check=True)
    return [f for f in listed.stdout.splitlines() if (REPO / f).is_file()]


# --- CMP-01, CMP-02, CI-01: what lies with a component -------------------------------------------------------------------------

@pytest.mark.parametrize("c", COMPONENTS)
def test_cmp_02_a_component_has_its_spec_its_readme_and_its_tests_beside_it(c):
    """CMP-02: beside its tests/ a README.md of its own and, where it has requirements, models or architecture of its own, a spec/ of these files and no other; CI-01: its tests split into unit/, integration/ and
    acceptance/, but for what they share and the pages' in a browser (CI-02)."""
    files = [f.removeprefix(f"{c}/") for f in tracked(c)]
    assert "README.md" in files, f"{c} has no README.md of its own"
    spec = [f for f in files if f.startswith("spec/")]
    other = [f for f in spec if not re.fullmatch(r"spec/((REQUIREMENTS|SECURITY|ARCHITECTURE)\.md|models/.+)", f)]
    assert not other, f"{c}/spec/ has besides: {other}"
    assert not (REPO / c / "spec").is_dir() or spec, f"{c}/spec/ holds none of them"
    apart = [f for f in files if re.search(r"^tests/.*test_[^/]*\.py$|^tests/.*\.test\.tsx?$", f) and not re.match(r"tests/(e2e/)?(unit|integration|acceptance)/", f)]
    assert any(f.startswith("tests/") for f in files) and not apart, f"{c}: tests outside unit/, integration/ and acceptance/: {apart}"


def test_ci_01_no_tests_lie_where_there_is_no_component():
    """CI-01, CMP-01: each component's beside it, those across components in the root's tests/, and the model check's; none for a folder of components."""
    apart = {f.split("/tests/")[0] for f in tracked() if "/tests/" in f and not f.startswith(("lab/", "tests/", "spec/")) and not any(f.startswith(f"{c}/tests/") for c in COMPONENTS)}
    assert not apart, f"tests of no component: {sorted(apart)}"


def test_cmp_01_ci_knows_the_components_there_are():
    assert sorted(ci.every_component(REPO)) == sorted(COMPONENTS)


# --- CMP-12: by itself -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("c", COMPONENTS)
def test_cmp_12_a_component_s_unit_tests_pass_without_what_it_is_not_built_on(c, tmp_path):
    """CMP-12, pytest's: in a copy of the repository without every plugin, agent and driver that is neither the component nor one that it is built on. The page
    test runner's take the npm packages of the pages, which no copy has: the page's type check and its imports hold them."""
    own = [f for f in tracked(f"{c}/tests/unit") if re.search(r"/test_[^/]*\.py$", f)]
    if not own:
        beside = c.rpartition("/")[0]
        assert beside not in ("src/services", "src/interfaces") or not (REPO / beside / "tests/unit").is_dir(), f"{c}'s unit tests are in {beside}/tests/unit, with those of others"
        pytest.skip(f"{c} has no unit tests of pytest's")
    below = {below for below, above in ci.built_on(REPO).items() if c in above}
    root = arch.copy_checkout(tmp_path / "copy")
    gone = [other for other in COMPONENTS if other.split("/")[0] in KINDS and other != c and other not in below]
    for other in gone:
        shutil.rmtree(root / other)
    for step in ("add", "-A"), ("commit", "-q", "-m", "a copy"):  # a run asks its checkout for its commit
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *step], cwd=root, check=True)
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=line", "-p", "no:cacheprovider", f"{c}/tests/unit"], cwd=root, capture_output=True, text=True, timeout=900)
    assert done.returncode == 0, f"without {len(gone)} plugins, agents and drivers:\n{done.stdout[-3500:]}{done.stderr[-1500:]}"


def shared_by(file: str) -> list:
    """What a test file takes from the tests of a component that is not its own: the modules it imports and the paths its code names (no comment, no docstring)."""
    own = ci.component(file) or ""
    tree = ast.parse((REPO / file).read_text())
    docstrings = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body and isinstance(n.body[0], ast.Expr)}
    said = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]
    said += [n.module.replace(".", "/") for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module]
    said += [a.name.replace(".", "/") for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    return sorted({c for c in COMPONENTS if c != own for text in said if re.search(rf"(?<![\w/-])({re.escape(c)}|{re.escape(c.removeprefix('src/'))})/tests\b", text)})


def test_cmp_12_no_test_of_a_component_takes_anything_from_the_tests_of_another():
    """CMP-12: what tests share is in tests/support/ and tests/stubs/, and what acceptance tests share in the root's tests/acceptance/."""
    found = {f: theirs for f in tracked() if f.endswith(".py") and "/tests/" in f and ci.component(f) and (theirs := shared_by(f))}
    assert not found, "\n".join(f"{f}: {', '.join(theirs)}" for f, theirs in found.items())


def test_cmp_12_there_is_a_stand_in_plugin_agent_and_driver_for_tests():
    """CMP-12: in tests/support/ or tests/stubs/, each with its manifest."""
    there = [f for f in tracked("tests") if f.startswith(("tests/support/", "tests/stubs/"))]
    lacking = [kind for kind in ("plugin", "agent", "driver") if not any(f.endswith(f"/{kind}.json") for f in there)]
    assert not lacking, f"no stand-in {lacking}: no manifest of one under tests/support/ or tests/stubs/"


# --- CMP-14: a driver's containers -------------------------------------------------------------------------------------------------

def containers(manifest: dict) -> list:
    """The names of the containers a driver's manifest has, whether `containers` maps each name to its container or lists them with a `name`."""
    its = manifest.get("containers", {})
    return list(its) if isinstance(its, dict) else [one["name"] for one in its]


def declaring() -> dict:
    return {d.parent.name: found for d in sorted((REPO / "drivers").glob("*/driver.json")) if (found := containers(json.loads(d.read_text())))}


def in_the_file(host, root) -> set:
    """The services of the compose file that install-host.sh of this checkout writes."""
    host.root()
    done = host.install_host(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    text = (host.compose / "compose.yml").read_text()
    return set(re.findall(r"^  ([a-z][a-z0-9-]*):", text[re.search(r"^services:", text, re.M).end():re.search(r"^networks:", text, re.M).start()], re.M))


def test_cmp_14_the_compose_file_has_the_containers_of_the_drivers_there_are(host, tmp_path):
    """CMP-14: a driver's containers come from the `containers` of its manifest: with each of these drivers gone from the checkout, those are gone from the
    file and every other is there."""
    wanted = declaring()
    assert wanted, "no driver's manifest declares `containers`"
    root = arch.copy_checkout(tmp_path / "copy")
    every = in_the_file(host, root)
    assert {name for its in wanted.values() for name in its} <= every, every
    for driver, its in wanted.items():
        shutil.move(root / "drivers" / driver, tmp_path / driver)
        assert in_the_file(host, root) == every - set(its), f"without the driver {driver}"
        shutil.move(tmp_path / driver, root / "drivers" / driver)


def test_cmp_14_neither_the_installers_nor_the_compose_file_s_template_names_a_plugin_an_agent_or_a_driver():
    """CMP-14: no list of their own. By a driver's containers and by each one's path."""
    names = {f"{kind}/{d.name}" for kind in KINDS for d in (REPO / kind).iterdir() if d.is_dir()}
    template = (REPO / "src/broker/compose.yml").read_text()
    said = {file: sorted(n for n in names if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", (REPO / file).read_text())) for file in ("install.sh", "install-host.sh", "src/broker/compose.yml", "src/broker/stack.py")}
    assert not {file: found for file, found in said.items() if found}, said
    assert declaring(), "no driver's manifest declares `containers`"
    own = {name for its in declaring().values() for name in its}
    assert not own & set(re.findall(r"^  ([a-z][a-z0-9-]*):", template, re.M)), "the template has containers that a driver's manifest declares"


# --- CI-55: a service's shared part -------------------------------------------------------------------------------------------------

BASE = {"hello", "ping", "open_run", "hold_run", "close_run", "forget_run"}  # what every service has of the service interface (SVC-15, SVC-35, SVC-36)


@pytest.mark.parametrize("c", SERVICES)
def test_ci_55_a_service_has_the_ops_that_its_shared_part_says(c, tmp_path):
    """CI-55: src/services/<name>/host/contract.py says its ops, `OPS`, by their names, and `declared(op)` each one's arguments, {name: its JSON type, or
    (type, False) where it may be left out}; the service's hello answers the same, but for what every service has."""
    assert (REPO / c / "host/contract.py").is_file(), f"{c} says nowhere apart what its ops are (host/contract.py): each change of it counts for all that is built on it"
    sys.path[:0] = [str(REPO / "src")]
    contract = importlib.import_module(f"services.{c.rpartition('/')[2]}.host.contract")
    folder = c.rpartition("/")[2]
    prepare(tmp_path, {})
    daemon = Daemon(tmp_path, name=folder.replace("_", "-"), folder=folder).start()
    try:
        with daemon.wire() as wire:
            ops = wire.call("hello")["ok"]["ops"]
    finally:
        daemon.stop()
    said = {op: {name: (kind, True) if isinstance(kind, str) else tuple(kind) for name, kind in contract.declared(op).items()} for op in contract.OPS}
    has = {op: {name: (a["type"], a["required"]) for name, a in its["args"].items()} for op, its in ops.items()}
    assert set(has) - set(said) <= BASE, f"ops that {c}'s shared part does not say: {sorted(set(has) - set(said) - BASE)}"
    assert {op: has.get(op) for op in said} == said


@pytest.mark.parametrize("c", SERVICES)
def test_ci_55_a_service_has_a_test_of_its_own_that_holds_its_ops_to_its_shared_part(c):
    """CI-55: one of its unit tests, which run with every change of it, names the requirement and its contract."""
    found = [f for f in tracked(f"{c}/tests/unit") if f.endswith(".py") and "CI-55" in (text := (REPO / f).read_text()) and "contract" in text]
    assert found, f"no unit test of {c} holds its ops to its shared part"
