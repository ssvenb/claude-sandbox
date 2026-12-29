"""Acceptance tests of what the example roles know of the components' own `spec/` folders (ORC-116, ORC-131, ORC-133, ORC-165, ORC-198, ORC-200, ORC-241,
ORC-242, ORC-303, ORC-304), through the role files `examples/roles/*.json`: the token's push paths and the briefing, bullet by bullet, whitespace-normalized
and case-folded, so that the tests fix what each requirement names and not its wording."""
import re

import pytest

from test_example_role_researcher import bullets, has, matches, token

# "any spec/ folder, the root's or a component's", however it is said.
EACH_SPEC = r"\b(any|every|each|all)\b[^.;]{0,60}`(\*\*/)?spec/[^`]*`|`(\*\*/)?spec/[^`]*`[^.;]{0,120}\bcomponents?\b|\bcomponents?\b[^.;]{0,120}`(\*\*/)?spec/[^`]*`"


def saying(name, *patterns) -> list:
    """The role's bullets that have each of the patterns."""
    return [b for b in (one.lower() for one in bullets(name)) if not has(b, *patterns)]


# --- ORC-165: what the requirements engineer may push ------------------------------------------------------------------------------

@pytest.mark.parametrize("path, allowed", [
    *((f"{where}spec/{file}", True) for where in ("", "plugins/a-plugin/", "src/common/", "src/services/a_service/") for file in
      ("REQUIREMENTS.md", "SECURITY.md", "ARCHITECTURE.md", "models/its/its.smt2", "models/exempt.txt")),
    ("spec/check.py", False), ("spec/tests/test_check.py", False), ("spec/FORMAL_MODEL.md", False), ("plugins/a-plugin/spec/notes.md", False),
    ("plugins/a-plugin/README.md", False), ("REQUIREMENTS.md", False), ("plugins/a-plugin/REQUIREMENTS.md", False), ("README.md", False), ("src/common/host/x.py", False),
    *((f".github/spec/{file}", True) for file in ("REQUIREMENTS.md", "SECURITY.md", "ARCHITECTURE.md", "models/ci/ci.smt2")),
    (".github/tests/acceptance/test_x.py", False), (".github/workflows/tests.yml", False),
    ("tests/acceptance/test_x.py", False), (".github/ci.py", False),
    ("lab/001-x/spec/REQUIREMENTS.md", False), ("lab/001-x/spec/models/its/its.smt2", False), ("research/spec/SECURITY.md", False),
])
def test_orc_165_the_requirements_engineer_may_push_the_documents_and_models_of_every_spec_folder_alone(path, allowed):
    """ORC-165: `allowedPaths` lets the file through and none of `deniedPaths` holds it, or a push that changes it is refused."""
    its = token("requirements-engineer")
    may = any(matches(g, path) for g in its["allowedPaths"]) and not any(matches(g, path) for g in its.get("deniedPaths", []))
    assert may is allowed, f"{path}: allowed {its['allowedPaths']}, denied {its.get('deniedPaths')}"


def test_orc_165_the_push_paths_are_those_the_requirement_names():
    its = token("requirements-engineer")
    assert set(its["allowedPaths"]) == {"**/spec/REQUIREMENTS.md", "**/spec/SECURITY.md", "**/spec/ARCHITECTURE.md", "**/spec/models/**"}
    assert set(its.get("deniedPaths", [])) == {"lab/**", "research/**"}


def test_orc_165_the_requirements_engineer_is_briefed_to_change_no_other_file():
    """ORC-165: the bullet that names what it edits names every `spec/` folder's; no code, tests or configuration."""
    assert saying("requirements-engineer", r"\bonly files\b|\bno other file\b|\balone\b", r"requirements\.md", r"security\.md", r"architecture\.md", r"\bmodels\b", r"\bcomponents?\b")
    assert saying("requirements-engineer", r"change no code, tests or configuration")


# --- ORC-303: where it writes a requirement -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("what, patterns", [
    ("into the component's own spec/", [r"`spec/`", r"\bcomponent\b[^.;]{0,60}\bconcerns?\b|\bconcerns?\b[^.;]{0,60}\bcomponent\b", r"\bmodel", r"\barchitecture"]),
    ("into the root's what concerns several, saying which", [r"\broot", r"\bmore than one component\b|\bseveral components\b", r"\b(say|name|saying|naming)\b[^.;]{0,40}\bwhich\b"]),
    ("one that says something of two split", [r"\bsplit", r"\btwo components\b", r"\beach\b"]),
    ("the next free number in every spec/ folder", [r"\b(next|free)\b[^.;]{0,30}\bnumber\b", r"\b(every|each|all)\b[^.;]{0,60}`(\*\*/)?spec/`"]),
    ("a conflict looked for in every spec/ folder", [r"\bconflict", r"\b(every|each|all)\b[^.;]{0,60}`(\*\*/)?spec/`"]),
], ids=lambda v: v if isinstance(v, str) else "")
def test_orc_303_the_requirements_engineer_is_briefed_where_a_requirement_goes(what, patterns):
    assert saying("requirements-engineer", *patterns), f"no bullet says: {what}"


# --- ORC-304, ORC-116: what the reviewer looks at -------------------------------------------------------------------------------------

def test_orc_304_the_reviewer_reads_the_root_s_documents_and_those_of_each_component_changed():
    assert saying("reviewer", r"\bread\b", r"`spec/", r"\bcomponents?\b[^.;]{0,80}\bchanges?\b|\bchanges?\b[^.;]{0,80}\bcomponents?\b"), "no bullet has it read the changed components' `spec/`"


@pytest.mark.parametrize("what, patterns", [
    ("a component's requirement in the root's spec/ or in another's", [r"\brequirements?\b", r"\broot", r"\banother component|\banother's|\bother component"]),
    ("a requirement removed or weakened that nobody named", [r"\brequirements?\b", r"\bremoved\b", r"\bweakened\b", r"\bsecurity\b", r"\btask\b", r"\bdescription\b"]),
    ("why: nobody looks at it where CI merges by itself", [r"\bci merges\b", r"\bno (person|one|body)\b|\bnobody\b"]),
], ids=lambda v: v if isinstance(v, str) else "")
def test_orc_304_orc_116_the_reviewer_counts_these_as_blocking(what, patterns):
    assert saying("reviewer", *patterns), f"no bullet says: {what}"


# --- ORC-131, ORC-133: the coder and the quality engineer look at every folder ----------------------------------------------------------

@pytest.mark.parametrize("name, said", [("coder", r"\bimplement"), ("quality-engineer", r"\brequirement")])
def test_orc_131_orc_133_what_the_branch_changes_in_any_spec_folder_counts(name, said):
    """ORC-131, ORC-133: "of any `spec/` folder, the root's or a component's"."""
    found = [b for b in saying(name, r"\bchang|\badds?\b", said) if re.search(EACH_SPEC, b)]
    assert found, f"the {name} is not told that a component's `spec/` counts as the root's does"


@pytest.mark.parametrize("name", ["coder", "quality-engineer"])
def test_orc_131_orc_133_the_command_it_is_given_shows_every_spec_folder_s_changes(name):
    """ORC-131, ORC-133: the `git diff` in its briefing takes a component's documents too."""
    commands = [c for b in bullets(name) for c in re.findall(r"`(git diff [^`]*)`", b) if "HEAD" in c and "spec/" in c]
    assert commands, f"no `git diff` of the documents in the {name}'s briefing"
    narrow = [c for c in commands if not re.search(r"\*\*?/spec/|\*spec/", c.partition(" -- ")[2])]
    assert not narrow, f"it shows the root's alone: {narrow}"


# --- ORC-198, ORC-200, ORC-241, ORC-242: the researcher and the PoC engineer -----------------------------------------------------------------

@pytest.mark.parametrize("name, folder", [("researcher", "`research/"), ("poc-engineer", "`lab/")])
def test_orc_198_orc_241_no_component_s_document_is_theirs_to_change(name, folder):
    found = [b for b in saying(name, re.escape(folder), r"\bno other file\b|\bnothing else\b") if re.search(EACH_SPEC, b)]
    assert found, f"the {name} is not told that a component's `spec/` documents are not its to change"


@pytest.mark.parametrize("name, for_what", [("researcher", r"\bquestion\b"), ("poc-engineer", r"\btask\b")])
def test_orc_200_orc_242_they_read_the_documents_of_the_components_concerned(name, for_what):
    found = [b for b in saying(name, r"\bread\b", r"\breadme\b", r"\bcomponents?\b", for_what) if re.search(EACH_SPEC, b)]
    assert found, f"the {name} is not told to read the `spec/` of the components that it is about"
