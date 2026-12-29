#!/usr/bin/env python3
"""The trace check between research/, lab/ and the requirements (.github/spec/REQUIREMENTS.md, CI-23).

    trace.py [ROOT]      check the repository at ROOT (default .); exit 1 where a trace is broken,
                         each broken trace a GitHub error annotation line

It fails where:
  - an ASM ID a lab/ experiment's front matter names (`tests: [ASM-nn, …]`, ORC-264) is the ID of no row
    of research/assumptions.md (`| ID | Page | Assumption | Status | Experiment |`, ORC-261);
  - a row links a lab/<NNN>-<slug> experiment that does not exist, or whose verdict does not map to the
    row's status (confirmed → doable, refuted → not doable, inconclusive → inconclusive, ORC-263);
  - a row whose status is not `untested` links no experiment;
  - an ASM ID is the ID of more than one row;
  - two directories directly under lab/ have the same number (`<NNN>-<slug>`, or `<NNN>` with a one-letter
    suffix, ORC-248), unless both have a suffix and the two differ (025a-x and 025b-y);
  - a requirement in a REQUIREMENTS.md or SECURITY.md of a spec/ folder, the root's or a component's (CMP-02), cites `(PoC: lab/<NNN>-<slug>)` (ORC-266)
    for an experiment that does not exist or whose verdict is not `confirmed`.
It passes where none of these holds, as on a repository with no research/ and no lab/. It reads lab/'s
experiments' README.md alone and runs nothing (CI-22). The standard library alone.
"""
import re
import sys
from itertools import combinations
from pathlib import Path

STATUS = {"confirmed": "doable", "refuted": "not doable", "inconclusive": "inconclusive"}
HEADER = ["id", "page", "assumption", "status", "experiment"]
EXPERIMENT = re.compile(r"\blab/(\d{3}[a-z]?-[A-Za-z0-9._-]*[A-Za-z0-9_-])")
NUMBER = re.compile(r"(\d{3})([a-z]?)-")
ASM = re.compile(r"\bASM-\d+\b")
CITE = re.compile(r"\(PoC:([^)]*)\)")
CODE = re.compile(r"(`+).*?\1")
COMPONENTS = ("", "*/", "*/*/", "*/*/*/")  # where a spec/ folder may lie: the root's, web's, a plugin's or a layer's, a service's


def front_matter(readme: Path) -> dict:
    """An experiment's README.md front matter: its `tests` (the ASM IDs) and its `verdict` (None where it
    has none)."""
    lines = readme.read_text(errors="replace").splitlines() if readme.is_file() else []
    if not lines or lines[0].strip() != "---":
        return {"tests": [], "verdict": None}
    tests, verdict, key = [], None, None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        m = re.match(r"^([A-Za-z_-]+)\s*:\s*(.*)$", line)
        if m:
            key, value = m[1].lower(), m[2].strip()
            if key == "tests":
                tests += ASM.findall(value)
            elif key == "verdict":
                verdict = value.strip("'\" ").lower() or None
        elif key == "tests" and line.strip().startswith("-"):  # a block list
            tests += ASM.findall(line)
    return {"tests": tests, "verdict": verdict}


def cells(line: str) -> list:
    """A Markdown table row's cells, an escaped `\\|` kept within its cell."""
    inner = line.strip()
    inner = inner[1:] if inner.startswith("|") else inner
    inner = inner[:-1] if inner.endswith("|") and not inner.endswith("\\|") else inner
    return [c.strip() for c in re.split(r"(?<!\\)\|", inner)]


def plain(cell: str) -> str:
    return re.sub(r"[`*_]", "", cell).strip().lower()


def rows(table: Path) -> list:
    """The assumptions table's rows: (line number, ID, status, the experiments it links)."""
    if not table.is_file():
        return []
    lines, found, inside = table.read_text(errors="replace").splitlines(), [], False
    for n, line in enumerate(lines, 1):
        if not line.strip().startswith("|"):
            inside = False
            continue
        c = cells(line)
        if [plain(x) for x in c] == HEADER:
            inside = True
            continue
        if not inside or all(re.fullmatch(r":?-+:?", x) for x in c if x):
            continue
        c += [""] * (len(HEADER) - len(c))
        found.append((n, plain(c[0]).upper(), plain(c[3]), list(dict.fromkeys(EXPERIMENT.findall(c[4])))))
    return found


def check(root: Path) -> list:
    """Each broken trace: (file, line, message)."""
    lab, table = root / "lab", root / "research/assumptions.md"
    experiments = {d.name: front_matter(d / "README.md") for d in sorted(lab.iterdir())
                   if d.is_dir() and EXPERIMENT.fullmatch(f"lab/{d.name}")} if lab.is_dir() else {}
    found, broken = rows(table), []
    ids = {}  # each ID's first row
    for n, asm, _, _ in found:
        if ids.setdefault(asm, n) != n and ASM.fullmatch(asm):
            broken.append(("research/assumptions.md", n, f"{asm} is the ID of line {ids[asm]}'s row too"))
    numbered = [(d.name, *m.groups()) for d in sorted(lab.iterdir())
                if d.is_dir() and (m := NUMBER.match(d.name))] if lab.is_dir() else []
    for (one, number, a), (other, same, b) in combinations(numbered, 2):
        if number == same and (a == b or not a or not b):
            broken.append((f"lab/{other}/README.md", 1, f"lab/{other} has the same number as lab/{one}"))
    for name, fm in experiments.items():
        for asm in fm["tests"]:
            if asm not in ids:
                broken.append((f"lab/{name}/README.md", 1,
                               f"lab/{name} tests {asm}, which is no row of research/assumptions.md"))
    for n, asm, status, linked in found:
        where = ("research/assumptions.md", n)
        if status != "untested" and not linked:
            broken.append((*where, f"{asm} is `{status}` but links no lab/ experiment"))
        for name in linked:
            if name not in experiments:
                broken.append((*where, f"{asm} links lab/{name}, which does not exist"))
                continue
            verdict = experiments[name]["verdict"]
            if STATUS.get(verdict) != status:
                broken.append((*where, f"{asm} is `{status}` but lab/{name}'s verdict is "
                                       f"{verdict and '`' + verdict + '`' or 'missing'}"
                                       f"{' (→ `' + STATUS[verdict] + '`)' if verdict in STATUS else ''}"))
    for path in (p for place in COMPONENTS for name in ("REQUIREMENTS.md", "SECURITY.md") for p in sorted(root.glob(f"{place}spec/{name}"))):
        doc = path.relative_to(root).as_posix()
        if doc.startswith(("lab/", "research/")):
            continue
        for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
            for cite in CITE.findall(CODE.sub("", line)):  # a citation in a code span is an example
                names = EXPERIMENT.findall(cite)
                if not names:
                    broken.append((doc, n, f"(PoC:{cite}) names no lab/<NNN>-<slug> experiment"))
                for name in names:
                    if name not in experiments:
                        broken.append((doc, n, f"cites lab/{name}, which does not exist"))
                    elif experiments[name]["verdict"] != "confirmed":
                        broken.append((doc, n, f"cites lab/{name}, whose verdict is "
                                               f"{experiments[name]['verdict'] or 'missing'}, not `confirmed`"))
    return broken


def main(argv) -> int:
    root = Path(argv[0]) if argv else Path(".")
    broken = check(root)
    for file, line, message in broken:
        print(f"::error file={file},line={line}::{file}:{line}: {message}")
    print(f"trace check: {len(broken)} broken trace(s)" if broken else "trace check: every trace holds")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
