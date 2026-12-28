#!/usr/bin/env python3
"""The move of step 6.1 (REQUIREMENTS.md, "How step 6.1 is made": CMP-15, CMP-16): each component's requirements, models and architecture into its own spec/,
by the list move.txt beside this, with nothing reworded. The step's last commit removes this, with move.txt, move/ and cleared.py.

    python3 -I spec/models/move.py make [--root DIR]            makes the move in the working tree; stages and commits nothing
    python3 -I spec/models/move.py check BEFORE AFTER [--root]  CMP-16: status 0 where commit AFTER is BEFORE moved and nothing else (AFTER left out: the working tree);
                                                                else each difference, and status 1
    python3 -I spec/models/move.py where [--root DIR]           how much goes where

How the list reads (move.txt), one line each, `;` before a comment, `root` for what stays:

    REQUIREMENTS.md: HEADING PATH | COMPONENT | ID ... or *      the requirements directly under a heading; `*`: all that no other line of it names, with its introduction
    ARCHITECTURE.md: HEADING PATH | COMPONENT | *                what stands directly under a heading
    ARCHITECTURE.md: HEADING PATH | COMPONENT | from **TEXT      of it, from the line that begins so (with the anchor above it) to the next line that begins with ** or an anchor
    ARCHITECTURE.md: HEADING PATH | COMPONENT | row TEXT         of it, the table's row whose first cell begins so
    MODEL: NAME | COMPONENT | NEW NAME | COMPONENT ... or *      a model, or the part of it that has the clauses of these components' requirements; `*`: what no other part takes
    MODEL: NAME | COMPONENT | NEW NAME | ... | wide (assert ...) `wide`: with every constraint that speaks of a variable of its own, and all that these bring in
    MODEL: ... | (define-fun NAME ...) (assert ...)              each form in the place of the one of the same name (an outcome's too), a new declaration before the next of these, a constraint at the end;
                                                              what stands in {braces} after one is its comment

What one of the parts of a divided model has as its README.md lies beside this, written by hand: move/<component, `/` as `+`>/<name>.md.
What `make` writes and what `check` holds it to are apart: `check` shares with it only how a document, a model and the list are read. The standard library alone."""
import argparse
import hashlib
import posixpath
import re
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

HERE, ROOT = "spec/models", "root"
REQS, ARCH = ("REQUIREMENTS.md", "SECURITY.md"), "ARCHITECTURE.md"
DOCS = (*REQS, ARCH)
BULLET = re.compile(r"- \*\*([A-Z]+-\d+)\*\*(.*)", re.S)
LINK = re.compile(r"(\]\()([^)\s]+)(\))")
CODE = re.compile(r"(`+)(?:(?!\1).)*?\1")
UNREAD = ("lab/", "research/")  # their links are nobody's to check (CMP-06)
TITLE = {"REQUIREMENTS.md": ("Requirements", "What `{c}` shall do. What holds of more than one component is in [the root's requirements]({up}spec/REQUIREMENTS.md)."),
         "SECURITY.md": ("Security requirements", "What `{c}` shall do for security. What holds of more than one component is in [the root's]({up}spec/SECURITY.md)."),
         "ARCHITECTURE.md": ("Architecture", "How `{c}` is built. How the components stand together, and the rules, are in [the root's]({up}spec/ARCHITECTURE.md).")}


class Wrong(Exception):
    pass


# --- reading ------------------------------------------------------------------------------------------------

def folder(c):
    return "spec" if c == ROOT else f"{c}/spec"


def outside_code(line, change):
    """`change` applied to each link of a line that is not within a code span."""
    out, at = [], 0
    for span in CODE.finditer(line):
        # a link's text may be a code span: only a span that holds the whole link hides it
        if LINK.search(span[0]):
            out += [LINK.sub(change, line[at:span.start()]), span[0]]
            at = span.end()
    return "".join(out) + LINK.sub(change, line[at:])


def lines_of(text):
    """[(line, whether it is within a block of code or a fence of one)]."""
    found, fence = [], False
    for line in text.split("\n"):
        mark = line.lstrip().startswith("```")
        found.append((line, fence or mark))
        fence ^= mark
    return found


def bare(text):
    """A text with each link's target left out (SPEC-02)."""
    return "\n".join(line if code else outside_code(line, lambda m: "]") for line, code in lines_of(text))


def digest(text):
    return hashlib.sha256(" ".join(unicodedata.normalize("NFC", bare(text)).split()).encode()).hexdigest()[:12]


def slug(heading):
    """GitHub's anchor of a heading."""
    words = re.sub(r"\[([^]]*)\]\([^)]*\)", r"\1", heading).lower()
    return re.sub(r"[^\w\- ]", "", words).strip().replace(" ", "-")


class Section:
    """A heading (None: a document's beginning), `above`: the anchors right above it, and what stands directly under it: `intro`, its lines before the first requirement, and
    `blocks`, [ID, lines]."""

    def __init__(self, level, title, path):
        self.level, self.title, self.path = level, title, path
        self.above, self.intro, self.blocks = [], [], []

    @property
    def lines(self):
        return [*self.intro, *(line for _, its in self.blocks for line in its)]


def sections(text, bullets=True):
    found, path = [Section(0, None, ())], []
    for line, code in lines_of(text.rstrip("\n")):
        heading = None if code else re.match(r"(#{1,6}) +(.*?)\s*$", line)
        if heading:
            level, last = len(heading[1]), found[-1].blocks[-1][1] if found[-1].blocks else found[-1].intro
            above = []
            while last and re.fullmatch(r'(<a id="[^"]+"></a>\s*)+', last[-1]):
                above.insert(0, last.pop())
            path = [*path[:max(level - 2, 0)], heading[2]] if level > 1 else []
            found.append(Section(level, heading[2], tuple(" › ".join(path).split(" › ")) if path else ()))  # SECURITY.md writes a whole path as one heading
            found[-1].above = above
            continue
        bullet = None if code or not bullets else BULLET.match(line)
        if bullet:
            found[-1].blocks.append([bullet[1], [line]])
        elif found[-1].blocks:
            found[-1].blocks[-1][1].append(line)
        else:
            found[-1].intro.append(line)
    return found


def requirement(block):
    """SPEC-01: a requirement's text, of its block."""
    first, rest = BULLET.match(block[0])[2], block[1:]
    while rest and not rest[0].strip():
        rest = rest[1:]
    if rest and rest[0].startswith("```"):
        end = next(n for n, line in enumerate(rest[1:], 1) if line.startswith("```"))
        return "\n".join([first, *rest[1:end]])
    return first


class List:
    """move.txt."""

    def __init__(self, text):
        self.ids, self.star, self.cuts, self.models = defaultdict(dict), {}, defaultdict(list), defaultdict(list)
        for n, line in enumerate(text.split("\n"), 1):
            if not line.strip() or line.startswith(";"):
                continue
            what, c, *more = (part.strip() for part in line.split(" | "))
            kind, _, heading = what.partition(": ")
            if kind == "MODEL":
                self.models[heading].append((c, more[0], more[1].split(), more[2] if len(more) > 2 else ""))
                continue
            key = (kind, tuple(heading.split(" › ")))
            if more[0] == "*":
                if key in self.star:
                    raise Wrong(f"move.txt:{n}: a second `*` of {what}")
                self.star[key] = c
            elif re.match(r"(from|row) ", more[0]):
                self.cuts[key].append((*more[0].split(" ", 1), c))
            else:
                self.ids[key].update(dict.fromkeys(more[0].split(), c))

    def whose(self, doc, section, rid):
        key = (doc, section.path)
        found = self.ids[key].get(rid) or self.star.get(key)
        if not found:
            raise Wrong(f"{doc}: {' › '.join(section.path)}: {rid} is on no line of move.txt")
        return found


# --- a document's parts, by component --------------------------------------------------------------------------

def tidy(lines):
    """Without blank lines at its ends."""
    while lines and not lines[0].strip():
        lines = lines[1:]
    while lines and not lines[-1].strip():
        lines = lines[:-1]
    return lines


def groups(section, cuts):
    """What stands under a heading of ARCHITECTURE.md, divided: [(the cut or None, its lines)], in order; and of a table whose rows are divided, each row by itself."""
    if any(kind == "row" for kind, _, _ in cuts):
        lines = tidy(section.intro)
        head = next(n for n, line in enumerate(lines) if line.startswith("|---"))
        found = [(None, lines[:head + 1])]
        for line in lines[head + 1:]:
            cut = next((c for c in cuts if line.startswith(f"| {c[1]}")), None)
            found.append((cut, [line]))
        return found, lines[head - 1:head + 1]
    found, code, blank, taking = [[None, []]], False, True, None
    for n, line in enumerate(section.intro):
        after_anchor = n and section.intro[n - 1].startswith("<a id") and not section.intro[n - 1].rstrip().endswith("*")
        starts = not code and line.startswith(("**", "<a id")) and blank and not after_anchor
        if starts:
            text = line if line.startswith("**") else next((x for x in section.intro[n + 1:] if not x.startswith("<a id")), "")
            cut = next((c for c in cuts if text.startswith(c[1])), None)
            if cut is not None or taking is not None:
                found.append([cut, []])
            taking = cut
        found[-1][1].append(line)
        code ^= line.lstrip().startswith("```")
        blank = not line.strip()
    return [(cut, its) for cut, its in found if tidy(its)], None


def divided(doc, text, listed):
    """{component: [(section, [(its lines, where they begin)])]}: what each has of a document, in the document's order; the headings that it has come with what is above them."""
    parts, used = defaultdict(dict), set()
    every = sections(text, bullets=doc != ARCH)
    for n, s in enumerate(every):
        key, out = (doc, s.path), defaultdict(list)
        if doc == ARCH:
            cuts = listed.cuts.get(key, [])
            whole = listed.star.get(key) or (ROOT if s.level <= 1 else None)
            its, head = groups(s, cuts) if tidy(s.intro) else ([], None)
            if its and not whole:
                raise Wrong(f"{doc}: {' › '.join(s.path)}: on no line of move.txt")
            for cut, lines in its:
                c = cut[2] if cut else whole
                if head and cut and not out[c]:
                    out[c].append(head)
                out[c].append(lines)
                used.add((key, cut))
            missing = [c for c in cuts if (key, c) not in used]
            if missing:
                raise Wrong(f"{doc}: {' › '.join(s.path)}: move.txt divides it by what is not there: {missing}")
        else:
            if tidy(s.intro):
                out[listed.star.get(key, ROOT)].append(s.intro)
            for rid, lines in s.blocks:
                out[listed.whose(doc, s, rid)].append(lines)
            gone = set(listed.ids[key]) - {rid for rid, _ in s.blocks}
            if gone:
                raise Wrong(f"{doc}: {' › '.join(s.path)}: move.txt names what is not there: {sorted(gone)}")
        for c, its in out.items():
            parts[c][n] = its
    known = {(doc, s.path) for s in every}
    for key in {*listed.star, *listed.ids, *listed.cuts}:
        if key[0] == doc and key not in known:
            raise Wrong(f"move.txt: {doc} has no heading {' › '.join(key[1])}")
    return every, parts


def most(every, by, n):
    """Of a heading, the component that has the most of what stands under it."""
    under = Counter({c: sum(len(lines) for k, its in by[c].items() if every[k].path[:len(every[n].path)] == every[n].path for lines in its) for c in by})
    return max(sorted(under), key=lambda c: under[c])


def written(doc, c, every, by):
    """A component's document."""
    its = by[c]
    keep = set(its)
    for n in its:
        level = every[n].level
        for up in range(n - 1, -1, -1):
            if every[up].level < level and every[up].level > 1:
                keep.add(up)
                level = every[up].level
    if c == ROOT:
        keep |= {0, 1}
    out = []
    if c != ROOT:
        name, line = TITLE[doc]
        out += [f"# {name} of `{c}`", "", line.format(c=c, up="../" * folder(c).count("/") + "../"), ""]
    for n in sorted(keep):
        s = every[n]
        if s.level:
            out += [*(s.above if s.above and most(every, by, n) == c else ()), f"{'#' * s.level} {s.title}", ""]
        body, bulleted = [], False
        for lines in its.get(n, []):
            starts = bool(lines) and bool(BULLET.match(lines[0]))
            if body and body[-1].strip() and lines and lines[0].strip() and not (starts and bulleted) and not lines[0].startswith("|"):
                body.append("")
            body += lines
            bulleted = starts and len(tidy(lines)) >= 1 and bool(lines[-1].strip())
        body = tidy(body)
        out += [*body, ""] if body else []
    return "\n".join(tidy(out)) + "\n"


# --- links ------------------------------------------------------------------------------------------------------

def anchors(text):
    """[(anchor, the number of the section it lies in)] in order, and {number of a heading: its anchor}."""
    found, own, seen, n = [], {}, Counter(), 0
    for line, code in lines_of(text):
        if code:
            continue
        found += [(a, n) for a in re.findall(r'<a id="([^"]+)"', line)] if not re.match(r"<a id", line) else []
        if re.match(r"<a id", line):
            found += [(a, None if line.rstrip().endswith("</a>") else n) for a in re.findall(r'<a id="([^"]+)"', line)]
        heading = re.match(r"(#{1,6}) +(.*?)\s*$", line)
        if heading:
            n += 1
            name = slug(heading[2])
            own[n] = f"{name}-{seen[name]}" if seen[name] else name
            seen[name] += 1
    return found, own


def by_id(text):
    return {a for line, code in lines_of(text) if not code for a in re.findall(r'<a id="([^"]+)"', line)}


class Links:
    """Where a link into one of the three documents leads once they are divided."""

    def __init__(self, before, parts, new):
        self.heading, self.id, self.star = {}, {}, {}
        for doc, (every, by) in parts.items():
            _, own = anchors(before[f"spec/{doc}"])
            path = {n: own[n] for n in own}
            for n, anchor in path.items():
                self.heading[doc, anchor] = {}
            for c, text in new[doc].items():
                file = f"{folder(c)}/{doc}"
                _, here = anchors(text)
                titles = [(s.level, s.title) for s in sections(text, bullets=False) if s.level]
                at = 0
                for m, title in enumerate(titles, 1):  # each heading here is the next one of that name there, under the same headings
                    if c != ROOT and m == 1:
                        continue
                    n = next(k for k in range(at + 1, len(every)) if (every[k].level, every[k].title) == title and self.fits(every, k, text, m))
                    at = n
                    self.heading[doc, own[n]][c] = f"{file}#{here[m]}"
                for a in by_id(text):
                    self.id[doc, a] = c, f"{file}#{a}"
            for n, anchor in own.items():
                self.star[doc, anchor] = most(every, by, n)

    @staticmethod
    def fits(every, k, text, m):
        its = [s for s in sections(text, bullets=False) if s.level][m - 1]
        return every[k].path == its.path

    def of(self, doc, anchor, reader):
        """The new target of a link to spec/<doc>#<anchor> in a file that is `reader`'s."""
        if not anchor:
            return f"spec/{doc}"
        if (doc, anchor) in self.id:
            return self.id[doc, anchor][1]
        there = self.heading.get((doc, anchor))
        if not there:
            raise Wrong(f"a link to {doc}#{anchor}, which leads nowhere")
        for c in (reader, self.star[doc, anchor], ROOT, *there):
            if c in there:
                return there[c]


def relinked(text, was, now, reader, links, moved):
    """A text with each relative link led on from where the file is now; `moved`: {path of before: path of now} of other files."""
    def change(m):
        target = m[2]
        if re.match(r"[a-z][a-z0-9+.-]*:|<", target):
            return m[0]
        path, _, anchor = target.partition("#")
        full = posixpath.normpath(posixpath.join(posixpath.dirname(was), path)) if path else was
        doc = full.removeprefix("spec/")
        if full.startswith("spec/") and doc in DOCS:
            if not path and now == was == full and not links.heading.get((doc, anchor)) and (doc, anchor) not in links.id:
                return m[0]
            to = links.of(doc, anchor, reader)
        elif not path:
            return m[0]
        else:
            to = moved.get(full, full) + ("#" + anchor if anchor else "")
        file, _, rest = to.partition("#")
        new = "" if file == now and rest else posixpath.relpath(file, posixpath.dirname(now) or ".") + ("/" if path.endswith("/") else "")
        return m[1] + new + ("#" + rest if rest else "") + m[3]
    return "\n".join(line if code else outside_code(line, change) for line, code in lines_of(text))


# --- models ----------------------------------------------------------------------------------------------------------

TOKEN = re.compile(r'\s+|;[^\n]*|\(|\)|"(?:[^"]|"")*"|\|[^|]*\||[^\s()";|]+')
REF = re.compile(r"([A-Z]+-\d+)@([0-9a-f]{12})")


def nodes(source):
    """A model's top-level forms: [(what stands before it on lines of its own, itself, the rest of its last line)], and what is left at the end."""
    found, depth, start, at, before = [], 0, 0, 0, 0
    while at < len(source):
        m = TOKEN.match(source, at)
        if not m:
            raise Wrong(f"line {source.count(chr(10), 0, at) + 1}: no SMT-LIB")
        if m[0] == "(":
            start = at if not depth else start
            depth += 1
        elif m[0] == ")":
            depth -= 1
            if not depth:
                end = source.find("\n", m.end())
                end = len(source) if end < 0 else end
                rest = source[m.end():end]
                if rest.strip() and not rest.lstrip().startswith(";"):  # another form on the line
                    end, rest = m.end(), ""
                found.append((source[before:start], source[start:m.end()], rest))
                at = before = end
                continue
        at = m.end()
    return found, source[before:]


def head(form):
    return re.match(r"\(\s*([\w!-]+)", form)[1]


def atoms(form):
    return {t for t in TOKEN.findall(form) if t.strip() and t[0] not in '();"'}


DECLARES = ("declare-const", "declare-fun", "define-fun", "declare-datatype", "declare-datatypes", "define-sort", "declare-sort")


def names(form):
    """What a declaration declares: its name, and a datatype's constructors; of an outcome its name."""
    words = [t for t in TOKEN.findall(form) if t.strip() and t[0] not in ";"]
    return {t for t in words[2:] if t not in "()"} if head(form).startswith("declare-datatype") else {words[2]}


def words(form):
    """What a declaration or an outcome is called."""
    return [t for t in TOKEN.findall(form) if t.strip() and t[0] not in ";"][2]


def section_entries(form):
    return re.findall(r'"((?:[^"]|"")*)"', form)


class Models:
    def __init__(self, before, listed, owner, texts):
        """`owner`: {ID: component}; `texts`: {ID: its text}."""
        self.owner, self.texts, self.listed = owner, texts, listed
        self.source = {m[1]: text for path, text in before.items() if (m := re.fullmatch(r"spec/models/([^/]+)/\1\.smt2", path))}
        for name in set(listed.models) ^ set(self.source):
            raise Wrong(f"the model {name} is on no MODEL line of move.txt, or on one and not there")
        self.at = defaultdict(set)  # {(document, heading path): the components that have requirements directly under it}
        for (doc, path, rid) in texts["at"]:
            self.at[doc, path].add(owner[rid])

    def part(self, name, c, new, takes, more):
        """One part of a model: its text."""
        forms, end = nodes(self.source[name])
        wide, (given, last) = more.startswith("wide"), nodes(more.removeprefix("wide"))
        own = [f for _, f, _ in given]
        # what stands in braces after a form is its comment
        said = dict(zip(own, [f"   ; {note}" if (note := after.strip(" {}")) else "" for after in [*(above for above, _, _ in given[1:]), given[-1][2] + last]])) if given else {}
        added = [f for f in own if head(f) == "assert"]
        forms, fresh = list(forms), []
        for f in own:
            at = next((n for n, (_, old, _) in enumerate(forms) if head(old) in (*DECLARES, "outcome") and words(old) == words(f)), None) if f not in added else None
            if at is not None:
                forms[at:at + 1] = [*(("\n" * (n < 2), new, said[new]) for n, new in enumerate(fresh)), ("\n", f, said[f] or ("" if head(f) == "declare-const" else forms[at][2]))]
                fresh = []
            elif f not in added:
                fresh.append(f)
        others = {o for oc, _, ots, _ in self.listed.models[name] for o in (oc, *ots) if (oc, ots) != (c, takes) and o != "*"}
        mine = (lambda o: o not in others or o in (c, *takes)) if "*" in takes else (lambda o: o in (c, *takes))
        alone = len(self.listed.models[name]) == 1
        ids = {rid for _, f, _ in forms if head(f) in ("clause", "not-modelled") or f.startswith("(waive redundancy") for rid, _ in REF.findall(f)[:1] if alone or mine(self.owner[rid])}
        keep = self.kept(forms, ids, wide) if not alone else {n for n in range(len(forms))}
        out = []
        for n, (above, form, rest) in enumerate(forms):
            if head(form) == "sections":
                out.append((above if alone else f"; The part of the model `{name}` of before step 6.1 that is `{c}`'s (FORMAL_MODEL.md says how a model is read).\n\n", self.sections(form, c, ids), rest))
            elif n in keep:
                out.append((above, REF.sub(lambda m: f"{m[1]}@{digest(self.texts[m[1]])}", form), rest))
            elif re.search(r"^; ---", above, re.M):  # a banner stands for what comes after it
                out.append((above, "", ""))
        text = self.banners(out) if not alone else "".join(a + f + r for a, f, r in out) + end
        if added:
            text = text.rstrip("\n") + "\n\n; What holds in each situation of this part.\n" + "\n".join(f + said[f] for f in added) + "\n"
        return re.sub(r"\n{3,}", "\n\n", text).strip("\n") + "\n"

    @staticmethod
    def banners(out):
        """Without the banners under which nothing is left."""
        text, held = [], ""
        for above, form, rest in out:
            banner = [line for line in above.split("\n") if line.startswith("; ---")]
            if form:
                text.append((("\n" + held + "\n\n") if held and not banner else "") + above + form + rest)
                held = ""
            elif banner:
                held = banner[-1]
        return "".join(text)

    @staticmethod
    def kept(forms, ids, wide):
        """The numbers of the forms a part has: its clauses, marks and waivers, the declarations they use and those these use, and each constraint that speaks of variables among them alone.
        One that brings others in is left out, so that the part allows more situations and its check is the stricter; `wide`: it comes too, with what it speaks of."""
        declared = {name: n for n, (_, f, _) in enumerate(forms) if head(f) in DECLARES for name in names(f)}
        variables = {name for name, n in declared.items() if head(forms[n][1]) in ("declare-const", "declare-fun")}
        outcomes = {TOKEN.findall(f)[3]: n for n, (_, f, _) in enumerate(forms) if head(f) == "outcome"}
        keep = {n for n, (_, f, _) in enumerate(forms) if head(f) in ("clause", "not-modelled") and REF.search(f)[1] in ids or f.startswith("(waive redundancy") and REF.search(f)[1] in ids}
        demanded = {o for n in keep if head(forms[n][1]) == "clause" for o in outcomes if re.search(rf"\({re.escape(o)} [^()\s]+\)", forms[n][1])}
        keep |= {outcomes[o] for o in demanded}
        keep |= {n for n, (_, f, _) in enumerate(forms) if f.startswith("(waive gap") and TOKEN.findall(f)[5] in demanded}
        while True:
            used = set().union(*(atoms(forms[n][1]) for n in keep if head(forms[n][1]) != "outcome")) if keep else set()
            for n in keep:
                if head(forms[n][1]) == "outcome":  # its name and its values are no declarations
                    used |= atoms(forms[n][1][forms[n][1].index(")") + 1:])
            more = {declared[a] for a in used if a in declared}
            speaks = {a for a in used if a in variables}
            its = {n: Models.reach(f, forms, declared, variables) for n, (_, f, _) in enumerate(forms) if head(f) == "assert"}
            more |= {n for n, of in its.items() if (speaks & of if wide else of and of <= speaks)}
            if more <= keep:
                return keep
            keep |= more

    @staticmethod
    def reach(form, forms, declared, variables, seen=None):
        """The variables a form speaks of, through what it uses."""
        seen, found = seen if seen is not None else set(), set()
        for a in atoms(form):
            if a in variables:
                found.add(a)
            elif a in declared and declared[a] not in seen and head(forms[declared[a]][1]) == "define-fun":
                seen.add(declared[a])
                found |= Models.reach(forms[declared[a]][1], forms, declared, variables, seen)
        return found

    def sections(self, form, c, ids):
        entries = []
        for entry in section_entries(form):
            doc, _, path = entry.partition(": ")
            key = (doc, tuple(path.split(" › ")))
            if key not in self.at:
                raise Wrong(f"a model names {entry}, under which no requirement stands")
            here = {self.owner[rid] for d, p, rid in self.texts["at"] if (d, p) == key and rid in ids}
            entries += [f'  "{"" if o == c else folder(o) + "/"}{entry}"' for o in sorted(here, key=lambda o: (o != c, o != ROOT, o))]
        return "(sections\n" + "\n".join(entries) + ")"


# --- the move -------------------------------------------------------------------------------------------------------------

def moved(before):
    """{path: its text once moved, None for what is gone}, of a tree {path: text}: what changes alone."""
    listed = List(before[f"{HERE}/move.txt"])
    parts = {doc: divided(doc, before[f"spec/{doc}"], listed) for doc in DOCS}
    owner, texts = {}, {"at": []}
    for doc in REQS:
        for s in parts[doc][0]:
            for rid, lines in s.blocks:
                if rid in owner:
                    raise Wrong(f"{rid} is there twice")
                owner[rid] = listed.whose(doc, s, rid)
                texts[rid] = requirement(lines)
                texts["at"].append((doc, s.path, rid))
    new = {doc: {c: written(doc, c, every, by) for c in by} for doc, (every, by) in parts.items()}
    links = Links(before, parts, new)
    models = Models(before, listed, owner, texts)
    out, files = {}, {}
    for name, its in listed.models.items():
        for path in [p for p in before if p.startswith(f"{HERE}/{name}/")]:
            if [c for c, *_ in its] == [ROOT] and its[0][1] == name:
                continue
            out[path] = None
            if len(its) == 1:
                files[path] = f"{folder(its[0][0])}/models/{its[0][1]}/{posixpath.basename(path).replace(name + '.smt2', its[0][1] + '.smt2')}"
    readmes = {}
    for name, its in listed.models.items():
        for c, new_name, takes, more in its:
            place = f"{folder(c)}/models/{new_name}"
            out[f"{place}/{new_name}.smt2"] = models.part(name, c, new_name, takes, more)
            if len(its) > 1:
                by_hand = f"{HERE}/move/{c.replace('/', '+')}/{new_name}.md"
                if by_hand not in before:
                    raise Wrong(f"{by_hand} is missing: the README.md of the part {new_name} of the model {name}")
                readmes[f"{place}/README.md"] = (by_hand, before[by_hand])
    for doc, by in new.items():
        for c, text in by.items():
            now = f"{folder(c)}/{doc}"
            out[now] = relinked(text, f"spec/{doc}", now, c, links, files) if c == ROOT else \
                "\n".join([*text.split("\n")[:4], relinked("\n".join(text.split("\n")[4:]), f"spec/{doc}", now, c, links, files)])
    out.update(dict.fromkeys((p for p in before if p.startswith(f"{HERE}/move/")), None))  # they are the parts' README.md now
    exempt(before, out, owner, texts)
    for now, (was, text) in readmes.items():
        out[now] = relinked(text, was, now, now.split("/spec/")[0] if "/spec/" in now else ROOT, links, files)
    for path, text in before.items():
        if not path.endswith(".md") or path.startswith((*UNREAD, f"{HERE}/move/")) or path in {f"spec/{d}" for d in DOCS}:
            continue
        if path in out and path not in files:
            continue
        now = files.get(path, path)
        reader = now.split("/spec/")[0] if "/spec/" in now else ROOT
        changed = relinked(text, path, now, reader, links, files)
        if now != path or changed != text:
            out[now] = changed
    return {p: t for p, t in out.items() if before.get(p) != t}


def exempt(before, out, owner, texts):
    """Each entry of the exempt list goes with its heading, one whose heading is divided with each part."""
    source, lists = before[f"{HERE}/exempt.txt"], defaultdict(str)
    forms, end = nodes(source)
    banner = {}
    for above, form, rest in forms:
        entry = section_entries(form)[0]
        doc, _, path = entry.partition(": ")
        there = sorted({owner[rid] for d, p, rid in texts["at"] if (d, p) == (doc, tuple(path.split(" › ")))})
        for c in there or [ROOT]:  # one under which no requirement stands stays
            lists[c] += (above.rstrip(" ") if c == ROOT else ("" if c in banner else "; What of this component's no model needs to name (SPEC-48, SPEC-49).\n\n")) + form + ("" if c == ROOT else "\n") + (rest if c == ROOT else "")
            banner[c] = True
    for c, text in lists.items():
        out[f"{folder(c)}/models/exempt.txt"] = re.sub(r"\n{3,}", "\n\n", text + (end if c == ROOT else "")).strip("\n") + "\n"


# --- the check (CMP-16) -------------------------------------------------------------------------------------------------------

def spec_folders(tree):
    return sorted({m[1] or "" for p in tree if (m := re.match(r"((?!lab/|research/).+/)?spec/(REQUIREMENTS|SECURITY|ARCHITECTURE|models/)", p)) and "/tests/" not in p and not p.startswith("tests/")})


def introduced(tree):
    """The documents of a component that do not begin with the one line that says whose they are."""
    found = []
    for f in spec_folders(tree):
        for doc in DOCS:
            text = tree.get(f"{f}spec/{doc}")
            if f and text is not None:
                name, line = TITLE[doc]
                wanted = f"# {name} of `{f.rstrip('/')}`\n\n{line.format(c=f.rstrip('/'), up='../' * (f.count('/') + 1))}\n\n"
                if not text.startswith(wanted):
                    found.append(f"{f}spec/{doc}: it does not begin with whose it is")
    return found


def held(tree):
    """What a tree says, apart from where: its requirements {ID: (folder, document, heading path, hash)}, its other lines, its headings, its models' and lists' forms."""
    reqs, twice, rest, heads, forms, exempted = {}, [], Counter(), set(), Counter(), set()
    for f in spec_folders(tree):
        for doc in DOCS:
            text = tree.get(f"{f}spec/{doc}")
            if text is None:
                continue
            for s in sections(text, bullets=doc != ARCH):
                if s.level > 1:
                    heads.add((doc, s.path))
                lines = [*s.above, *s.intro]
                if f and s.level == 1:
                    lines = lines[2:]  # the one line that says whose the document is
                for rid, its in s.blocks:
                    if rid in reqs:
                        twice.append(rid)
                    reqs[rid] = f, doc, s.path, digest(requirement(its))
                    rest.update((doc, rid, bare(line)) for line in its if line.strip())
                rest.update((doc, "", bare(line)) for line in lines if line.strip())
        for path, text in tree.items():
            m = re.fullmatch(re.escape(f"{f}spec/models/") + r"([^/]+)/\1\.smt2", path)
            if m:
                for _, form, _ in nodes(text)[0]:
                    if head(form) in ("clause", "not-modelled", "waive"):
                        forms[REF.sub(lambda r: r[1], " ".join(form.split()))] += 1
        if f"{f}spec/models/exempt.txt" in tree:
            for _, form, _ in nodes(tree[f"{f}spec/models/exempt.txt"])[0]:
                entry, *reason = section_entries(form)
                exempted.add((entry, *reason))
    return reqs, twice, rest, heads, forms, exempted


def differences(before, after):
    listed, found = List(before[f"{HERE}/move.txt"]), []
    (was, _, rest, heads, forms, exempted), (now, twice, rest2, heads2, forms2, exempted2) = held(before), held(after)
    found += [f"{rid}: there twice" for rid in twice]
    for rid in sorted({*was, *now}):
        if rid not in now or rid not in was:
            found.append(f"{rid}: {'gone' if rid not in now else 'new'}")
            continue
        f, doc, path, its = was[rid]
        c = listed.ids[doc, path].get(rid) or listed.star.get((doc, path))
        wanted = ("" if c == ROOT else f"{c}/", doc, path)
        if now[rid][:3] != wanted:
            found.append(f"{rid}: it is in {now[rid][0]}spec/{now[rid][1]}, {' › '.join(now[rid][2])}, and move.txt has it in {wanted[0]}spec/{doc}, {' › '.join(path)}")
        if now[rid][3] != its:
            found.append(f"{rid}: its text is another (hash {its}, now {now[rid][3]})")
    table = {(doc, "", line) for doc in DOCS for (d, _, line) in rest if d == doc and line.startswith(("| Feature |", "|---|---|"))}  # a divided table's head stands in each part
    found += [f"{d}: gone, or fewer of: {r + ': ' if r else ''}{line[:160]}" for d, r, line in (rest - rest2)]
    found += [f"{d}: new, or more of: {r + ': ' if r else ''}{line[:160]}" for d, r, line in (rest2 - rest) if (d, r, line) not in table]
    found += [f"the heading {d}: {' › '.join(p)}: {'gone' if (d, p) in heads else 'new'}" for d, p in heads ^ heads2]
    found += [f"a model's clause, mark or waiver is {'gone' if forms[f] else 'new'}: {f[:200]}" for f in (forms - forms2) + (forms2 - forms)]
    found += [f"the exempt lists' entry {e[0]}: {'gone' if e in exempted else 'new or changed'}" for e in exempted ^ exempted2]
    theirs = re.compile(r"(.+/)?spec/(REQUIREMENTS\.md|SECURITY\.md|ARCHITECTURE\.md|models/.*)")
    models_readme = {}
    for path in sorted({*before, *after}):
        a, b = before.get(path), after.get(path)
        if a == b or theirs.fullmatch(path):
            continue
        if a is None or b is None or not path.endswith(".md") or bare(a) != bare(b):
            found.append(f"{path}: {'new' if a is None else 'gone' if b is None else 'changed, by more than where its links lead'}")
    # a model's README goes as it is, or, of a divided one, is the one written by hand
    for name, its in listed.models.items():
        for c, new, *_ in its:
            source = f"{HERE}/{name}/README.md" if len(its) == 1 else f"{HERE}/move/{c.replace('/', '+')}/{new}.md"
            place = f"{folder(c)}/models/{new}/README.md"
            models_readme[place] = source
            if bare(after.get(place, "")) != bare(before.get(source, "")):
                found.append(f"{place}: not {source}")
    found += [f"{path}: nobody's" for path in after if path.endswith("/README.md") and re.search(r"(^|/)spec/models/[^/]+/README\.md$", path) and path not in models_readme]
    # what a model declares and takes for given: of all this the solver's answers depend, and a clause may stand as it was over other situations
    made = moved(before)
    for path in sorted({p for p in (*made, *after) if p.endswith(".smt2") and "/spec/" in f"/{p}" and "/tests/" not in p}):
        if (made[path] if path in made else before.get(path)) != after.get(path):
            found.append(f"{path}: not the model that the move makes")
    found += introduced(after) + broken(after)
    return found


def broken(tree):
    """CMP-06, of the documents that the move writes."""
    known, found = {}, []
    folders = {posixpath.dirname(p) for p in tree} | {"/".join(p.split("/")[:n]) for p in tree for n in range(1, p.count("/") + 1)}
    for path, text in tree.items():
        if not path.endswith(".md") or path.startswith((*UNREAD, f"{HERE}/move/")):
            continue
        for n, (line, code) in enumerate(lines_of(text), 1):
            targets = []
            if not code:
                outside_code(line, lambda m: targets.append(m[2]) or m[0])
            for target in targets:
                if re.match(r"[a-z][a-z0-9+.-]*:", target):
                    continue
                file, _, anchor = target.partition("#")
                full = posixpath.normpath(posixpath.join(posixpath.dirname(path), file)) if file else path
                if full not in tree and full not in folders and full != ".":
                    found.append(f"{path}:{n}: the link {target} leads to no file")
                elif anchor and full.endswith(".md"):
                    if full not in known:
                        known[full] = by_id(tree[full]) | set(anchors(tree[full])[1].values())
                    if anchor not in known[full]:
                        found.append(f"{path}:{n}: the link {target} leads to no heading and no anchor")
    return found


# --- trees ------------------------------------------------------------------------------------------------------------------------

def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, check=True).stdout


def readable(path):
    return path.endswith((".md", ".smt2", ".txt")) or "/spec/" in f"/{path}"


def working(root):
    paths = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").decode().split("\0")
    return {p: (root / p).read_text(errors="replace") if readable(p) else "" for p in paths if p and (root / p).is_file()}


def commit(root, rev):
    """A commit's tree; what is no document or model by the hash Git has of it."""
    tree, wanted = {}, []
    for entry in git(root, "ls-tree", "-r", "-z", rev).decode().split("\0"):
        if entry:
            meta, path = entry.split("\t", 1)
            tree[path] = meta.split()[2]
            if readable(path):
                wanted.append(path)
    done = subprocess.run(["git", "cat-file", "--batch"], cwd=root, input="".join(tree[p] + "\n" for p in wanted).encode(), capture_output=True, check=True).stdout
    at = 0
    for path in wanted:
        end = done.index(b"\n", at)
        size = int(done[at:end].split()[2])
        tree[path] = done[end + 1:end + 1 + size].decode(errors="replace")
        at = end + size + 2
    return tree


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("do", choices=("make", "check", "where"))
    p.add_argument("commits", nargs="*")
    p.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    a = p.parse_args(argv)
    try:
        if a.do == "check":
            if len(a.commits) not in (1, 2):
                p.error("check BEFORE [AFTER]")
            before = commit(a.root, a.commits[0])
            after = commit(a.root, a.commits[1]) if len(a.commits) == 2 else None
            if after is None:  # the working tree, everything but documents by its hash too
                after = {path: text if readable(path) else git(a.root, "hash-object", path).decode().strip() for path, text in working(a.root).items()}
            found = differences(before, after)
            for line in found:
                print(f"❌ {line}", file=sys.stderr)
            reqs = held(after)[0]
            print(f"{len(reqs)} requirements in {len({r[0] for r in reqs.values()})} folders: " + (f"{len(found)} differences" if found else "the move, and nothing but the move"))
            return 1 if found else 0
        tree = working(a.root)
        if a.do == "where":
            listed, count = List(tree[f"{HERE}/move.txt"]), Counter()
            for doc in REQS:
                every, by = divided(doc, tree[f"spec/{doc}"], listed)
                for s in every:
                    count.update(listed.whose(doc, s, rid) for rid, _ in s.blocks)
            print("\n".join(f"{n:5} {c}" for c, n in count.most_common()))
            print(f"{sum(count.values()):5} in all, {len(count) - 1} components beside the root")
            return 0
        changed = moved(tree)
        for path, text in changed.items():
            file = a.root / path
            if text is None:
                file.unlink()
                if not any(file.parent.iterdir()):
                    file.parent.rmdir()
            else:
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(text)
        print(f"{len(changed)} files written or removed; now: git add -A, the commit, and: python3 -I {HERE}/move.py check BEFORE AFTER")
        return 0
    except Wrong as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
