"""The links in the documents lead somewhere (REQUIREMENTS.md, "Components": CMP-06): `tests/unit/test_links.py`, run as CI runs it (CI-52), fails naming the
file, the line and the link. Read through the check itself on a copy of this checkout (architecture.py), made once for the module, with documents of the
test's own: broken links, each at a line the test knows, and beside them links that hold. That it passes on this checkout is CI's own check (CI-52)."""
from __future__ import annotations

import subprocess
import sys

import pytest

from acceptance import architecture as arch

CHECK = "tests/unit/test_links.py"
TARGET = '# Target\n\n## A heading, with `code` & more\n\nText.\n\n<a id="by-hand"></a>\n### Twice\n\n### Twice\n\n```\n## In a block\n```\n'
FILES = {"zz/target.md": TARGET, "src/common/spec/zz-target.md": TARGET, "zz/picture.svg": "<svg/>\n"}
BROKEN = {  # {id: (the document, the line, the link the check is to name)}
    "no such file": ("zz/a.md", "See [it](gone.md).", "gone.md"),
    "no such file, up a folder": ("src/common/spec/zz-b.md", "See [it](../../gone/spec/REQUIREMENTS.md).", "../../gone/spec/REQUIREMENTS.md"),
    "no such heading": ("zz/c.md", "See [it](target.md#gone).", "target.md#gone"),
    "no such heading of its own": ("zz/d.md", "See [it](#gone).", "#gone"),
    "a heading in a block of code": ("zz/e.md", "See [it](target.md#in-a-block).", "target.md#in-a-block"),
    "a third of two": ("zz/f.md", "See [it](target.md#twice-2).", "target.md#twice-2"),
    "beside one that holds": ("zz/g.md", "See [it](target.md) and [that](gone.md#x).", "gone.md#x"),
    "a component's": ("plugins/zz/README.md", "See [it](../gone/README.md).", "../gone/README.md"),
}
HOLDING = {
    "a file": ("zz/h.md", "See [it](target.md), [a picture](picture.svg) and ![it](picture.svg)."),
    "a folder": ("zz/i.md", "See [the core](../src/) and [the plugins](../plugins)."),
    "a heading": ("zz/j.md", "See [it](target.md#a-heading-with-code--more)."),
    "an anchor": ("zz/k.md", "See [it](target.md#by-hand)."),
    "the second of two headings": ("zz/l.md", "See [it](target.md#twice-1)."),
    "elsewhere": ("zz/m.md", "See [it](https://example.com/gone.md#x) and [mail](mailto:a@example.com)."),
    "no link: code": ("zz/n.md", "Write `[it](gone.md)`."),
    "from a component up": ("src/common/spec/zz-o.md", "See [it](../../../zz/target.md#by-hand)."),
    "an experiment's": ("lab/zz/README.md", "See [it](gone.md)."),
    "a page of research's": ("research/zz.md", "See [it](gone.md)."),
}


@pytest.fixture(scope="module")
def verdict(tmp_path_factory):
    root = arch.copy_checkout(tmp_path_factory.mktemp("links"))
    for path, text in FILES.items():
        arch.write(root / path, text)
    for path, line, *_ in [*BROKEN.values(), *HOLDING.values()]:
        arch.write(root / path, f"# A document\n\n{line}\n")
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    assert (root / CHECK).is_file(), f"there is no {CHECK}: nothing checks the links (CMP-06)"
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-vv", "--tb=short", "-p", "no:cacheprovider", CHECK], cwd=root, capture_output=True, text=True, timeout=600)
    return arch.Verdict(done.returncode, done.stdout + done.stderr)


@pytest.mark.parametrize("key", BROKEN)
def test_cmp_06_a_link_that_leads_nowhere_fails_with_the_file_the_line_and_the_link(verdict, key):
    path, line, link = BROKEN[key]
    assert verdict.code == 1, f"the check passes, though {path} says {line!r}"
    said = [one for one in verdict.out.splitlines() if f"{path}:3" in one]
    assert said and any(link in one for one in said), f"{path}:3, {line!r}, is not named with its link: {said}\n{verdict.out[-3000:]}"


@pytest.mark.parametrize("key", HOLDING)
def test_cmp_06_a_link_that_holds_or_is_not_checked_is_not_reported(verdict, key):
    path, line = HOLDING[key]
    assert f"{BROKEN['no such file'][0]}:3" in verdict.out, "the check says nothing of what it is to find, so its silence here says nothing"
    assert path not in verdict.out, f"{path} says {line!r}"
