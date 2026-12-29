"""What each of the sandbox's own images holds of a checkout's code (STK-38, STK-41): worked out from the code, not a directory each, so that an image has what its containers' programs use and nothing beside it.

    files(root, image)    the paths, from `root`, of what the image has of it, as image-contents.json beside this describes it:
        starts            its containers' programs, by patterns; whatever these import is in it, wherever in a file, and what that imports. What a file does only as a program itself
                          (`if __name__ == "__main__":`) counts for a program alone
        drivers           and those of each driver's containers that have no image of their own, by the drivers' manifests (CMP-14)
        paths             folders in which its code finds modules by their bare names, beside src and the program's own
        holds             data, by patterns; of a Python file among it what it imports is there too, and of a manifest the files that its settings name in `keysFrom`
        builds            a recipe, with .dockerignore and all it copies: what the sandbox service builds the agents' images from (INST-134)
    A file that is no code (a manifest, a list) goes with the code that has its name in a text.

What .dockerignore leaves out is in none: tests, documents, secrets (CMP-13). The standard library alone."""
from __future__ import annotations

import ast
import json
import os
import re
from pathlib import Path

from .docker import ignore_rules, ignored
from .image import copied

DESCRIBED = Path(__file__).with_name("image-contents.json")
FOLDERS = ("src", "drivers", "plugins", "agents")
DATA = re.compile(r"[\w./-]*[\w-]\.(?!py$)\w+")  # a text that may be a file's name


def described() -> dict:
    """{image: what image-contents.json says of it}."""
    return json.loads(DESCRIBED.read_text())


def tree(root: Path) -> list[str]:
    """Every file of the checkout that an image may have; a link counts as what it is."""
    rules, found = ignore_rules((root / ".dockerignore").read_text()), [f for f in ("Dockerfile", ".dockerignore") if (root / f).is_file()]
    for folder in FOLDERS:
        source = (root / folder).resolve()
        for top, folders, names in os.walk(source):
            under = (Path(folder) / Path(top).relative_to(source)).as_posix()
            links = [f for f in folders if os.path.islink(os.path.join(top, f))]
            folders[:] = [f for f in folders if f not in links and not ignored(f"{under}/{f}", rules)]
            found += [path for f in (*names, *links) if not ignored(path := f"{under}/{f}", rules)]
    return sorted(found)


def fits(pattern: str) -> re.Pattern:
    """A pattern as a glob has it: `*` within a name, `**` whatever is below."""
    return re.compile(re.escape(pattern).replace(r"\*\*", ".*").replace(r"\*", "[^/]*"))


def as_a_program(node) -> bool:
    """Whether that is what a file does only as a program itself."""
    return isinstance(node, ast.If) and any(isinstance(n, ast.Name) and n.id == "__name__" for n in ast.walk(node.test))


def named(text: str, program: bool) -> tuple[list[tuple[int, str]], set[str]]:
    """(the modules a Python file imports, each with its level; the texts in it that may be a file's name)."""
    tree_ = ast.parse(text)
    imports, texts, said = [], set(), set()
    looking = [n for n in tree_.body if program or not as_a_program(n)]
    while looking:
        n = looking.pop()
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):  # a docstring
            said.add(id(n.value))
        if isinstance(n, ast.Import):
            imports += [(0, a.name) for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            imports += [(n.level, n.module or ""), *((n.level, f"{n.module}.{a.name}" if n.module else a.name) for a in n.names)]
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in said and DATA.fullmatch(n.value):
            texts.add(n.value)
        looking += ast.iter_child_nodes(n)
    return imports, texts


def module(name: str, tops, there: set[str]) -> set[str]:
    """The files of a module of ours, with those of the packages it is in; none for any other."""
    parts = name.split(".")
    for top in tops:
        at = "/".join([top, *parts])
        if found := {f for f in (f"{at}.py", f"{at}/__init__.py") if f in there}:
            return found | {f for n in range(1, len(parts)) if (f := "/".join([top, *parts[:n], "__init__.py"])) in there}
    return set()


def used(root: Path, programs, paths, there: set[str]) -> set[str]:
    """What these programs use: themselves, whatever is imported from them on, and the data that these have the names of."""
    found, looking = set(programs), [(p, (p.rpartition("/")[0], "src", *paths)) for p in programs]
    programs = set(programs)
    while looking:
        path, tops = looking.pop()
        imports, texts = named((root / path).read_text(), path in programs)
        new = set()
        for level, name in imports:
            if level:
                above = path.split("/")[1:-level]  # from the package it is in: src/a/b/c.py is in a.b
                name = ".".join(filter(None, [*above, name]))
            new |= module(name, tops, there)
        whose = "src/" if path.startswith("src/") else "/".join(path.split("/")[:2]) + "/"
        new |= {f for f in there if f.startswith(whose) and "/container/" not in f and any(f.endswith(f"/{text}") for text in texts)}
        looking += [(f, tops) for f in new - found if f.endswith(".py")]
        found |= new
    return found


def keys_from(manifest: Path) -> set[str]:
    """The files, from the manifest's folder, whose keys its settings take (`keysFrom`): without them nobody can read it whole."""
    found, looking = set(), [json.loads(manifest.read_text())]
    while looking:
        its = looking.pop()
        if isinstance(its, dict) and isinstance(its.get("keysFrom"), list):
            found.add(str(its["keysFrom"][0]))
        looking += its.values() if isinstance(its, dict) else its if isinstance(its, list) else ()
    return found


def files(root: Path, image: str) -> list[str]:
    its, there = described()[image], set(tree(root))
    of = lambda patterns: {f for p in patterns for f in there if fits(p).fullmatch(f)}  # noqa: E731
    programs, holds = of(its["starts"]), of(its.get("holds", ()))
    for file in [f for f in holds if fits("*/*/*.json").fullmatch(f) and f.endswith(("/plugin.json", "/agent.json"))]:
        holds |= {f"{file.rpartition('/')[0]}/{one}" for one in keys_from(root / file)} & there
    if its.get("drivers"):
        for file in of(["drivers/*/driver.json"]):
            own = [c["command"][0] for c in json.loads((root / file).read_text()).get("containers", {}).values() if "image" not in c]
            programs |= {f"{file.rpartition('/')[0]}/{program}" for program in own}
    if recipe := its.get("builds"):
        holds |= {recipe, ".dockerignore"} & there | {f for f in there for c in copied(root / recipe) if f == c or f.startswith(f"{c.rstrip('/')}/")}
        code = set()  # no program of the image runs or loads it
    else:
        code = {f for f in holds if f.endswith(".py")}
    return sorted(holds | used(root, programs | code, its.get("paths", ()), there))
