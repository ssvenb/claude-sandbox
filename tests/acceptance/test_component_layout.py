"""Each component stands on its own (REQUIREMENTS.md, "Components": CMP-01, CMP-02, CMP-12, CMP-14, CMP-20 to CMP-22; SVC-89): what lies with it, what is built on it, that its
unit tests pass without the plugins, agents and drivers that it is not built on, that its tests take nothing of another's, that the compose file
has a driver's containers from its manifest, and that each service says its ops in its shared part and has a unit test that holds them to it.

What is built on what is .github/ci.py's to say, which reads it from the architecture check's rules and the manifests (CMP-22)."""
import ast
import importlib.util
import json
import re
import shutil
import subprocess
import sys

import pytest

from support.harness import REPO

from acceptance import architecture as arch
from acceptance.installers import PAGES
from acceptance.services import Daemon, prepare

_spec = importlib.util.spec_from_file_location("ci", REPO / ".github/ci.py")
ci = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci)

KINDS = ("plugins", "agents", "drivers")
CI, EXAMPLES = ".github", "examples"


def components() -> list:
    """CMP-01, from the tree."""
    def inside(folder, but=()):
        return [f"{folder}/{d.name}" for d in sorted((REPO / folder).iterdir()) if d.is_dir() and d.name not in ("tests", "__pycache__", *but)]
    return [*(c for kind in KINDS for c in inside(kind)), PAGES, CI, EXAMPLES, *inside("src", ("services", "interfaces")), *inside("src/services"), *inside("src/interfaces")]


COMPONENTS = components()
SERVICES = [c for c in COMPONENTS if c.startswith("src/services/") and c != "src/services/interface"]


def tracked(under="") -> list:
    listed = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "--", under or "."], cwd=REPO, capture_output=True, text=True, check=True)
    return [f for f in listed.stdout.splitlines() if (REPO / f).is_file()]


# --- CMP-01, CMP-02, CMP-20, CMP-21: what lies with a component -------------------------------------------------------------------------

@pytest.mark.parametrize("c", COMPONENTS)
def test_cmp_02_a_component_has_its_spec_its_readme_and_its_tests_beside_it(c):
    """CMP-02: beside its tests/ a README.md of its own and, where it has requirements, models or architecture of its own, a spec/ of these files and no other; CMP-20: its tests split into unit/, integration/ and
    acceptance/, but for what they share and the pages' in a browser (CMP-21). CI's has no README.md: GitHub would show it on the repository's front page in place of the root's."""
    files = [f.removeprefix(f"{c}/") for f in tracked(c)]
    assert ("README.md" in files) is (c != CI), f"{c} has {'a' if c == CI else 'no'} README.md of its own"
    spec = [f for f in files if f.startswith("spec/")]
    other = [f for f in spec if not re.fullmatch(r"spec/((REQUIREMENTS|SECURITY|ARCHITECTURE)\.md|models/.+)", f)]
    assert not other, f"{c}/spec/ has besides: {other}"
    assert not (REPO / c / "spec").is_dir() or spec, f"{c}/spec/ holds none of them"
    apart = [f for f in files if re.search(r"^tests/.*test_[^/]*\.py$|^tests/.*\.test\.tsx?$", f) and not re.match(r"tests/(e2e/)?(unit|integration|acceptance)/", f)]
    assert any(f.startswith("tests/") for f in files) and not apart, f"{c}: tests outside unit/, integration/ and acceptance/: {apart}"


def test_cmp_20_no_tests_lie_where_there_is_no_component():
    """CMP-20, CMP-01: each component's beside it, those across components in the root's tests/, and the model check's; none for a folder of components."""
    apart = {f.split("/tests/")[0] for f in tracked() if "/tests/" in f and not f.startswith(("lab/", "tests/", "spec/")) and not any(f.startswith(f"{c}/tests/") for c in COMPONENTS)}
    assert not apart, f"tests of no component: {sorted(apart)}"


def test_cmp_20_cmp_21_the_root_s_tests_are_split_as_a_component_s_are():
    """CMP-20: those across components into unit/, integration/ and acceptance/, and those that run the real ones together in real/; CMP-21: the image's in e2e/, and the pages' in a browser in their own e2e/, each with its acceptance tests in an acceptance/ folder there."""
    files = [f for f in tracked("tests") if re.search(r"/test_[^/]*\.py$", f)]
    apart = [f for f in files if not re.match(r"tests/(unit|integration|acceptance|real|e2e)/", f)]
    assert files and not apart, f"tests of the root's outside these: {apart}"
    for folder in ("tests/e2e", f"{PAGES}/tests/e2e"):
        assert [f for f in tracked(folder) if re.search(r"/test_[^/]*\.py$", f)] and [f for f in tracked(f"{folder}/acceptance") if re.search(r"/test_[^/]*\.py$", f)], f"CMP-21: {folder}"


def test_cmp_01_ci_knows_the_components_there_are():
    assert sorted(ci.every_component(REPO)) == sorted(COMPONENTS)


# --- CMP-22: what is built on what ------------------------------------------------------------------------------------------------

def test_cmp_22_ci_is_built_on_every_other_component_and_the_examples_on_every_one_but_ci():
    """CMP-22: by ARCHITECTURE.md's rules as tests/unit/test_architecture.py has them (its `allowed(user, used)`, for `.github` and `examples`), and nothing is built on CI, nor anything but CI on the examples."""
    on = ci.built_on(REPO)
    assert on[CI] == set() and on[EXAMPLES] == {CI}, f"on {CI}: {sorted(on[CI])}, on {EXAMPLES}: {sorted(on[EXAMPLES])}"
    others = [c for c in COMPONENTS if c not in (CI, EXAMPLES)]
    lacking = {c: sorted({CI, EXAMPLES} - on[c]) for c in others if not {CI, EXAMPLES} <= on[c]}
    assert not lacking, f"not built on them: {lacking}"


def test_cmp_22_what_is_built_on_the_others_is_as_it_was():
    """CMP-22, but for the two above: on a plugin, an agent, the pages' folder and a driver none, or what its manifest or the plugin's says; on the driver interface each driver."""
    on = {c: its - {CI, EXAMPLES} for c, its in ci.built_on(REPO).items()}
    read = {c: json.loads((REPO / c / f"{c.split('/')[0][:-1]}.json").read_text()) for c in COMPONENTS if c.split("/")[0] in KINDS}
    wanted = {c: {p for p, its in read.items() if its.get("builtOn") == c} | ({PAGES} if read[c].get("pages") else set()) for c in read}
    assert {c: on[c] for c in read} == wanted and on[PAGES] == set()
    drivers = {c for c in read if c.startswith("drivers/")}
    assert on["src/interfaces/driver"] == drivers.union(*(wanted[d] for d in drivers))
    assert on["src/common"] == {c for c in COMPONENTS if c not in ("src/common", CI, EXAMPLES)}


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
    if own in (CI, EXAMPLES):  # whose tests say of paths which tests CI runs and who may push there: of theirs what loads a file counts alone
        loading = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) in ("load", "import_module", "spec_from_file_location")]
    else:
        loading = [tree]
    said = [n.value for part in loading for n in ast.walk(part) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]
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
    """The services of the compose file's template as install-host.sh of this checkout renders it, beside root's stack.py: with those that the file itself has with an option alone (STK-02)."""
    host.root()
    done = host.install_host(root=root)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (host.compose / "compose.yml").is_file(), done.stdout + done.stderr
    text = (host.broker / "compose.yml").read_text()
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


# --- SVC-89: a service's shared part -------------------------------------------------------------------------------------------------

BASE = {"hello", "ping", "open_run", "hold_run", "close_run", "forget_run"}  # what every service has of the service interface (SVC-15, SVC-35, SVC-36)


@pytest.mark.parametrize("c", SERVICES)
def test_svc_89_a_service_has_the_ops_that_its_shared_part_says(c, tmp_path):
    """SVC-89: src/services/<name>/host/contract.py says its ops, `OPS`, by their names, and `declared(op)` each one's arguments, {name: its JSON type, or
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


# What parts a service's ops from what its contract says, each a change of one of the two: {what the contract then has: (the file, the change)}.
APART = {"an op more": ("contract.py", lambda text: text + '\n\nOPS = {**OPS, "zz_new": {}}\n'), "an op less": ("contract.py", lambda text: text + "\n\nOPS = dict([*OPS.items()][1:])\n"),
         "arguments that the service's ops lack": ("daemon.py", lambda text: re.sub(r'args=contract\.declared\("\w+"\)', "args={}", text))}


@pytest.fixture(scope="module")
def copy(tmp_path_factory):
    return arch.copy_checkout(tmp_path_factory.mktemp("contracts"))


@pytest.mark.parametrize("c", SERVICES)
def test_svc_89_a_service_has_a_unit_test_of_its_own_that_fails_where_its_ops_are_not_what_its_shared_part_says(copy, c):
    """SVC-89: the unit tests of the service's own that name the requirement pass as the checkout has them, and fail where its contract says an op more or one less than the service has, or arguments that its ops lack."""
    own = [f for f in tracked(f"{c}/tests/unit") if f.endswith(".py") and "SVC-89" in (REPO / f).read_text()]
    assert own, f"no unit test of {c} names SVC-89"

    def run():
        return subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "--tb=line", "-p", "no:cacheprovider", *own], cwd=copy, capture_output=True, text=True, timeout=300)
    done = run()
    assert done.returncode == 0, f"as it is: {done.stdout[-1500:]}"
    for what, (name, change) in APART.items():
        file = copy / c / "host" / name
        was = file.read_text()
        assert change(was) != was, f"the check itself: nothing to change in {name}"
        try:
            file.write_text(change(was))
            assert run().returncode == 1, f"{c}: its contract has {what}, and its own unit tests pass"
        finally:
            file.write_text(was)
