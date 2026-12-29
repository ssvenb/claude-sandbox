#!/usr/bin/env python3
"""The requirements' model check (REQUIREMENTS.md, "The requirements' formal model"; FORMAL_MODEL.md).

Thin glue: the semantics are the models' SMT-LIB. This reads REQUIREMENTS.md and SECURITY.md of the root's spec/ and of every
component's (each requirement's text and hash, SPEC-01..03), reads each model under a spec/models (its SMT-LIB and its
directives: sections, outcomes, clauses, marks, waivers), checks the references against the text
(SPEC-04..05, 07..08, 12..16, 21..22), and asks Z3 the four questions of SPEC-17..20, one query a
process, each stopped after 60 s (SPEC-23) and the whole check after 10 min (SPEC-25), as many models at once as there are processors.

    python3 -I spec/check.py [--z3 PATH] [--root DIR]              the root's and every component's, with the lists of the root's (CMP-03, CMP-04)
    python3 -I spec/check.py [...] plugins/<name>...               these components' alone (SPEC-50)
    python3 -I spec/check.py [...] spec/models/x/x.smt2...         these models
    python3 -I spec/check.py --hash ID...      each requirement's current reference, ID@HASH
    python3 -I spec/check.py --where ID...     the file and the line that hold each requirement
    python3 -I spec/check.py --next AREA       the ID after the highest ever used in the area

Which components there are and what each is built on is .github/ci.py's to say (CMP-01, CMP-22).

Exit status 0 when every model passes, 1 when the check fails (each failure said on stderr).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

_spec = importlib.util.spec_from_file_location("ci", Path(__file__).resolve().parent.parent / ".github/ci.py")
ci = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci)

DOCS = ("REQUIREMENTS.md", "SECURITY.md")
DOCS_DIR = "spec"  # where DOCS live, under the root and under a component
EXEMPT, SHARED, IDS = "models/exempt.txt", "models/shared.txt", "models/ids.txt"  # in a spec/ folder; the last two the root's alone
QUERY_SECONDS = 60  # SPEC-23
TOTAL_SECONDS = 600  # SPEC-25
LINK = re.compile(r"(`+)(?:(?!\1).)*?\1|\]\((?:[^()]|\([^()]*\))*\)")  # code, in which nothing is a link, or a link's target
REF = re.compile(r"([A-Z]+-\d+)@([0-9a-f]{12})")
BULLET = re.compile(r"- \*\*([A-Z]+-\d+)\*\*\s*(.*)")
DIRECTIVES = {"sections", "outcome", "clause", "not-modelled", "waive"}
DECLARES = {"declare-const", "declare-fun", "define-fun", "declare-datatype", "declare-datatypes",
            "define-sort", "declare-sort", "assert"}


class Failed(Exception):
    """The check fails: what it says is why."""


# --- the text: requirements, their hashes and their sections ---------------------------------------------

def normalize(text: str) -> str:
    """SPEC-02: NFC, each run of whitespace one space, none at either end, a link's target left out; its other markup as written."""
    text = " ".join(unicodedata.normalize("NFC", text).split())
    return LINK.sub(lambda m: m[0] if m[1] else "]", text)


def digest(text: str) -> str:
    """SPEC-03: the first 12 hex digits of the SHA-256 of the normalized text, in UTF-8."""
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()[:12]


@dataclass
class Requirement:
    id: str
    text: str
    file: str
    section: str  # its heading path: "Installation and running › install.sh"
    line: int = 0

    @property
    def hash(self) -> str:
        return digest(self.text)


def requirements(file: str, text: str) -> tuple[list[Requirement], set[str]]:
    """The requirements of one markdown file, and its heading paths. A requirement's text is the rest
    of its bullet line and a fenced code block right after it (only blank lines between), not the
    lines indented under it (SPEC-01). A heading's path is its level-2.. headings joined by " › "."""
    found, headings, stack = [], set(), []
    lines = text.splitlines()
    fence = None
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            fence = None if fence else line
            i += 1
            continue
        if fence:
            i += 1
            continue
        heading = re.match(r"(#{2,6}) +(.*?)\s*$", line)
        if heading:
            level = len(heading.group(1))
            stack = stack[:level - 2] + [heading.group(2)]
            headings.add(" › ".join(stack))
        bullet = BULLET.match(line)
        if bullet:
            words, at = [bullet.group(2)], i + 1
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines) and lines[j].startswith("```"):
                k = j + 1
                while k < len(lines) and not lines[k].startswith("```"):
                    words.append(lines[k])
                    k += 1
                i = k  # past the block's content; its closing fence below
            found.append(Requirement(bullet.group(1), "\n".join(words), file, " › ".join(stack), at))
        i += 1
    return found, headings


# --- the model: SMT-LIB with directives -----------------------------------------------------------------

@dataclass
class Node:
    """An s-expression: an atom (str), a string literal (quoted), or a list; with its line."""
    value: object
    line: int
    start: int
    end: int
    string: bool = False

    def atom(self):
        return self.value if isinstance(self.value, str) and not self.string else None


TOKEN = re.compile(r'\s+|;[^\n]*|\(|\)|"(?:[^"]|"")*"|\|[^|]*\||[^\s()";|]+')


def parse(source: str, file: str) -> list[Node]:
    """The top-level s-expressions of an SMT-LIB file."""
    stack: list[list[Node]] = [[]]
    starts: list[tuple[int, int]] = []
    pos = 0
    while pos < len(source):
        m = TOKEN.match(source, pos)
        if not m:
            raise Failed(f"{file}:{source.count(chr(10), 0, pos) + 1}: cannot read the SMT-LIB here")
        tok, line = m.group(), source.count("\n", 0, pos) + 1
        if tok == "(":
            stack.append([])
            starts.append((pos, line))
        elif tok == ")":
            if not starts:
                raise Failed(f"{file}:{line}: a ')' with no '('")
            items = stack.pop()
            start, sline = starts.pop()
            stack[-1].append(Node(items, sline, start, m.end()))
        elif tok[0] == '"':
            stack[-1].append(Node(tok[1:-1].replace('""', '"'), line, pos, m.end(), string=True))
        elif not tok[0].isspace() and tok[0] != ";":
            stack[-1].append(Node(tok, line, pos, m.end()))
        pos = m.end()
    if starts:
        raise Failed(f"{file}:{starts[-1][1]}: a '(' that is never closed")
    return stack[0]


@dataclass
class Clause:
    id: str
    line: int
    when: str
    demands: list[tuple[str, str]]


@dataclass
class Model:
    file: str
    folder: str = DOCS_DIR  # the spec/ folder it lies in
    smt: list[str] = field(default_factory=list)  # declarations and constraints, as written
    variables: list[str] = field(default_factory=list)  # the situation's: given in an example
    sections: list[tuple[str, str, int]] = field(default_factory=list)  # (file from the root on, heading path, line)
    outcomes: dict[str, tuple[list[str], str]] = field(default_factory=dict)  # name → (values, decided when)
    clauses: list[Clause] = field(default_factory=list)
    marks: dict[str, tuple[str, int]] = field(default_factory=dict)  # id → (reason, line)
    waivers: list[tuple[str, str, str, int]] = field(default_factory=list)  # (gap|redundancy, what, reason, line)
    gap_waivers: dict[str, list[str]] = field(default_factory=dict)  # outcome → the conditions its gaps are waived in
    refs: list[tuple[str, str, int]] = field(default_factory=list)  # (id, hash, line)


def read_model(path: Path, shown: str, folder: str = DOCS_DIR) -> tuple[Model, list[str]]:
    """A model and what is wrong with its form (SPEC-05, SPEC-22); `folder`: the spec/ whose documents it names without a path (SPEC-07)."""
    source = path.read_text()
    m, errors = Model(shown, folder), []

    def text(n: Node) -> str:
        return source[n.start:n.end] if not n.string else f'"{n.value}"'

    def ref(n: Node) -> str | None:
        r = REF.fullmatch(n.atom() or "")
        if not r:
            errors.append(f"{shown}:{n.line}: {text(n)} is no reference of the form ID@HASH (SPEC-05)")
            return None
        m.refs.append((r.group(1), r.group(2), n.line))
        return r.group(1)

    def reason(n: list[Node], i: int, what: str) -> str:
        r = n[i].value.strip() if len(n) > i and n[i].string else ""
        if not r:
            errors.append(f"{shown}:{n[0].line}: {what} gives no reason")
        return r

    for node in parse(source, shown):
        items = node.value if isinstance(node.value, list) else None
        head = items[0].atom() if items else None
        if head in DECLARES:
            m.smt.append(text(node))
            if head == "declare-const" or (head == "declare-fun" and len(items) > 2 and items[2].value == []):
                m.variables.append(items[1].atom())
        elif head == "sections":
            for s in items[1:]:
                file, _, heading = str(s.value).partition(": ")
                m.sections.append((f"{folder}/{file}" if file in DOCS else file, heading, s.line))
        elif head == "outcome" and len(items) == 4 and isinstance(items[2].value, list):
            m.outcomes[items[1].atom()] = ([v.atom() for v in items[2].value], text(items[3]))
        elif head == "clause" and len(items) >= 4:
            rid = ref(items[1])
            demands = []
            for d in items[3:]:
                if not (isinstance(d.value, list) and len(d.value) == 2):
                    errors.append(f"{shown}:{d.line}: a clause's demand is (OUTCOME VALUE), not {text(d)}")
                    continue
                o, v = d.value[0].atom(), d.value[1].atom()
                if o not in m.outcomes or v not in m.outcomes[o][0]:
                    errors.append(f"{shown}:{d.line}: {text(d)}: no such outcome, or no such value of it")
                demands.append((o, v))
            if rid:
                m.clauses.append(Clause(rid, node.line, text(items[2]), demands))
        elif head == "not-modelled" and len(items) >= 2:
            rid = ref(items[1])
            r = reason(items, 2, f"the mark leaving {text(items[1])} out of the model")  # SPEC-15
            if rid:
                if rid in m.marks:
                    errors.append(f"{shown}:{node.line}: {rid} is marked twice")
                m.marks[rid] = (r, node.line)
        elif head == "waive" and len(items) in (3, 4) and items[1].atom() == "redundancy":
            what = ref(items[2])
            r = reason(items, 3, f"the waiver of the redundancy of {text(items[2])}")  # SPEC-22
            if what:
                m.waivers.append(("redundancy", what, r, node.line))
        elif head == "waive" and len(items) in (4, 5) and items[1].atom() == "gap":
            what, where = items[2].atom(), text(items[3])
            r = reason(items, 4, f"the waiver of the gap in {what} where {where}")  # SPEC-22
            if what not in m.outcomes:
                errors.append(f"{shown}:{node.line}: the waiver names no outcome of the model: {what}")
            m.waivers.append(("gap", f"{what} where {where}", r, node.line))
            m.gap_waivers.setdefault(what, []).append(where)
        else:
            errors.append(f"{shown}:{node.line}: {text(node)[:60]}: neither a declaration, an assertion, "
                          f"nor one of {', '.join(sorted(DIRECTIVES))} in its form (FORMAL_MODEL.md)")
    return m, errors


# --- the solver -----------------------------------------------------------------------------------------

class Solver:
    """Z3 on one query at a time, each in its own process, stopped after QUERY_SECONDS (SPEC-23), all of
    them after TOTAL_SECONDS (SPEC-25)."""

    def __init__(self, z3: str, query_seconds=QUERY_SECONDS, total_seconds=TOTAL_SECONDS):
        self.z3, self.query_seconds = z3, query_seconds
        self.deadline = time.monotonic() + total_seconds
        self.total_seconds = total_seconds
        self.queries, self.counting = 0, threading.Lock()

    def run(self, script: str, ids: list[str]) -> list[str]:
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise Failed(f"the model check ran longer than {self.total_seconds} s: stopped (SPEC-25)")
        with self.counting:
            self.queries += 1
        limit = min(self.query_seconds, left)
        try:
            done = subprocess.run([self.z3, "-in", "-smt2"], input=script, capture_output=True, text=True,
                                  timeout=limit)
        except subprocess.TimeoutExpired:
            if limit < self.query_seconds:
                raise Failed(f"the model check ran longer than {self.total_seconds} s: stopped (SPEC-25)") from None
            raise Failed(f"the solver did not answer the query of {', '.join(ids)} within "
                         f"{self.query_seconds} s: stopped (SPEC-23)") from None
        lines = [line for line in done.stdout.splitlines() if line.strip()]
        if not lines or lines[0] not in ("sat", "unsat", "unknown") or any(x.startswith("(error") for x in lines):
            raise Failed(f"the solver failed on the query of {', '.join(ids)}: "
                         f"{(done.stdout + done.stderr).strip()[-600:]}")
        return lines

    def check(self, script: str, ids: list[str], after_sat: str = "", after_unsat: str = "") -> tuple[str, str]:
        """sat or unsat, and what the solver said after it (an example, an unsat core); unknown fails
        (SPEC-24)."""
        answer = self.run(script + "(check-sat)\n(get-info :reason-unknown)\n", ids)[0]
        if answer == "unknown":
            reason = self.run(script + "(check-sat)\n(get-info :reason-unknown)\n", ids)[1:]
            raise Failed(f"the solver answered unknown on the query of {', '.join(ids)}: "
                         f"{' '.join(reason) or 'no reason given'} (SPEC-24)")
        after = after_sat if answer == "sat" else after_unsat
        if not after:
            return answer, ""
        lines = self.run(script + "(check-sat)\n" + after, ids)
        return answer, " ".join(lines[1:])


# --- the check ------------------------------------------------------------------------------------------

def situation(said: str) -> str:
    """get-value's answer, ((a true) (b 3)), as "a=true, b=3"."""
    return ", ".join(f"{k}={v}" for k, v in re.findall(r"\(\|?([^\s()|]+)\|? ([^()]+?|\([^()]*\))\)", said))


def check_model(m: Model, reqs: dict[str, Requirement], headings: dict[str, set[str]], solver: Solver,
                ) -> tuple[list[str], list[str]]:
    """What fails, and the waivers said (SPEC-21)."""
    failures, said = [], []
    # The text: references, sections, every requirement of them clause or mark (SPEC-08, 12..16).
    for rid, h, line in m.refs:
        if rid not in reqs:
            failures.append(f"{m.file}:{line}: {rid}@{h}: no requirement has the ID {rid} (SPEC-12)")
        elif reqs[rid].hash != h:
            failures.append(f"{m.file}:{line}: {rid}: the reference's hash {h} is not its text's {reqs[rid].hash} "
                            f"(SPEC-13): the requirement changed; check its clause and update the hash")
    modelled = set()
    for file, heading, line in m.sections:
        if heading not in headings.get(file, set()):
            failures.append(f"{m.file}:{line}: {file}: {heading}: no such heading (SPEC-08)")
        modelled |= {r.id for r in reqs.values() if r.file == file and r.section == heading}
    clauses = {c.id for c in m.clauses}
    for rid in sorted(modelled - clauses - set(m.marks)):
        failures.append(f"{m.file}: {rid} is in a modelled section but has neither a clause nor a not-modelled mark (SPEC-14)")
    for rid in sorted(clauses & set(m.marks)):
        failures.append(f"{m.file}:{m.marks[rid][1]}: {rid} has both a clause and a not-modelled mark (SPEC-16)")
    if failures:
        return failures, said  # the solver's answers are about a model out of step with its text

    base = "".join(s + "\n" for s in m.smt)
    example = f"(get-value ({' '.join(m.variables)}))\n" if m.variables else ""
    waived = {w for k, w, _, _ in m.waivers if k == "redundancy"}
    for k, w, r, _ in m.waivers:
        said.append(f"waived: the {k} {'of' if k == 'redundancy' else 'in'} {w}: {r} (SPEC-21)")

    # SPEC-18: a clause no situation the model allows satisfies.
    unreachable = set()
    for c in m.clauses:
        answer, _ = solver.check(base + f"(assert {c.when})\n", [c.id])
        if answer == "unsat":
            unreachable.add(id(c))
            failures.append(f"{m.file}:{c.line}: {c.id}: no situation the model allows satisfies its condition (SPEC-18)")

    # SPEC-17: two clauses that apply together demanding different values of one outcome.
    for i, a in enumerate(m.clauses):
        for b in m.clauses[i + 1:]:
            clash = [(o, va, vb) for o, va in a.demands for o2, vb in b.demands if o == o2 and va != vb]
            if not clash:
                continue
            answer, ex = solver.check(base + f"(assert {a.when})\n(assert {b.when})\n", [a.id, b.id], after_sat=example)
            if answer == "sat":
                for o, va, vb in clash:
                    failures.append(f"contradiction: {a.id} demands {o}={va} and {b.id} demands {o}={vb}, "
                                    f"both in the situation: {situation(ex)} (SPEC-17)")

    # SPEC-19: an outcome that must be decided where no clause decides it.
    for o, (_, when) in m.outcomes.items():
        deciders = [c for c in m.clauses if any(d == o for d, _ in c.demands)]
        none = " ".join(f"(not {c.when})" for c in deciders)
        none += "".join(f" (not {w})" for w in m.gap_waivers.get(o, []))  # SPEC-21
        answer, ex = solver.check(base + f"(assert (and {when} {none}))\n", [c.id for c in deciders] or [o],
                                  after_sat=example)
        if answer == "sat":
            failures.append(f"gap: no clause decides {o} in the situation: {situation(ex)} (SPEC-19)")

    # SPEC-20: a clause whose every value another clause applying demands too, wherever it applies.
    for c in m.clauses:
        if id(c) in unreachable:  # said above (SPEC-18): every demand of it is idle
            continue
        others = {}
        uncovered = []
        for o, v in c.demands:
            same = [x for x in m.clauses if x is not c and (o, v) in x.demands]
            for x in same:
                others[id(x)] = x
            uncovered.append("(and " + " ".join(f"off{id(x)}" for x in same) + " true)")
        if not others:
            continue
        defs = "".join(f"(declare-const off{k} Bool)\n(assert (! (= off{k} (not {x.when})) :named k{k}))\n"
                       for k, x in others.items())
        script = ("(set-option :produce-unsat-cores true)\n(set-option :smt.core.minimize true)\n" + base + defs
                  + f"(assert {c.when})\n(assert (or {' '.join(uncovered)}))\n")
        answer, core = solver.check(script, [c.id] + [x.id for x in others.values()], after_unsat="(get-unsat-core)\n")
        if answer == "unsat":
            if c.id in waived:
                continue
            needed = sorted({others[int(k)].id for k in re.findall(r"k(\d+)", core)})
            failures.append(f"redundancy: {c.id} demands nothing that {', '.join(needed)} do not demand too "
                            f"wherever it applies (SPEC-20)")
    return failures, said


def read_list(path: Path, shown: str, word: str, folder: str, rule: str) -> tuple[list[tuple[str, str, str, int]], list[str]]:
    """The entries of a list of headings, the exempt one's or the shared one's (`word`), (file from the root on, heading path, reason, line), and what is
    wrong with its form; an entry with no reason fails naming it (SPEC-49, CMP-03: `rule`). No file is an empty list."""
    if not path.exists():
        return [], []
    entries, errors = [], []
    for node in parse(path.read_text(), shown):
        items = node.value if isinstance(node.value, list) else []
        if not (items and items[0].atom() == word and len(items) in (2, 3) and items[1].string):
            errors.append(f"{shown}:{node.line}: an entry is ({word} \"FILE: Heading\" \"reason\")")
            continue
        file, _, heading = items[1].value.partition(": ")
        reason = items[2].value.strip() if len(items) == 3 and items[2].string else ""
        if not reason:
            errors.append(f"{shown}:{node.line}: {items[1].value}: the {word} entry gives no reason ({rule})")
        entries.append((f"{folder}/{file}", heading, reason, node.line))
    return entries, errors


def check_coverage(reqs: dict[str, Requirement], headings: dict[str, set[str]], named: set[tuple[str, str]],
                   exempt: list[tuple[str, str, str, int]], shown: str) -> list[str]:
    """SPEC-48: each heading directly holding a requirement is named by a model or exempt. SPEC-49: each
    exempt entry names a heading its file has, no model names and no other entry names."""
    failures, seen = [], {}
    for file, heading, _, line in exempt:
        if (file, heading) in seen:
            failures.append(f"{shown}:{line}: {file}: {heading}: the entry on line {seen[file, heading]} already "
                            f"names it (SPEC-49)")
        else:
            seen[file, heading] = line
        if heading not in headings.get(file, set()):
            failures.append(f"{shown}:{line}: {file}: {heading}: no such heading (SPEC-49)")
        elif (file, heading) in named:
            failures.append(f"{shown}:{line}: {file}: {heading}: a model names it, so it is not exempt (SPEC-49)")
    exempted = {(f, h) for f, h, _, _ in exempt}
    holding = {(r.file, r.section) for r in reqs.values() if r.section}
    for file, heading in sorted(holding - named - exempted):
        failures.append(f"{file}: {heading}: holds requirements but no model names it and the exempt list "
                        f"does not have it (SPEC-48)")
    return failures


def check_shared(reqs: dict[str, Requirement], headings: dict[str, set[str]], shared: list[tuple[str, str, str, int]], shown: str) -> list[str]:
    """CMP-03: each heading of the root's that directly holds a requirement is on the root's list of what concerns more than one component, and each entry names a heading there is."""
    failures = [f"{shown}:{line}: {file}: {heading}: no such heading (CMP-03)" for file, heading, _, line in shared if heading not in headings.get(file, set())]
    holding = {(r.file, r.section) for r in reqs.values() if r.section and r.file.startswith(f"{DOCS_DIR}/")}
    listed = {(file, heading) for file, heading, _, _ in shared}
    return failures + [f"{file}: {heading}: holds requirements of the root's, but {shown} does not say why it concerns more than one component (CMP-03)" for file, heading in sorted(holding - listed)]


def read_ids(path: Path) -> dict[str, str]:
    """{area: the highest ID ever used in it} (CMP-04)."""
    lines = path.read_text().splitlines() if path.exists() else []
    return {line.strip().rpartition("-")[0]: line.strip() for line in lines if line.strip() and not line.startswith(";")}


def number(rid: str) -> int:
    return int(rid.rpartition("-")[2])


def check_ids(reqs, highest: dict[str, str], shown: str) -> list[str]:
    """CMP-04: no ID above the highest ever used in its area."""
    failures = []
    for r in reqs:
        area = r.id.rpartition("-")[0]
        if area not in highest:
            failures.append(f"{r.file}:{r.line}: {r.id}: {shown} has no line for the area {area}: add the highest ID ever used in it (CMP-04)")
        elif number(r.id) > number(highest[area]):
            failures.append(f"{r.file}:{r.line}: {r.id} is above {highest[area]}, the highest ever used in its area by {shown} (CMP-04)")
    return failures


# --- the folders ------------------------------------------------------------------------------------------

@dataclass
class Repository:
    """Every spec/ folder there is, the root's first, and every requirement in them."""
    root: Path

    def __post_init__(self):
        self.components = [c for c in ci.every_component(self.root) if (self.root / c / DOCS_DIR).is_dir()]
        self.folders = [DOCS_DIR, *(f"{c}/{DOCS_DIR}" for c in self.components)]
        self.headings: dict[str, set[str]] = {}
        self.reqs: dict[str, Requirement] = {}
        self.twice: list[tuple[Requirement, Requirement]] = []
        for file in (f"{folder}/{doc}" for folder in self.folders for doc in DOCS):
            if not (self.root / file).is_file():
                continue
            found, self.headings[file] = requirements(file, (self.root / file).read_text())
            for r in found:
                if r.id in self.reqs:
                    self.twice.append((self.reqs[r.id], r))
                self.reqs[r.id] = r

    def models(self, folder: str) -> list[Path]:
        return sorted(p for p in (self.root / folder / "models").glob("*/*.smt2") if p.stem == p.parent.name)

    def folder_of(self, model: Path) -> str:
        """The spec/ folder that a model lies in; the root's for one that lies in none."""
        path = self.shown(model)
        return next((f for f in self.folders if path.startswith(f"{f}/")), DOCS_DIR)

    def shown(self, path: Path) -> str:
        return str(path.relative_to(self.root)) if path.is_absolute() and path.is_relative_to(self.root) else str(path)

    def foreign(self, m: Model) -> list[str]:
        """SPEC-07: the sections a component's model names that are neither its own nor of a component it is built on."""
        its = [(file, heading, line) for file, heading, line in m.sections if not file.startswith(f"{m.folder}/")]
        if m.folder == DOCS_DIR or not its:
            return []
        own, above = m.folder.removesuffix(f"/{DOCS_DIR}"), ci.built_on(self.root)
        return [f"{m.file}:{line}: {file}: {heading}: a component's model names its own sections and those of what it is built on, which {file.partition(f'/{DOCS_DIR}/')[0]} is not (SPEC-07)"
                for file, heading, line in its if own not in above.get(file.partition(f"/{DOCS_DIR}/")[0], ())]


def check_lists(there: Repository, folders: list[str]) -> list[str]:
    """What is wrong in these folders besides their models: headings without one (SPEC-48, SPEC-49), IDs (CMP-04) and, of the root's, those that are not shared (CMP-03)."""
    failures, named = [], set()
    for folder in there.folders:
        for path in there.models(folder):
            named |= {(f, h) for f, h, _ in read_model(path, there.shown(path), folder)[0].sections}
    highest = read_ids(there.root / DOCS_DIR / IDS)
    for a, b in there.twice:
        if any(r.file.startswith(f"{folder}/") for r in (a, b) for folder in folders):
            failures.append(f"{b.file}:{b.line}: {b.id} is the ID of more than one requirement: {a.file}:{a.line} has it too (CMP-04)")
    for folder in folders:
        own = {rid: r for rid, r in there.reqs.items() if r.file.startswith(f"{folder}/")}
        shown = f"{folder}/{EXEMPT}"
        exempt, errors = read_list(there.root / shown, shown, "exempt", folder, "SPEC-49")
        failures += errors + check_coverage(own, there.headings, named, exempt, shown)
        failures += check_ids(own.values(), highest, f"{DOCS_DIR}/{IDS}")
        if folder == DOCS_DIR:
            shared, errors = read_list(there.root / folder / SHARED, f"{folder}/{SHARED}", "shared", folder, "CMP-03")
            failures += errors + check_shared(own, there.headings, shared, f"{folder}/{SHARED}")
    return failures


def check_path(path: Path, there: Repository, solver: Solver) -> tuple[list[str], list[str]]:
    """One model: what fails, and what is said of it."""
    folder, shown = there.folder_of(path), there.shown(path)
    try:
        m, errors = read_model(path, shown, folder)
        errors += there.foreign(m)
        if errors:
            return errors, []
        found, said = check_model(m, there.reqs, there.headings, solver)
    except Failed as e:
        return [str(e)], []
    return found, [*said, f"{shown}: {len(m.clauses)} clauses, {len(m.marks)} not modelled, {len(m.outcomes)} outcomes" + ("" if found else ": passed")]


def asked(a, there: Repository) -> list[str] | None:
    """What --hash, --where or --next prints, and what of it there is not; None where none of them was asked for."""
    if a.next:
        if not (last := read_ids(there.root / DOCS_DIR / IDS).get(a.next)):
            return [f"{DOCS_DIR}/{IDS} has no line for the area {a.next}"]
        width = len(last.rpartition("-")[2])
        print(f"{a.next}-{number(last) + 1:0{width}}")
        return []
    if not (ids := a.hash or a.where):
        return None
    for rid in ids:
        if r := there.reqs.get(rid):
            print(f"{rid}@{r.hash}" if a.hash else f"{rid} {r.file}:{r.line}")
    return [f"no requirement has the ID {rid}" for rid in ids if rid not in there.reqs]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("what", nargs="*", help="components, or models; every spec/ folder without one")
    p.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    p.add_argument("--z3", default=shutil.which("z3") or "z3")
    p.add_argument("--hash", nargs="+", metavar="ID", help="print each requirement's reference, ID@HASH")
    p.add_argument("--where", nargs="+", metavar="ID", help="print the file and the line that hold each requirement")
    p.add_argument("--next", metavar="AREA", help="print the ID after the highest ever used in the area")
    p.add_argument("--query-seconds", type=float, default=QUERY_SECONDS, help=argparse.SUPPRESS)
    p.add_argument("--total-seconds", type=float, default=TOTAL_SECONDS, help=argparse.SUPPRESS)
    a = p.parse_args(argv)
    solver, there = Solver(a.z3, a.query_seconds, a.total_seconds), Repository(a.root)
    failures = asked(a, there)
    if failures is None:
        failures, models = [], [Path(w) for w in a.what if w.endswith(".smt2")]
        folders = [f"{w.rstrip('/')}/{DOCS_DIR}" for w in a.what if not w.endswith(".smt2")] if a.what else there.folders
        failures += [f"{folder}: there is no such folder of a component" for folder in folders if folder not in there.folders]
        try:
            failures += check_lists(there, [f for f in folders if f in there.folders]) if folders else []
        except Failed as e:
            failures.append(str(e))
        models += [path for folder in folders for path in there.models(folder)]
        with ThreadPoolExecutor(os.cpu_count() or 1) as pool:
            for found, said in pool.map(lambda path: check_path(path, there, solver), models):
                failures += found
                for line in said:
                    print(line)
        print(f"{solver.queries} solver queries", file=sys.stderr)
    for f in failures:
        print(f"❌ {f}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
