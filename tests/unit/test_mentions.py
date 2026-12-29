"""Nobody names a component that it is not built on (REQUIREMENTS.md, "Components": CMP-07 to CMP-10): every tracked file is read, comments, documents, models and tests
too, for the names that the repository itself gives its plugins, agents, drivers, the pages, its CI and the examples (CMP-08), and each found where it may not be is named
by its file, its line and the component. There is no list of what is still to be cleared; what may name another all the same is EXCEPTIONS, and one that nothing
needs any more fails the check too."""
from __future__ import annotations

import importlib.util
import posixpath
import re
import subprocess
import tomllib
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import pytest
from support.harness import REPO

_spec = importlib.util.spec_from_file_location("ci", REPO / ".github/ci.py")
ci = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci)

UNREAD = ("lab/", "research/")
LOCKS = ("uv.lock", "package-lock.json")
PROJECT = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["name"]
IMAGE = re.search(r'^REPOSITORY = "([\w-]+)"', (REPO / "src/orchestration/host/image.py").read_text(), re.M)[1]  # what the sessions' images are called
OWN_NAME = re.compile(rf"(?<!\w)(?:{re.escape(PROJECT)}[\w-]*|{re.escape(IMAGE)}(?![\w-]))")  # names none (CMP-09)
ID = re.compile(r"(?<![\w-])[A-Z]+-\d+(?!\d)")
REQUIREMENT = re.compile(r"^- \*\*([A-Z]+-\d+)\*\*", re.M)
HEADING = re.compile(r"(#{1,6}) +(.*?)\s*$")


# --- the names there are (CMP-08) and how they are written (CMP-09) -------------------------------------------------------

def compound(word: str) -> bool:
    """Whether it has a capital letter, `_` or `-` after its first character."""
    return bool(re.search(r"(?<=.)[A-Z_-]", word))


def declared(manifest: dict) -> dict[str, set[str]]:
    """The names a manifest has for its component: its title, its launchers and variables as words, and of its flags and its settings' keys those that are
    compound, since a plain word (`command`, `--port`) is no name by itself."""
    settings = [s for s in manifest.get("settings", []) if isinstance(s, dict)]
    kinds = [k for s in settings for k in s.get("kinds", {}).values()]
    variables = [*manifest.get("requiredEnv", []), *(one.get("env") for one in [*settings, *kinds]), *(v for one in [*settings, *kinds] for v in one.get("fills", {}).values())]
    keys = [s["key"] for s in settings if compound(s.get("key", ""))]
    return {"words": {manifest.get("title"), *(one["name"] for one in manifest.get("launchers", []))}, "exact": {*variables, *keys}, "flags": {f["name"] for f in manifest.get("flags", []) if compound(f["name"].removeprefix("--"))}}


@dataclass
class Names:
    """What names which components: a name written as such, the ID of a requirement, or what only a longer form of it names (a path, an ordinary word)."""
    words: dict[str, set[str]]
    ids: dict[str, str]
    forms: list[tuple[re.Pattern, str, tuple]]  # each with the texts of which a line that has it has one
    declared: frozenset  # the names made of the project's own that a manifest declares
    keys: dict[str, set[str]]  # of each component the keys of its settings and of their fields: there such a word in quotes is its own (CMP-09)

    def within(self, text: str) -> "Names":
        """Of these names those that a text has at all: few, so each of its lines is looked at for few."""
        has = {w: its for w, its in self.words.items() if w in text}
        return Names(has, self.ids, [form for form in self.forms if any(m in text for m in form[2])], self.declared, self.keys)

    @cached_property
    def any(self) -> re.Pattern:
        longest_first = sorted(self.words, key=len, reverse=True)
        return re.compile("|".join(rf"(?<!\w)(?<!--){re.escape(w)}(?!\w)" if not w.startswith("--") else rf"(?<![\w-]){re.escape(w)}(?![\w-])" for w in longest_first) or r"(?!)")

    def of(self, line: str) -> dict[str, set[str]]:
        """{what is written there: the components it names, one of which it is}."""
        found = {}
        text = OWN_NAME.sub(lambda m: m[0] if m[0] in self.declared else " " * len(m[0]), line) if PROJECT in line or IMAGE in line else line
        for m in self.any.finditer(text):
            found.setdefault(m[0], set()).update(self.words[m[0]])
        for m in ID.finditer(text):
            if m[0] in self.ids:
                found.setdefault(m[0], set()).add(self.ids[m[0]])
        for form, component, _ in self.forms:
            if m := form.search(text):
                found.setdefault(m[0].strip(), set()).add(component)
        return found


def keys(settings) -> set[str]:
    """The keys of these settings and of their fields, however deep."""
    inner = [one for s in settings for one in (s.get("fields", []), [s["items"]] if isinstance(s.get("items"), dict) else [])]
    return {s["key"] for s in settings if "key" in s} | {k for one in inner if one for k in keys(one)}


def names(root: Path) -> Names:
    words, ids, forms, own = {}, {}, [], {}
    every = {c: its for kind in ci.KINDS for c, its in ci.manifests(root, kind).items()}
    for c, manifest in every.items():
        kind, name = c.split("/")
        own[c] = keys([s for s in manifest.get("settings", []) if isinstance(s, dict)])
        its = declared(manifest)
        plain = {name, *its["words"]} - {None, PROJECT}
        written = its["exact"] | its["flags"]
        forms.append((re.compile(rf"(?<![\w-]){re.escape(c)}(?![\w-])"), c, (c,)))
        if manifest.get("ordinaryWord"):
            some = "(?:" + "|".join(map(re.escape, sorted(plain))) + ")"
            forms += [(re.compile(form), c, tuple(plain)) for form in (rf"(?<=([\"'`])){some}(?=\1)", rf"(?<![\w-]){some}(?:'s)? (?:plugin|agent|driver)(?![\w-])",
                                                                      rf"(?<![\w-])(?:plugin|agent|driver) {some}(?![\w-])", rf"(?<!\w){kind}\.{re.escape(name)}(?![\w-])")]
        else:
            written |= plain
        for word in written - {None}:
            words.setdefault(word, set()).add(c)
    if (root / ci.PAGES).is_dir():  # whose folder is an ordinary word: a path within it names it
        forms.append((re.compile(rf"(?<![\w.$}}>*/-])(?:\.{{1,2}}/|\$\{{?\w+\}}?/)*{ci.PAGES}/[\w.*{{]"), ci.PAGES, (f"{ci.PAGES}/",)))
    for c in [*every, *ci.TOPS]:
        for document in ci.DOCUMENTS:
            if (file := root / c / "spec" / document).is_file():
                ids.update(dict.fromkeys(REQUIREMENT.findall(file.read_text()), c))
    return Names(words, ids, forms, frozenset(w for w in words if w.startswith(PROJECT)), own)


# --- who may name whom all the same (CMP-10) ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Exception_:
    """Where something may be named: in the files under `where`, there under the headings `under` or in the lines that `line` matches where one of them is given; and
    whom: `whom` of the repository, every component for None. Of a line, what `line` matches alone may name."""
    where: str
    whom: object = None
    under: str = ""
    line: str = ""


def three_layers(kind: str):
    """The driver that a plugin of its own name is built on, and that plugin: one thing in three layers."""
    def those(root: Path) -> set[str]:
        return {c for plugin, its in ci.manifests(root, "plugins").items() if its.get("builtOn") == plugin.replace("plugins/", "drivers/") for c in (plugin, its["builtOn"]) if c.startswith(kind)}
    return those


def pages_driver(root: Path) -> list[str]:
    return [d for d, its in ci.manifests(root, "drivers").items() if its.get("pages")]


def exceptions(root: Path) -> list[Exception_]:
    return [
        # the agent of a group that names none (SET-48), and of an image that is built by hand (INST-37)
        Exception_("src/interfaces/driver/host/kernel.json", line=r'^\s*"default": "[\w-]+"$'), Exception_("Dockerfile", line=r"^ARG AGENT=[\w-]+$"),
        # one thing in three layers: the plugin's tools ask, the service passes on, the driver does
        Exception_("src/services/delegation/", three_layers("")), *(Exception_(f"{d}/", three_layers("plugins/")) for d in sorted(three_layers("drivers/")(root))),
        # it hands out the pages where it is started from a checkout, and its container's web server is built with them
        *(Exception_(f"{d}/", lambda _: {ci.PAGES}) for d in pages_driver(root)),
        # the real ones together (CMP-12)
        Exception_("tests/real/"),
        # a model of the root's, with its README, holds requirements of several components against each other: their headings and IDs, and nothing else; and the list of the highest IDs
        Exception_("spec/models/", line=r'"[^"]*\.md: [^"]*"|[A-Z]+-\d+(@[0-9a-f]{12})?'),
        # the table of these exceptions
        Exception_("spec/REQUIREMENTS.md", under="Components", line=r"^\|.*$"),
        # until they go: the script that knows the version before, and what is moved from where
        *(Exception_(f) for f in ("migrate-to-stack.py", "tests/unit/test_migrate_to_stack.py", "tests/acceptance/migrating.py", "tests/acceptance/test_migration")),
        Exception_("spec/REQUIREMENTS.md", under="The migration script"), Exception_("spec/ARCHITECTURE.md", under="Migrations"),
        Exception_("spec/REQUIREMENTS.md", under="Stage 6"), Exception_("spec/ARCHITECTURE.md", under="Stage 6"),
    ]


# --- the check ------------------------------------------------------------------------------------------------------------------

def read(root: Path) -> list[str]:
    """Every file that is read (CMP-07)."""
    listed = subprocess.run(["git", "-c", "core.quotePath=false", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=root, capture_output=True, text=True, check=True).stdout
    return [p for p in listed.splitlines() if not p.startswith(UNREAD) and p.split("/")[-1] not in LOCKS and (root / p).is_file() and not (root / p).is_symlink()]


def lines(path: str, text: str) -> list[tuple[int, str, list[str]]]:
    """Each line with its number and, of a document, the headings it stands under; the README's without its release notes."""
    found, stack, block = [], [], False
    for n, line in enumerate(text.splitlines(), 1):
        if path.endswith(".md"):
            block ^= line.lstrip().startswith("```")
            if not block and (heading := HEADING.match(line)):
                stack = [*(h for h in stack if h[0] < len(heading[1])), (len(heading[1]), heading[2])]
            if path == "README.md" and any(h == "Release notes" for _, h in stack):
                continue
        found.append((n, line, [h for _, h in stack]))
    return found


def its_own_pages(root: Path, path: str, own: str | None, written: str) -> bool:
    """Whether a path into a folder of the pages' name is into the component's own of that name (its web part), and not into the pages'."""
    if not own or own == ci.PAGES or not (root / own / ci.PAGES).is_dir() or f"{ci.PAGES}/" not in written:
        return False
    return written.startswith(f"{ci.PAGES}/") or written.startswith(".") and posixpath.normpath(posixpath.join(posixpath.dirname(path), written)).startswith(f"{own}/{ci.PAGES}")


def mentions(root: Path) -> list[str]:
    """What is wrong: each mention as FILE:LINE, and each exception that nothing needs."""
    known, above, excepted = names(root), ci.built_on(root), exceptions(root)
    whom = {e: e.whom and e.whom(root) for e in excepted}
    needed, wrong = set(), []
    for path in read(root):
        own = ci.component(path)
        text = (root / path).read_text(errors="replace")
        there = known.within(text)
        for n, line, headings in lines(path, text):
            for written, components in there.of(line).items():
                if any(c == own or own in above.get(c, ()) for c in components) or written not in known.words and written in known.keys.get(own, ()) or \
                        components == {ci.PAGES} and its_own_pages(root, path, own, written):
                    continue
                for e in excepted:
                    if path.startswith(e.where) and (whom[e] is None or components & whom[e]) and (not e.under or any(h.startswith(e.under) for h in headings)) and \
                            (not e.line or written not in there.of(re.sub(e.line, "", line))):
                        needed.add(e)
                        break
                else:
                    wrong.append(f"{path}:{n}: names {' and '.join(sorted(components))}, by {written!r}")
    return wrong + [f"{e.where}: the exception for it{f' under {e.under!r}' if e.under else ''} is needed by nothing any more" for e in excepted if e not in needed]


def test_CMP_08_the_requirements_of_every_folder_that_is_a_component_are_names_of_it(tmp_path):
    """The pages', CI's and the examples'; of the last two no path is a name (CMP-09)."""
    for n, top in enumerate(ci.TOPS):
        (tmp_path / top / "spec").mkdir(parents=True)
        (tmp_path / top / "spec/REQUIREMENTS.md").write_text(f"- **ZZ-0{n}** It shall.\n")
    known = names(tmp_path)
    assert known.ids == {f"ZZ-0{n}": top for n, top in enumerate(ci.TOPS)}
    assert known.of(f"{ci.CI}/x.py and {ci.EXAMPLES}/y.json") == {}


def test_CMP_07_nobody_names_a_component_that_it_is_not_built_on():
    if wrong := mentions(REPO):
        pytest.fail(f"{len(wrong)} mentions of a component by one that is not built on it (CMP-07):\n" + "\n".join(wrong), pytrace=False)
