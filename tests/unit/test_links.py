"""The links in the documents lead somewhere (REQUIREMENTS.md, "Components": CMP-06): each relative link of a Markdown file outside lab/ and research/ to a file or a
folder of the repository, and its anchor to a heading or an `<a id>` there; one that does not is named by its file, its line and the link."""
from __future__ import annotations

import re
import subprocess
from functools import cache
from pathlib import Path
from urllib.parse import unquote

import pytest
from support.harness import REPO

UNREAD = ("lab/", "research/")
LINK = re.compile(r"(?<!\\)\]\(\s*<?([^\s()<>]+(?:\([^\s()]*\)[^\s()<>]*)*)>?(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)|^ {0,3}\[[^\]]+\]:\s+<?([^\s>]+)>?")
ELSEWHERE = re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*:|//")
CODE = re.compile(r"(`+)(?:(?!\1).)*?\1")
ANCHOR = re.compile(r"""<a\s[^>]*?(?:id|name)=["']([^"']+)["']""")


def tracked(root: Path) -> set[str]:
    listed = subprocess.run(["git", "-c", "core.quotePath=false", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=root, capture_output=True, text=True, check=True).stdout
    return {p for p in listed.splitlines() if (root / p).exists()}


def prose(text: str) -> list[tuple[int, str]]:
    """The lines of a document that lie in no block of code, each with its number."""
    found, fence = [], ""
    for n, line in enumerate(text.splitlines(), 1):
        mark = re.match(r"\s*(?:>\s*)*(`{3,}|~{3,})", line)
        if mark and (not fence or mark[1].startswith(fence)):
            fence = "" if fence else mark[1]
        elif not fence:
            found.append((n, line))
    return found


def slug(heading: str) -> str:
    """The anchor GitHub gives a heading: its text without markup, in lower case, letters, digits, `_`, `-` and spaces alone, each space a `-`."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", heading)
    text = re.sub(r"<[^>]+>", "", text).replace("`", "").replace("*", "")
    return re.sub(r"[^\w\- ]", "", text.strip().lower()).replace(" ", "-")


@cache
def anchors(file: Path) -> set[str]:
    found: dict[str, int] = {}
    ids = set()
    for _, line in prose(file.read_text()):
        ids.update(ANCHOR.findall(CODE.sub("", line)))
        if heading := re.match(r"#{1,6} +(.*?)(?: +#+)?\s*$", line):
            name = slug(heading[1])
            ids.add(name if name not in found else f"{name}-{found[name]}")
            found[name] = found.get(name, 0) + 1
    return ids


def broken(root: Path) -> list[str]:
    files = tracked(root)
    there = files | {str(up) for f in files for up in Path(f).parents}
    wrong = []
    for path in sorted(f for f in files if f.endswith(".md") and not f.startswith(UNREAD)):
        for n, line in prose((root / path).read_text()):
            for match in LINK.finditer(CODE.sub(lambda m: " " * len(m[0]), line)):
                link = match[1] or match[2]
                if ELSEWHERE.match(link):
                    continue
                target, _, anchor = link.partition("#")
                to = ((root / path).parent / unquote(target)).resolve() if target else root / path
                if not to.is_relative_to(root) or str(to.relative_to(root)) not in there:
                    wrong.append(f"{path}:{n}: {link}: there is no such file")
                elif anchor and not (to.suffix == ".md" and unquote(anchor) in anchors(to)):
                    wrong.append(f"{path}:{n}: {link}: there is no such heading, nor an <a id>")
    return wrong


def test_CMP_06_every_relative_link_leads_somewhere():
    if wrong := broken(REPO.resolve()):
        pytest.fail(f"{len(wrong)} links lead nowhere (CMP-06):\n" + "\n".join(wrong), pytrace=False)


@pytest.mark.parametrize("heading, wanted", [
    ("A heading, with `code` & more", "a-heading-with-code--more"), ("Stage 6: components on their own", "stage-6-components-on-their-own"),
    ("The host services' environment", "the-host-services-environment"), ("`run.sh` and [a link](x.md)", "runsh-and-a-link"), ("snake_case is kept", "snake_case-is-kept"),
])
def test_an_anchor_is_worked_out_as_github_does(heading, wanted):
    assert slug(heading) == wanted
