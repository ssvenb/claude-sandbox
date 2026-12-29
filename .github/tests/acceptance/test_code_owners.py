"""Acceptance tests of the repository's code owners (.github/spec/SECURITY.md, "Tests in CI": CI-31): whom GitHub takes as
the owner of a path, by the rule it documents ("About code owners"): the first CODEOWNERS file of .github/, the
root and docs/ counts, in it the last pattern that matches a path, and a pattern without an owner leaves the path
without one. That the person has write access is GitHub's to say: `gh api repos/OWNER/NAME/codeowners/errors`
names an owner without it."""
import re
import subprocess
from pathlib import Path

import pytest

from ci_tree import PAGES

ROOT = Path(__file__).resolve().parents[3]
PLACES = [".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"]  # in the order GitHub looks
OWNER = r"@[\w-]+(/[\w.-]+)?|[^@\s]+@[^@\s]+"  # a user, a team, an email address


def matches(pattern, path) -> bool:
    """Whether the CODEOWNERS pattern matches the file: gitignore's rule, but `docs/*` no deeper files."""
    body = pattern.strip("/")
    anchored = "/" in pattern.rstrip("/")
    parts = {"**/": "(.*/)?", "/**": "/.*", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    regex = "".join(parts.get(part) or re.escape(part) for part in re.split(r"(\*\*/|/\*\*$|\*\*|\*|\?)", body))
    if pattern.endswith("/"):
        regex += "/.*"
    elif not (anchored and body.split("/")[-1] == "*"):
        regex += "(/.*)?"
    return bool(re.fullmatch(regex if anchored else f"(.*/)?{regex}", path))


def owners(text, path) -> list:
    """The owners GitHub gives the file by this CODEOWNERS file; it skips a line of invalid syntax."""
    found = []
    for line in text.splitlines():
        pattern, *named = re.sub(r"(^|\s)#.*", "", line).split() or [""]
        if pattern and not re.search(r"^[!\\]|[\[\]]", pattern) and all(re.fullmatch(OWNER, n) for n in named) \
                and matches(pattern, path):
            found = named
    return found


def code_owners() -> str:
    found = [ROOT / place for place in PLACES if (ROOT / place).is_file()]
    assert found, "the repository has no CODEOWNERS file: no file has a code owner (CI-31)"
    return found[0].read_text()


def tracked() -> list:
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True)
    return listed.stdout.rstrip("\0").split("\0")


@pytest.mark.parametrize("text, path, expected", [
    ("* @a\n*.js @b #inline", "x/y.js", ["@b"]),
    ("*.js @b\n* @a", "x/y.js", ["@a"]),
    ("/build/logs/ @a", "build/logs/x/y", ["@a"]),
    ("/build/logs/ @a", "x/build/logs/y", []),
    ("docs/* @a", "docs/x.md", ["@a"]),
    ("docs/* @a", "docs/x/y.md", []),
    ("apps/ @a", "x/apps/y/z", ["@a"]),
    ("**/logs @a", "deeply/nested/logs/x", ["@a"]),
    ("/apps/ @a\n/apps/github", "apps/github/x", []),
    ("/apps/ @a\n/apps/github", "apps/githubs", ["@a"]),
    ("* @a\n!/apps/", "apps/x", ["@a"]),
])
def test_the_rule_the_tests_below_judge_by_gives_what_githubs_documentation_says(text, path, expected):
    assert owners(text, path) == expected


APPROVED = ("plugins/", "web/")  # what CI merges by itself once it is approved (CI-25)


def test_ci_31_one_person_owns_every_file_outside_plugins_and_web():
    """CI-31: every file there is, and those a pull request may add: at the root, beside the two folders with a like
    name, in a folder of their name elsewhere, and a CODEOWNERS file in each place GitHub looks."""
    text = code_owners()
    paths = [p for p in tracked() if not p.startswith(APPROVED)] + PLACES + [
        "new", ".new", "new/deeply/nested.py", ".github/workflows/new.yml", "docs/plugins", "docs/web", "spec/SECURITY.md"] + [
        f"{where}{name}{below}" for name in ("plugins", PAGES) for where, below in (("", ""), ("", ".md"), ("", "-new/a.py"), ("src/", "/a.py"), ("drivers/", "/deeply/a.py"), (".github/", "/a.py"))] + [
        "Plugins/a.py", "Web/a.ts"]
    found = {p: owners(text, p) for p in paths}
    without = [p for p, named in found.items() if not named]
    assert not without, f"no code owner: {without[:10]}"
    named = {tuple(n) for n in found.values()}
    assert len(named) == 1 and len(min(named)) == 1, f"not one and the same person: {named}"
    assert re.fullmatch(r"@[\w-]+", min(named)[0]), f"a team or an email address, not a person's account: {named}"


def test_ci_31_no_file_under_plugins_or_web_has_a_code_owner():
    """CI-31: every file there is, and those a pull request may add, a CODEOWNERS file, a nested folder of the same name and
    a `spec/` folder with security requirements included."""
    text = code_owners()
    paths = [p for p in tracked() if p.startswith(APPROVED)] + [f"{top}{below}" for top in APPROVED for below in (
        "new", ".new", "new/x.py", "new/deeply/nested/a.ts", "new/plugins/a.py", "new/.github/CODEOWNERS", "CODEOWNERS", "spec/SECURITY.md", "new/spec/SECURITY.md",
        "new/spec/models/new/new.smt2")]
    owned = {p: named for p in paths if (named := owners(text, p))}
    assert not owned, f"code owners: {dict(list(owned.items())[:10])}"
