"""Acceptance tests of who changes what lies under `.github/` in the example roles, where CI has requirements of its own (`.github/spec/`) and where it has none (examples/spec/REQUIREMENTS.md, "Example roles": ORC-107, ORC-131, ORC-133,
ORC-140, ORC-143, ORC-149, ORC-309 to ORC-311; the push paths, ORC-135 and ORC-165, are in test_example_roles_github.py and test_example_roles_components.py): the quality engineer makes each change there, tests and implementation alike, but for
the requirements, which are the requirements engineer's; the coder makes none and sees the pull request through; the orchestrator starts them so. Read in the briefings bullet by bullet, whitespace-normalized and case-folded, so that the
tests fix what each requirement names and not its wording."""
import re

import pytest

from test_example_role_researcher import bullets, has

GITHUB = r"`\.github/(\*\*)?`"
SPEC = r"`\.github/spec/(\*\*)?`"
BUT_SPEC = rf"\b(but|except|without|outside|save|apart from|other than)\b[^.;:]{{0,40}}{SPEC}"
QE, RE = r"\bquality[- ]engineer", r"\brequirements[- ]engineer"


def saying(name, *patterns) -> list:
    """The role's bullets that have each of the patterns."""
    return [b for b in (one.lower() for one in bullets(name)) if not has(b, *patterns)]


def says(name, rid, what, *patterns):
    """One bullet of the briefing has them all; else the failure says what the nearest one lacks."""
    if not saying(name, *patterns):
        nearest = min((has(b.lower(), *patterns) for b in bullets(name)), key=len)
        raise AssertionError(f"{rid}: no bullet of the {name}'s briefing says: {what}; the nearest lacks {nearest}")


# --- ORC-107: who resolves which conflict -------------------------------------------------------------------------------------------

def test_orc_107_ci_s_requirements_are_none_of_the_quality_engineer_s_push_paths():
    says("lead", "ORC-107", "the quality engineer where all conflicts lie under `acceptance/` and `.github/` without `.github/spec/`", QE, r"`acceptance/`", GITHUB, BUT_SPEC, r"\b(every|all|only)\b[^.;]*\bconflict")


def test_orc_107_the_requirements_engineer_resolves_what_conflicts_under_ci_s_spec_alone():
    says("lead", "ORC-107", "the requirements engineer where every conflicted file lies under `.github/spec/`", rf"{RE}[^.;]*\b(every|all|only)\b[^.;]*\bconflict[^.;]*{SPEC}|\b(every|all|only)\b[^.;]*\bconflict[^.;]*{SPEC}[^.;]*{RE}")


def test_orc_107_where_others_conflict_too_the_requirements_engineer_pushes_them_first_and_the_branch_s_version_stays():
    """ORC-107: without merging, with both sides' content, as they are to be after the merge; then on by the others as if these alone conflicted, the role that merges told to keep the branch's version of them."""
    says("lead", "ORC-107", "the requirements engineer first pushes, without merging, those under `.github/spec/`", RE, SPEC, r"\bfirst\b", r"\bpush", r"\bwithout (a )?merg|\bnot merg", r"\bboth sides", r"\bconflict")
    says("lead", "ORC-107", "then the others decide as if they alone conflicted, and the branch's version of `.github/spec/` is kept", SPEC, r"\bthen\b", r"\bthe others?\b|\bother (conflicted )?files\b|\bthe rest\b", r"\balone\b|\bonly\b",
         r"\bkeep", r"\bbranch's version\b", r"\bunchanged\b", r"\btell|\btold\b")


# --- ORC-149, ORC-310: whom the orchestrator starts ----------------------------------------------------------------------------------

def test_orc_149_a_change_under_github_skips_the_requirements_engineer_alone():
    """ORC-149: where no requirement changes, but a file under `.github/` outside `.github/spec/` does: the quality engineer on a branch of its own with the task, and the coder after it on that branch."""
    says("lead", "ORC-149", "a change under `.github/` skips the requirements engineer alone", GITHUB, BUT_SPEC, r"\bskip\b|\bno requirements[- ]engineer|\bwithout (a|the) requirements[- ]engineer", RE, QE, r"\bbranch of its own\b", r"\btask\b",
         r"\bcoder\b", r"\bon (that|the same|its|the quality engineer's) branch\b|\bafter it\b")


def test_orc_310_every_change_under_github_is_a_quality_engineer_session_s_before_the_coder_starts():
    says("lead", "ORC-310", "a `quality-engineer` session makes every change under `.github/`, tests and implementation, before the coder", GITHUB, BUT_SPEC, QE, r"\b(every|each|all|any)\b[^.;]*\bchange", r"\btests?\b", r"\bimplement", r"\bbefore\b[^.;]*\bcoder\b|\bcoder\b[^.;]*\b(after|only once|only then)\b",
         r"\bbranch\b")


def test_orc_310_the_coder_s_task_says_that_it_has_only_to_open_the_pull_request():
    says("lead", "ORC-310", "where the task changes nothing else but documents of `spec/`, the coder has only to open the pull request and see it through", GITHUB, r"\bnothing else\b|\bnothing but\b|\bno other file\b", r"`spec/`|\bspec/", r"\bcoder's task\b|\btask\b[^.;]*\bcoder\b|\bcoder\b[^.;]*\btask\b",
         r"\bonly\b", r"\bopen", r"\bpull request\b", r"\bci\b", r"\breview\b")


# --- ORC-140: a fix there is the quality engineer's too -------------------------------------------------------------------------------

def test_orc_140_the_orchestrator_hands_a_fix_or_a_requested_change_under_github_to_the_quality_engineer():
    says("lead", "ORC-140", "a coder's question, a fix or a requested change under `.github/` included, goes to the quality engineer", r"\bcoder\b", r"\bquestion\b", GITHUB, r"\bacceptance test\b", QE, r"\bfix", r"\brequest", r"\bhead commit\b", r"\breviewer\b")


# --- ORC-131, ORC-309: the coder -------------------------------------------------------------------------------------------------------

def test_orc_131_what_is_to_be_changed_under_github_is_not_the_coder_s_to_implement():
    """ORC-131: of the documents' changes that it implements first."""
    says("coder", "ORC-131", "it implements the documents' changes first, but for what is to be changed under `.github/`, the quality engineer's", r"\bimplement", r"\brequirement", r"\bfirst\b", rf"\b(but|except|save|apart from)\b[^.;]{{0,120}}{GITHUB}", QE)


def test_orc_309_where_all_lies_under_github_the_coder_changes_no_file_and_sees_the_pull_request_through():
    says("coder", "ORC-309", "where all that the branch and the task change lies under `.github/`: no file, but the draft pull request, CI and review", r"\b(all|everything|only|nothing)\b", r"\bbranch\b", r"\btask\b", GITHUB, r"\bchange no file\b|\bno file\b|\bchange nothing\b",
         r"\bopen\b", r"\bdraft\b", r"\bpull request\b", r"\bci\b", r"\breview\b", QE)


def test_orc_309_a_fix_or_a_requested_change_under_github_the_coder_asks_its_user_for():
    """ORC-309: of a failed CI or of the reviewer, naming the file and what has to change, once a pull request marked ready is a draft again."""
    says("coder", "ORC-309", "it asks its user for the fix, naming the file and what has to change, with the pull request a draft again", GITHUB, r"\bfix", r"\bci\b", r"\brequest", r"\breviewer\b|\breview\b", r"\bask your user\b", r"\bnam(e|ing)\b[^.;]*\bfile\b", r"\bwhat (has to|must|is to|needs to|should)\b",
         r"\bdraft\b|--undo")


def test_orc_309_such_a_fix_counts_as_the_coder_s_own_once_it_is_told_that_it_is_pushed():
    says("coder", "ORC-309", "it counts as its own fix once it is told that it is pushed", GITHUB, r"\bcount", r"\b(your|its) own\b", r"\bfix", r"\btold\b", r"\bpushed\b")


# --- ORC-133, ORC-143, ORC-311: the quality engineer ------------------------------------------------------------------------------------

def test_orc_133_the_acceptance_tests_lie_with_the_component_ci_s_under_github():
    says("quality-engineer", "ORC-133", "in `<component>/tests/acceptance/`", r"`<component>/tests/acceptance/`", r"\bcomponent\b")
    says("quality-engineer", "ORC-133", "those of CI in `.github/tests/acceptance/`, where the repository has a `.github/spec/`", r"`\.github/tests/acceptance/`", SPEC, r"\bwhere\b|\bif\b", r"\bci\b")


def test_orc_311_the_quality_engineer_makes_each_change_under_github_itself():
    """ORC-311: an exception to its writing acceptance tests alone; what the task asks for, or a requirement of the branch, wherever that stands."""
    says("quality-engineer", "ORC-311", "it makes each change under `.github/` outside `.github/spec/` itself, as an exception", GITHUB, BUT_SPEC, r"\bexception\b", r"\byourself\b|\bimplement", r"\b(each|every|all|any)\b", r"\btask\b", r"\brequirement\b", r"\bwherever\b|\bany `?spec|\bwhichever\b")


def test_orc_311_tests_of_every_kind_first_then_the_implementation_and_they_pass_on_the_head_commit():
    says("quality-engineer", "ORC-311", "the tests of every kind first, then the implementation, so that they pass on the head commit it hands over", r"\btests of every kind\b|\bunit\b[^.;]*\bintegration\b[^.;]*\bacceptance\b", r"\bfirst\b", r"\bthen\b", r"\bimplement", r"\bpass\b", r"\bhead commit\b")


def test_orc_311_nothing_else_in_the_briefing_forbids_it_to_implement_there():
    """ORC-311: whoever is told "you do not implement" is told the exception in the same bullet."""
    forbidding = [b for b in saying("quality-engineer", r"\b(do not|don't|never) implement\b|\bchange no code\b") if not re.search(GITHUB, b)]
    assert not forbidding, f"ORC-311: {forbidding}"


def test_orc_143_the_quality_engineer_owns_everything_under_github_but_ci_s_requirements():
    says("quality-engineer", "ORC-143", "it owns CI, everything under `.github/` but `.github/spec/`", r"\byou own ci\b", r"\bworkflows\b", GITHUB, BUT_SPEC)


@pytest.mark.parametrize("what, patterns", [
    ("on a push the unit tests of each component changed, and no integration or acceptance test", [r"\bpush\b", r"\bunit tests\b", r"\bcomponents? (the branch )?change[sd]?\b|\bchanged component", r"\bno (integration or acceptance|integration|acceptance)\b"]),
    ("in the integration stage the unit, integration and acceptance tests of what changed and of what depends on it", [r"\bintegration stage\b", r"\bunit, integration and acceptance tests\b", r"\bdepends? on\b", r"\bpull request\b[^;]*\bnot a draft\b"]),
    ("the trace check", [r"\btrace check\b", r"`research/`", r"`lab/`", r"\brequirements\b"]),
    ("to add what the workflows lack of these", [r"\black\b", r"\badd\b", r"\bworkflows\b"]),
    ("a repository's own requirements for CI go before this", [r"\brequirements\b[^.;]*\bci\b|\bci\b[^.;]*\brequirements\b", SPEC, r"\b(another|any|other|some)\b[^.;]{0,30}`spec/`", r"\bgo before\b|\bcome before\b|\bcome first\b|\btake precedence\b|\bprecede\b|\bwin\b"]),
], ids=lambda v: v if isinstance(v, str) else "")
def test_orc_143_what_the_quality_engineer_is_told_of_ci(what, patterns):
    says("quality-engineer", "ORC-143", what, *patterns)
