#!/usr/bin/env python3
"""The check of step 6.1's clearing (REQUIREMENTS.md, "How step 6.1 is made": CMP-17, CMP-18): what became of each requirement that named another component.

    python3 -I spec/models/cleared.py check MOVED [CLEARED]   from the last commit of the move to the last of the clearing (left out: the working tree). Prints each
                                                              requirement whose text or place is another, before and after, with what of its names, numbers and texts in
                                                              backticks is gone and the tests that name it; status 1, naming the ID, where one is gone, has changed without
                                                              a reason, is new and says not what it was split from, or where a test names it no more
    python3 -I spec/models/cleared.py left [COMMIT]           the requirements that still name a component they are not built on, but for the exceptions of CMP-10

What was split off, and what took something over from another, stands in split.txt beside this, one line each: `NEW-ID from OLD-ID`.

What counts as a name is what CMP-08 and CMP-09 say, of requirements alone; tests/unit/test_mentions.py says it of every file, and decides. Goes with the step, as move.py does."""
import argparse
import ast
import importlib.util
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

_spec = importlib.util.spec_from_file_location("move", Path(__file__).with_name("move.py"))
move = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(move)

SPLIT = "spec/models/split.txt"
MANIFEST = re.compile(r"(plugins|agents|drivers)/([^/]+)/(plugin|agent|driver)\.json")
TEST = re.compile(r"(^|/)tests/.*(test_[^/]*\.py|\.test\.tsx?)$|^spec/tests/.*test_[^/]*\.py$")
ID = re.compile(r"\b([A-Z]{2,5})[-_](\d+)\b")
ORDINARY = {"cli", "github", "mermaid", "orchestrator", "permissions", "virtualization", "vpn", "web"}  # until each manifest says so of itself (CMP-09)


# --- a tree ----------------------------------------------------------------------------------------------------

def wanted(path):
    return bool(move.readable(path) or MANIFEST.fullmatch(path) or TEST.search(path)) and not path.startswith(move.UNREAD)


def tree(root, rev):
    """{path: text} of the documents, the manifests and the tests of a commit, or of the working tree (None)."""
    if rev is None:
        paths = move.git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").decode().split("\0")
        return {p: (root / p).read_text(errors="replace") for p in paths if p and wanted(p) and (root / p).is_file()}
    entries = [e.split("\t", 1) for e in move.git(root, "ls-tree", "-r", "-z", rev).decode().split("\0") if e]
    blobs = [(path, meta.split()[2]) for meta, path in entries if wanted(path)]
    said = subprocess.run(["git", "cat-file", "--batch"], cwd=root, input="".join(f"{b}\n" for _, b in blobs).encode(), capture_output=True, check=True).stdout
    found, at = {}, 0
    for path, _ in blobs:
        end = said.index(b"\n", at)
        size = int(said[at:end].split()[2])
        found[path] = said[end + 1:end + 1 + size].decode(errors="replace")
        at = end + size + 2
    return found


def requirements(files):
    """{ID: (component, document, heading path, its text with all that belongs to it)}; the component is, while the documents are not moved, the one that move.txt has it go to."""
    found = {}
    if move.spec_folders(files) == [""]:
        listed = move.List(files[f"{move.HERE}/move.txt"])
        for doc in move.REQS:
            for s in move.sections(files[f"spec/{doc}"]):
                for rid, lines in s.blocks:
                    found[rid] = listed.whose(doc, s, rid), doc, " › ".join(s.path), "\n".join(move.tidy(lines))
        return found
    for f in move.spec_folders(files):
        for doc in move.REQS:
            for s in move.sections(files.get(f"{f}spec/{doc}", "")):
                for rid, lines in s.blocks:
                    found[rid] = f.rstrip("/") or move.ROOT, doc, " › ".join(s.path), "\n".join(move.tidy(lines))
    return found


# --- names (CMP-08, CMP-09) ----------------------------------------------------------------------------------------

def values(manifest, *keys):
    for key in keys:
        its = manifest.get(key) or []
        for one in its if isinstance(its, list) else []:
            yield one.get("name", one.get("env", "")) if isinstance(one, dict) else one


def keys(its):
    """The keys of a manifest's settings and of their fields, however deep."""
    if isinstance(its, dict):
        return ({its["key"]} if isinstance(its.get("key"), str) else set()).union(*map(keys, its.values()))
    return set().union(*map(keys, its)) if isinstance(its, list) else set()


class Built(defaultdict):
    """{component: what it is built on}; `own`: {component: the keys of its settings}."""

    def __init__(self):
        super().__init__(set)
        self.own = {}


def patterns(files, reqs):
    """{component: what names it}, and {component: what it is built on}, of the manifests."""
    found, built = {}, Built()
    for path, text in files.items():
        m = MANIFEST.fullmatch(path)
        if not m:
            continue
        kinds, name, _ = m.groups()
        c, its = f"{kinds}/{name}", json.loads(text)
        words = {its.get("title", ""), *values(its, "launchers", "requiredEnv", "hostFiles", "userFiles"), *(f for f in values(its, "flags") if re.search(r"(?<=.)[A-Z_-]", f.removeprefix("--")))}
        for setting in its.get("settings") or []:
            words |= {setting.get("env") or "", setting["key"] if re.search(r"(?<!^)[A-Z_-]", setting.get("key", "")) else ""}
            for one in [setting, *setting.get("kinds", {}).values()]:
                words |= {one.get("env") or "", *one.get("fills", {}).values()}
        ways = [rf"{kinds}/{re.escape(name)}(?![\w-])", rf"\b{kinds}\.{re.escape(name)}(?![\w-])", rf"""\.{kinds}\["{re.escape(name)}"\]"""]
        plain = re.escape(name)
        if its.get("ordinaryWord") or name in ORDINARY:
            ways += [rf"[`\"']{plain}[`\"']", rf"\b{plain} (?:plugin|agent|driver)\b", rf"\b(?:plugin|agent|driver) {plain}(?![\w-])"]
        else:
            words.add(name)
        ways += [rf"(?<![\w-]){re.escape(w)}(?!\w)" for w in words if len(w) > 2 and w.lower() not in ORDINARY]
        found[c] = re.compile("|".join(ways))
        built.own[c] = keys(its.get("settings"))
        if its.get("builtOn"):
            built[c].add(its["builtOn"])
        if its.get("pages"):
            built["web"].add(c)
    found["web"] = re.compile(r"(?<![\w/-])web/\w")
    return found, built


ALWAYS = {("src/services/delegation", "drivers/orchestrator"), ("src/services/delegation", "plugins/orchestrator"), ("drivers/orchestrator", "plugins/orchestrator"),
          ("plugins/orchestrator", "drivers/orchestrator"), ("drivers/web", "web"), ("web", "drivers/web")}  # CMP-10, and CI-53 where no manifest says it yet
UNTIL = re.compile(r"Example roles|The migration script|How step 6\.1 is made")  # CMP-10: the example roles', and what goes
TABLE = "CMP-10"  # whose table says who may name whom


def named(text, c, names, built, owner):
    """{component: how a text of c's names it} of those that it may not."""
    found = defaultdict(set)
    plain = re.sub(r"claude-sandbox[\w-]*|(?<![\w-])claude-agent(?![\w-])(?::[\w.<>-]+)?", " ", text)  # the project's own name with what is made of it, and the session images'; where a link leads counts too
    for other, way in names.items():
        found[other] |= {m[0] for m in way.finditer(plain) if m[0].strip("`\"'") not in built.own.get(c, ()) or m[0][0] not in "`\"'"}
    for m in ID.finditer(plain):
        its = owner.get(f"{m[1]}-{m[2]}", "")
        if its in names:
            found[its].add(m[0])
    return {o: how for o, how in found.items() if how and o != c and o not in built[c] and (c, o) not in ALWAYS}


# --- tests ------------------------------------------------------------------------------------------------------------

def tests(files):
    """{ID: the names of the tests that name it, in their own name or in what they say of themselves}."""
    found = defaultdict(set)
    for path, text in files.items():
        if not TEST.search(path):
            continue
        if path.endswith(".py"):
            try:
                its = [(n.name, f"{n.name} {ast.get_docstring(n) or ''}") for n in ast.walk(ast.parse(text)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test")]
            except SyntaxError:
                continue
        else:
            its = [(m[2], m[2]) for m in re.finditer(r"\b(?:it|test|describe)(?:\.\w+)?\(\s*(['\"`])(.*?)\1", text)]
        for name, said in its:
            for m in re.finditer(r"([A-Za-z]{2,5})[-_](\d+)", said):
                found[f"{m[1].upper()}-{m[2]}"].add(name)
    return found


# --- the check ------------------------------------------------------------------------------------------------------------

def said(text):
    """The numbers and the texts in backticks of a requirement, without its IDs."""
    text = ID.sub(" ", move.bare(text))
    spans = {m[0] for m in re.finditer(r"`[^`]+`", text)}
    return spans | set(re.findall(r"(?<![\w.])\d+(?:\.\d+)*(?![\w.]*\w)", re.sub(r"`[^`]+`", " ", text)))


def split(files):
    found = {}
    for n, line in enumerate(files.get(SPLIT, "").splitlines(), 1):
        if line.strip() and not line.startswith(";"):
            m = re.fullmatch(r"([A-Z]+-\d+) from ([A-Z]+-\d+)", line.strip())
            if not m:
                raise move.Wrong(f"{SPLIT}:{n}: a line is `NEW-ID from OLD-ID`")
            found[m[1]] = m[2]
    return found


def check(before, after):
    was, now, wrong = requirements(before), requirements(after), []
    names, built = patterns(before, was)
    owner = {rid: c for rid, (c, *_) in was.items()}
    names2, built2 = patterns(after, now)
    owner2 = {rid: c for rid, (c, *_) in now.items()}
    of, tested, tested2 = split(after), tests(before), tests(after)
    changed = 0
    for rid in sorted({*was, *now}, key=lambda r: (r.partition("-")[0], int(r.partition("-")[2]))):
        if rid not in now:
            wrong.append(f"{rid} is gone")
            continue
        if rid not in was:
            if of.get(rid) not in was:
                wrong.append(f"{rid} is new, and {SPLIT} does not say of which requirement it was split")
            print(f"## {rid}, new in {now[rid][0]}: split from {of.get(rid, '?')}\n\nafter: {now[rid][3]}\n")
            continue
        if move.bare(was[rid][3]) == move.bare(now[rid][3]) and was[rid][:3] == now[rid][:3]:
            continue
        changed += 1
        other = named(was[rid][3], was[rid][0], names, built, owner)
        still = named(now[rid][3], now[rid][0], names2, built2, owner2)
        mentioned = {w for how in other.values() for w in how}
        gone = {x for x in said(was[rid][3]) - said(now[rid][3]) if x.strip("`\"") not in mentioned}
        parts = [n for n, o in of.items() if o == rid]
        kept = "".join(now[n][3] for n in parts if n in now)
        gone = {x for x in gone if x not in said(kept)}
        print(f"## {rid}, {was[rid][0]}" + (f" → {now[rid][0]}" if was[rid][0] != now[rid][0] else "") + (f", {was[rid][2]} → {now[rid][2]}" if was[rid][2] != now[rid][2] else ""))
        print(f"\nbefore: {was[rid][3]}\n\nafter: {now[rid][3]}\n")
        print(f"names no longer: {', '.join(sorted(mentioned - {w for how in still.values() for w in how})) or 'none'}")
        if still:
            print(f"names still: {', '.join(sorted(still))}")
        print(f"numbers and texts gone beside: {', '.join(sorted(gone)) or 'none'}")
        if parts:
            print(f"split off: {', '.join(parts)}")
        print(f"tests: {', '.join(sorted(tested2[rid])) or 'none names it'}\n")
        if not other and rid not in of:
            wrong.append(f"{rid} has changed, though it named no component that it is not built on, and {SPLIT} says of nothing that it took over")
        for name in sorted(tested[rid] - tested2[rid]):
            wrong.append(f"{rid}: the test {name} named it, and is gone or names it no more")
    rest, rest2 = move.held(before)[2], move.held(after)[2]
    for title, lines in (("gone", rest - rest2), ("new", rest2 - rest)):
        its = [f"{doc}: {line}" for doc, rid, line in lines if not rid]
        if its:
            print(f"## Other text of the documents, {title}\n\n" + "\n".join(its) + "\n")
    print(f"{changed} requirements changed, {len(set(now) - set(was))} new, {len(was)} before")
    return wrong


def left(files):
    reqs = requirements(files)
    names, built = patterns(files, reqs)
    owner = {rid: c for rid, (c, *_) in reqs.items()}
    n, by = 0, defaultdict(int)
    for rid, (c, _, path, text) in reqs.items():
        found = {} if UNTIL.search(path) or rid == TABLE else named(text, c, names, built, owner)
        if found:
            n, by[c] = n + 1, by[c] + 1
            print(f"{rid:9} {c}: " + "; ".join(f"{o} ({', '.join(sorted(how))})" for o, how in sorted(found.items())))
    print(f"{n} requirements name another component: " + ", ".join(f"{c} {k}" for c, k in sorted(by.items(), key=lambda x: -x[1])))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("do", choices=("check", "left"))
    p.add_argument("commits", nargs="*")
    p.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    a = p.parse_args(argv)
    try:
        if a.do == "left":
            left(tree(a.root, a.commits[0] if a.commits else None))
            return 0
        if len(a.commits) not in (1, 2):
            p.error("check MOVED [CLEARED]")
        wrong = check(tree(a.root, a.commits[0]), tree(a.root, a.commits[1] if len(a.commits) == 2 else None))
    except move.Wrong as e:
        wrong = [str(e)]
    for line in wrong:
        print(f"❌ {line}", file=sys.stderr)
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
