"""STK-41: what each of the sandbox's own images holds (src/orchestration/host/contents.py works it out, by what image-contents.json says of each) is what its containers' programs use, and
its Python packages (its group in pyproject.toml) are those that this code imports. It is looked at here another way than it is worked out: not from the programs on, but file by file, by what is left over
and what leads nowhere. What the real images have: tests/real/acceptance/stack/test_stack.py."""
from __future__ import annotations

import ast
import importlib.metadata as metadata
import json
import re
import shutil
import sys
import tomllib

import pytest
import yaml
from support.harness import REPO

from interfaces.driver.host import catalog
from orchestration.host import contents, image as images, stack

DESCRIBED = contents.described()
IMAGES = list(DESCRIBED)


def held(image: str) -> tuple[set[str], set[str]]:
    """(the files the image holds, those of them that its programs, a plugin's or an agent's code included, are or may load: the services' have the plugins and the agents as data)."""
    files = set(contents.files(REPO, image))
    return files, {f for f in files if f.endswith(".py") and not ("builds" in DESCRIBED[image] and ("/container/" in f or f.startswith(("plugins/", "agents/"))))}


def programs(image: str, files: set[str]) -> set[str]:
    """What the image's containers start: by the compose file's template, the drivers' manifests and image-contents.json."""
    template = (REPO / "src/broker/compose.yml").read_text()
    found = {f for p in DESCRIBED[image]["starts"] for f in files if contents.fits(p).fullmatch(f)}
    for f in REPO.glob("drivers/*/driver.json"):
        found |= {f"drivers/{f.parent.name}/{c['command'][0]}" for c in json.loads(f.read_text()).get("containers", {}).values() if "image" not in c and DESCRIBED[image].get("drivers")}
    file = yaml.safe_load(template)  # and what root's program starts in a container beside its own program (CFG-30, CFG-31)
    found |= {program for which in ("exports", "imports") for container, program in file[f"x-claude-sandbox-{which}"].items() if file["services"][container]["image"] == image}
    assert found and found <= files, f"STK-41: {image} lacks its own programs {sorted(found - files)}"
    named = set(re.findall(r"/opt/claude-sandbox/([\w/.-]+)", template))
    assert found & named, f"the check itself: the template starts nothing of {image}"
    return found | {f for f in files if f.startswith(("plugins/", "agents/")) and f.endswith(".py")}


def imports(path: str, program: bool) -> set[str]:
    """The modules a file imports, by their whole names and, of `from a import b`, a.b too; without what it does only as a program itself where it is none."""
    tree = ast.parse((REPO / path).read_text())
    left = {id(n) for top in tree.body if not program and isinstance(top, ast.If) and "__name__" in ast.unparse(top.test) for n in ast.walk(top)}
    found, package = set(), path.removeprefix("src/").split("/")[:-1]
    for n in ast.walk(tree):
        if id(n) in left:
            continue
        if isinstance(n, ast.Import):
            found |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            of = ".".join([*package[:len(package) - n.level + 1], *([n.module] if n.module else [])]) if n.level else n.module
            found |= {of, *(f"{of}.{a.name}" for a in n.names)}
    return found


def file_of(module: str, files: set[str], near: set[str]) -> str | None:
    """The file of that module: among the core's, or beside whoever imports it."""
    at = module.replace(".", "/")
    return next((f for top in ("src", "src/broker", *near) for f in (f"{top}/{at}.py", f"{top}/{at}/__init__.py") if f in files), None)


def is_ours(module: str, path: str, files: set[str]) -> bool:
    """Whether a module that this file imports is the checkout's: a file, what one has in it, or a folder."""
    tops = ("src", "src/broker", *folders(path))
    return any(file_of(m, files, folders(path)) for m in (module, module.rpartition(".")[0]) if m) or any(f.startswith(f"{top}/{module.replace('.', '/')}/") for top in tops for f in files)


def folders(path: str) -> set[str]:
    """Where a driver's, a plugin's or an agent's file finds modules of its own by their bare names."""
    parts = path.split("/")[:-1]
    return set() if parts[0] == "src" else {"/".join(parts[:n]) for n in range(2, len(parts) + 1)}


@pytest.mark.parametrize("image", IMAGES)
def test_STK_41_an_image_lacks_no_file_that_its_code_uses(image):
    files, code = held(image)
    starts = programs(image, files)
    everything = {f.relative_to(REPO).as_posix() for top in ("src", "drivers", "plugins", "agents") for f in (REPO / top).rglob("*.py") if "tests" not in f.parts}
    wrong = [f"{image} lacks {there}, which {path} imports" for path in sorted(code) for module in sorted(imports(path, path in starts))
             if (there := file_of(module, everything, folders(path))) is not None and there not in files]
    assert not wrong, "STK-41:\n  " + "\n  ".join(wrong)


@pytest.mark.parametrize("image", IMAGES)
def test_STK_41_an_image_holds_no_file_that_nothing_of_it_uses(image):
    files, code = held(image)
    starts = programs(image, files)
    used = {file_of(module, files, folders(path)) for path in code for module in imports(path, path in starts)}
    texts = {n.value for path in code for n in ast.walk(ast.parse((REPO / path).read_text())) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    taken = {f"{f.rpartition('/')[0]}/{t}" for f in files if f.endswith(("/plugin.json", "/agent.json")) for t in re.findall(r'"keysFrom":\s*\[\s*"([^"]+)"', (REPO / f).read_text())}
    table = [contents.fits(p) for p in DESCRIBED[image].get("holds", ())]
    recipe = (REPO / DESCRIBED[image]["builds"]).read_text() if "builds" in DESCRIBED[image] else ""
    copied = tuple(w for line in recipe.replace("\\\n", " ").splitlines() if line.startswith("COPY") and "--from" not in line for w in line.split()[1:-1])
    left = [f for f in sorted(files) if f not in used | starts | taken and not f.endswith("/__init__.py") and not any(p.fullmatch(f) for p in table) and f not in (DESCRIBED[image].get("builds"), ".dockerignore")
            and not any(f == c or f.startswith(f"{c}/") for c in copied) and (f.endswith(".py") or not any(f.endswith(f"/{t}") for t in texts if "." in t))]
    assert not left, f"STK-41: nothing of {image} uses {left}"


def test_STK_38_each_plugin_and_agent_is_in_the_catalog_of_the_drivers_image(tmp_path, monkeypatch, caplog):
    """The web UI's forms are made from what this image has: a plugin whose manifest names a file that is not there is left out of them."""
    [drivers] = [image for image in IMAGES if DESCRIBED[image].get("drivers")]
    for file in held(drivers)[0]:
        if file.startswith(("plugins/", "agents/")):
            (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / file, tmp_path / file)
    monkeypatch.setattr(catalog, "plugin_root", lambda: tmp_path / "plugins")
    monkeypatch.setattr(catalog, "agent_root", lambda: tmp_path / "agents")
    assert [name for name, _ in catalog.plugins()] == sorted(f.parent.name for f in REPO.glob("plugins/*/plugin.json")), f"STK-38: {caplog.text}"
    assert [name for name, _ in catalog.agents()] == sorted(f.parent.name for f in REPO.glob("agents/*/agent.json")), f"STK-38: {caplog.text}"


def test_STK_41_what_a_program_of_the_sandboxs_starts_beside_itself_is_in_the_runs_image():
    """The driver interface starts its jobs, a run's process and a run's executor by their files' names: in that image alone (STK-38)."""
    [runs] = [image for image in IMAGES if DESCRIBED[image].get("hostPackages")]
    files, code = held(runs)
    named = {f"{path.rpartition('/')[0]}/{n.value}" for path in code if path.startswith("src/") for n in ast.walk(ast.parse((REPO / path).read_text()))
             if isinstance(n, ast.Constant) and isinstance(n.value, str) and re.fullmatch(r"\w+\.py", n.value) and (REPO / path).with_name(n.value).is_file()}
    assert named and named <= programs(runs, files), f"STK-41: {runs} lacks among its programs {sorted(named - programs(runs, files))}"
    from services.sandbox.host import contained
    assert {p.relative_to(REPO).as_posix() for p in (contained.HOLDER, contained.PROGRAM)} <= programs(runs, files), "STK-41: what the sandbox service starts in a run's containers"


# --- the Python packages -------------------------------------------------------------------------------------------------

def plain(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def group(image: str) -> list[str]:
    """The packages that the image's group names, with whatever each image has besides."""
    asked = tomllib.loads((REPO / "pyproject.toml").read_text())["dependency-groups"][DESCRIBED[image]["target"]]
    return [plain(re.match(r"[\w.-]+", one)[0]) for one in asked]


def provides(package: str) -> set[str]:
    """The modules of an installed package, by their whole names."""
    return {str(f).removesuffix(".py").removesuffix("/__init__").replace("/", ".") for f in metadata.files(package) or () if str(f).endswith(".py")}


def needs(packages: list[str]) -> set[str]:
    """These with all that they need."""
    found, looking = set(), list(packages)
    while looking:
        if (one := looking.pop()) not in found:
            try:
                looking += [plain(re.match(r"[\w.-]+", r)[0]) for r in metadata.requires(one) or ()]
                found.add(one)
            except metadata.PackageNotFoundError:  # an extra's, or another platform's
                pass
    return found


@pytest.mark.parametrize("image", IMAGES)
def test_STK_41_an_image_has_the_python_packages_that_its_code_imports_and_no_other(image):
    files, code = held(image)
    asked = {}
    for path in code:
        for module in imports(path, True):
            if module.split(".")[0] not in sys.stdlib_module_names and not is_ours(module, path, files):
                asked.setdefault(module, path)
    unneeded = [package for package in group(image) if not provides(package) & asked.keys()]
    assert not unneeded, f"STK-41: no code of {image} imports the package {', '.join(unneeded)}"
    there = {module for package in needs(group(image)) for module in provides(package)}
    lacking = {module: path for module, path in asked.items() if module not in there and module.rpartition(".")[0] not in there}
    assert not lacking, f"STK-41: {image} has no package of {lacking}"


def test_INST_134_the_code_in_the_services_image_gives_an_agents_image_the_digest_the_checkout_does(tmp_path):
    """The sandbox service builds the agents' images from there."""
    stack.lay_out(REPO, tmp_path, "claude-sandbox-services")
    assert images.inputs(tmp_path / "checkout", ["A=1"]) == images.inputs(REPO, ["A=1"])
