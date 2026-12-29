"""examples/spec/REQUIREMENTS.md › Example roles: what the example roles
(`examples/roles/*.json`) brief their agents to do, read in the briefing's text (whitespace folded,
lower case), as test_example_lead_waits.py does."""
import json
import re
from pathlib import Path

import pytest

ROLES = Path(__file__).resolve().parents[3] / "examples/roles"
POC = r"\bpoc[- ]engineer"


def _role(name):
    return json.loads((ROLES / f"{name}.json").read_text())[name]


def _briefing(name):
    return " ".join(_role(name)["briefing"].split()).lower()


def near(text, anchor, span=600):
    """What the briefing says around each place it says `anchor` (`span` characters on either side),
    "" where it never says it."""
    found, at = [], text.find(anchor)
    while at != -1:
        found.append(text[max(0, at - span):at + len(anchor) + span])
        at = text.find(anchor, at + 1)
    return " … ".join(found)


def close(text, anchor, *patterns, span=400) -> list:
    """The patterns (regular expressions) missing around `anchor`: those the text within `span` characters of
    a match of it lacks, for the match that lacks fewest ([] where one has them all)."""
    lacks = [[p for p in patterns if not re.search(p, text[max(0, m.start() - span):m.end() + span])]
             for m in re.finditer(anchor, text)]
    return min(lacks, key=len) if lacks else [anchor]


def sentences(name, *patterns) -> list:
    """The sentences of the role's briefing, each within its bullet, that have all of the patterns."""
    return [x for p in _paragraphs(name) for x in re.split(r"(?<=[.;])\s", p) if all(re.search(w, x) for w in patterns)]


# "You will be messaged that …": what a role's triggers send it (ORC-269, ORC-272).
MESSAGED = r"\b(you are|you're|you will be|you'll be|it is|it will be|until|once|when) (messaged|sent a message)\b|\bmessaged (that|with|when)\b"


def ends_turn_until_messaged(text):
    """Whether `text` has the agent end its turn and go on once a message of its triggers comes."""
    return bool(re.search(r"\bend(s|ing)? (your|its) turn", text) and re.search(MESSAGED, text))


# --- the lead (examples/roles/lead.json) -----------------------------------------------------------

def test_orc_163_the_example_lead_writes_nothing_to_any_repository_but_what_its_two_tools_do():
    """ORC-163: write nothing to any repository (no issue, comment, review, commit or pull request)
    but what its `create_branch` and `merge_pull_request` tools do."""
    b = _briefing("lead")
    assert "write nothing to any repository" in b
    assert "no issue, comment, review, commit or pull request" in b
    said = near(b, "write nothing to any repository", 300)
    assert "create_branch" in said and "merge_pull_request" in said, said


def test_orc_163_orc_123_orc_128_the_example_lead_files_no_issues():
    """ORC-163, ORC-123, ORC-128: nothing in the briefing has it file an issue."""
    b = _briefing("lead")
    for filing in ("file an issue", "the one thing you write is an issue", "issues you filed", "files issues"):
        assert filing not in b, filing
    assert "files issues" not in _role("lead")["description"].lower()


def test_orc_123_the_example_lead_lists_worthwhile_non_blocking_findings_in_its_final_summary():
    """ORC-123: each non-blocking finding worth doing goes into the final summary to the user, with
    the repository it concerns, not into the task."""
    b = _briefing("lead")
    assert "in your final summary to the user" in b
    assert "with the repository it concerns" in b
    assert "each non-blocking finding a reviewer hands over that is worth doing" in b
    assert "add none of them to the task" in b


def test_orc_128_the_example_lead_lists_every_architectural_proposal_in_its_final_summary():
    """ORC-128: each architectural proposal a reviewer hands over goes into the final summary, without
    deciding first whether it is worth doing."""
    b = _briefing("lead")
    assert "in your final summary to the user" in b
    assert "each architectural proposal a reviewer hands over, without deciding first whether it is worth doing" in b


def test_orc_121_the_example_lead_starts_the_reviewer_on_the_coders_report_without_checking_ci_itself():
    """ORC-121 (changed): a reviewer session on a draft pull request once its coder session has reported it
    with green CI (ORC-162), without checking that CI itself."""
    b = _briefing("lead")
    missing = close(b, r"\bstart a `?reviewer`? session on (the|that) draft pull request", r"\bonce\b", r"\bcoder\b[^.;]*\breport",
                    r"\bgreen ci\b", r"\bwithout checking that ci yourself\b", span=600)
    assert not missing, f"ORC-121: {missing}"


def test_orc_121_the_example_lead_starts_the_reviewer_only_once_the_tests_are_validated_and_names_their_results():
    """ORC-121 (changed): where a quality engineer is to validate its tests (ORC-308), only once it has reported
    no requirement that the code misses; the reviewer's task names its head commit and the tests' results."""
    missing = close(_briefing("lead"), r"\bstart a `?reviewer`? session on (the|that) draft pull request", r"\bquality[- ]engineer",
                    r"\bvalidat|\bmiss(es|ing|ed)?\b", r"\bhead commit\b", r"\bresults?\b", r"\btask\b", span=700)
    assert not missing, f"ORC-121: {missing}"
    assert sentences("lead", r"\bstart a `?reviewer`? session\b", r"\bquality[- ]engineer\b", r"\b(no|not|none|nothing)\b[^.;]*\bmiss"), \
        "ORC-121: the reviewer does not wait for the quality engineer to report no requirement that the code misses"


def test_orc_139_the_example_lead_hands_the_first_draft_of_the_acceptance_tests_to_the_coder():
    """ORC-139 (changed): a `quality-engineer` session on the requirements engineer's branch, before the coder;
    its head commit and the acceptance tests it wrote, as a first draft, handed to the coder."""
    b = _briefing("lead")
    missing = close(b, r"`quality-engineer` session", r"\brequirements engineer's branch\b", r"\bacceptance tests\b")
    assert not missing, f"ORC-139: {missing}"
    assert sentences("lead", r"\b(tasks?|hand|pass|give|tell)\b", r"\bfirst draft\b", r"\bhead commit\b", r"\bacceptance tests\b"), \
        "ORC-139: the head commit and the acceptance tests, as a first draft, are not handed on"
    assert [p for p in _paragraphs("lead") if re.search(r"\bcoder\b", p) and re.search(r"\bfirst draft\b", p) and re.search(r"\bhead commit\b", p)], \
        "ORC-139: they are not handed to the coder"


def test_orc_308_the_example_lead_has_the_quality_engineer_validate_its_tests_before_the_reviewer():
    """ORC-308: once the coder has reported its draft with green CI, the quality engineer's session validates its
    acceptance tests before the reviewer starts: told where it is running, resumed where it has ended."""
    missing = close(_briefing("lead"), r"\bvalidat", r"\bquality[- ]engineer", r"\bacceptance tests\b|\bits tests\b", r"\bcoder\b",
                    r"\bgreen ci\b", r"\breviewer\b", r"\bbefore\b|\bonly (then|once|after)\b", r"\brunning\b",
                    r"`resume_session`", r"\bended\b", span=700)
    assert not missing, f"ORC-308: {missing}"
    assert sentences("lead", r"\bvalidat", r"\b(once|when|after)\b[^.;]*\bcoder\b[^.;]*\bgreen ci\b", r"\breviewer\b"), \
        "ORC-308: not once the coder has reported green CI, and before the reviewer"


def test_orc_308_the_example_lead_hands_a_missed_requirement_to_the_coder_and_has_the_tests_validated_again():
    """ORC-308: where the code misses a requirement, that goes to the coder session, and the tests are validated
    again once it has reported green CI on its fix, until no such miss is reported."""
    missing = close(_briefing("lead"), r"\bmiss(es|ing|ed)?\b[^.;]{0,40}\brequirement|\brequirement[^.;]{0,40}\bmiss(es|ing|ed)?\b",
                    r"\bcoder\b", r"\bvalidat", r"\bagain\b", r"\bfix", r"\bgreen ci\b", r"\buntil\b", span=600)
    assert not missing, f"ORC-308: {missing}"
    assert sentences("lead", r"\bmiss", r"\b(hand|pass|give|send|tell|forward)\b[^.;]*\bcoder\b"), "ORC-308: the miss is not handed to the coder session"


def test_orc_140_the_example_lead_passes_the_quality_engineers_new_head_commit_to_the_coder_and_a_started_reviewer():
    """ORC-140 (changed): the answer and the new head commit back to the coder, and that commit also to the
    reviewer session where one has been started on the pull request already."""
    missing = close(_briefing("lead"), r"\bquestion about an acceptance test", r"\bquality engineer\b", r"\banswer\b", r"\bcoder\b",
                    r"\bnew head commit\b", r"\breviewer\b", r"\bstarted\b|\balready\b|\brunning\b", span=500)
    assert not missing, f"ORC-140: {missing}"


@pytest.mark.parametrize("name", ["lead", "coder", "reviewer"])
def test_orc_139_orc_142_no_example_role_speaks_of_tests_that_failed_in_the_quality_engineers_local_run(name):
    """ORC-139, ORC-142 (changed): the quality engineer no longer reports, before the code, which tests failed."""
    b = _briefing(name)
    old = re.findall(r"\bfailed in (?:its|the|that|the quality engineer's) local run\b|\b(?:ci run|head commit)[^.;]{0,20} and failing tests\b", b)
    assert not old, f"the {name} is still told of them: {old}"


def test_orc_104_the_example_lead_checks_ci_itself_only_after_the_reviewer_approved():
    """ORC-104: check a pull request's CI itself only once its reviewer session has approved it."""
    assert "check a pull request's ci yourself only once its reviewer session has approved the pull request" in _briefing("lead")


def test_orc_104_no_repository_is_done_before_green_ci_on_the_head_commit():
    """ORC-104: no repository's work is finished before the pull request to its default branch has
    green CI on its head commit."""
    b = _briefing("lead")
    assert "the pull request into its default branch has green ci on its head commit" in b


def test_orc_104_the_example_lead_learns_of_ci_before_approval_from_its_sessions_reports_alone():
    """ORC-104 (changed): checking CI itself means `gh pr checks` or `gh run`, and only after approval;
    before that it learns of CI from its sessions' reports alone (`read_session`), not from
    `wait_sessions`."""
    hit = [p for p in _paragraphs("lead") if "check a pull request's ci yourself" in p]
    assert hit, "no bullet of the lead's says when to check a pull request's CI itself"
    said = " ".join(hit)
    assert "gh pr checks" in said and "gh run" in said, said
    assert "read_session" in said and "report" in said, \
        f"ORC-104: before approval it learns of CI from its sessions' reports (`read_session`) alone: {said}"
    assert "wait_sessions" not in said, f"ORC-104: it still learns of CI from `wait_sessions`: {said}"


def test_orc_105_the_example_lead_waits_with_wait_sessions_naming_no_ids_and_no_timeout():
    """ORC-105: wait with `wait_sessions` throughout, naming no `ids` and no `timeout`, not with `sleep`."""
    b = _briefing("lead")
    said = near(b, "wait_sessions", 300)
    assert re.search(r"(no|without) `?ids`?", said), said
    assert re.search(r"(no|without)( `?ids`? and( no)?)? `?timeout`?", said), said
    assert "sleep" in said
    assert "at very regular intervals" not in b


def test_orc_105_the_example_lead_reads_only_a_session_whose_status_or_question_changed():
    """ORC-105 (changed): `read_session` only on a session whose status or question changed; not on
    every changed one, and not on one whose pull request's CI changed (no change of `wait_sessions`')."""
    b = _briefing("lead")
    assert "read each changed one" not in b
    hit = [x for x in re.split(r"(?<=[.;])\s", b) if re.search(r"read_session`? only", x)]
    assert hit, "no sentence of the lead's calls `read_session` only on some sessions"
    said = " ".join(hit)
    assert "status" in said and "question" in said, said
    assert not re.search(r"\bci\b", said), f"ORC-105: it still reads a session whose CI changed: {said}"


def test_orc_147_the_example_lead_steps_in_at_the_third_round():
    """ORC-147: step in only where the cycle is stuck: its sessions stopped because a third round of
    requested changes would be needed, or neither moves; then ask the user how to go on."""
    b = _briefing("lead")
    assert "a third round of requested changes would be needed" in b
    assert "after two rounds of requested changes" not in b
    assert "neither moves" in b and "ask the user how to go on" in b


def test_orc_164_the_example_lead_starts_with_a_requirements_engineer_where_a_requirement_changes():
    """ORC-164: where the task changes a requirement and the repository has a spec/REQUIREMENTS.md,
    a `requirements-engineer` session first; its proposed requirements forwarded to the user unless
    the user agreed to exactly those already."""
    b = _briefing("lead")
    assert "where the task changes a requirement and the repository has a `spec/requirements.md`" in b
    assert "start a `requirements-engineer` session first" in b
    assert "forward the requirements it proposes to the user for agreement, unless the user agreed to exactly those already" in b


def test_orc_149_the_example_lead_skips_requirements_and_acceptance_tests_where_no_requirement_changes():
    """ORC-149: no requirements engineer nor quality engineer where the task changes no requirement
    (a bug fix, a change the requirements already cover) or there is no spec/REQUIREMENTS.md; the
    coder then on a branch of its own, from the task."""
    b = _briefing("lead")
    assert ("where the task changes no requirement (a bug fix, a change the requirements already cover) "
            "or the repository has no `spec/requirements.md`") in b
    assert "the coder then works on a branch of its own, from the task" in b


# --- the coder (examples/roles/coder.json) ---------------------------------------------------------

def test_orc_162_the_example_coder_reports_its_green_draft_with_its_number_and_head_commit():
    """ORC-162 (changed): each time its draft pull request's CI is green on its head commit, say so,
    naming the pull request's number and that head commit, before it ends its turn."""
    b = _briefing("coder")
    assert "each time your draft pull request's ci is green on its head commit, say so in your message" in b
    assert "naming the pull request's number and that head commit" in b
    said = near(b, "naming the pull request's number and that head commit", 120)
    assert re.search(r"before (you|it) ends? (your|its) turn", said), \
        f"ORC-162: it reports its green draft before it ends its turn: {said}"
    assert "before you wait for the reviewer's review" not in b


def test_orc_175_the_example_coder_ends_its_turn_after_each_push_until_messaged_that_ci_finished():
    """ORC-175 (changed): after each push to its pull request, end its turn until it is messaged that
    its CI has finished; when it is messaged that CI failed, read why, fix the cause and push again."""
    hit = [p for p in _paragraphs("coder") if re.search(r"\bafter each push", p)]
    assert hit, "no bullet of the coder's says what to do after each push"
    said = " ".join(hit)
    assert "watch its ci until every check has finished" not in said, f"ORC-175: it still watches its CI: {said}"
    assert ends_turn_until_messaged(said) and re.search(r"\bci\b[^.;]*\bfinish", said), \
        f"ORC-175: after each push it ends its turn until messaged that its CI has finished: {said}"
    assert re.search(MESSAGED + r"[^.;]*\bfail", said), f"ORC-175: what it does when messaged that CI failed: {said}"
    assert "read why" in said and "fix the cause and push again" in said, said


def test_orc_152_orc_153_the_example_coder_fixes_the_first_two_rounds_not_the_third():
    """ORC-152, ORC-153: fix the changes the reviewer requests in the first two rounds, not in the
    third; then stop and tell the user what is still open."""
    b = _briefing("coder")
    assert "fix the requested changes of the first two rounds, not of the third" in b
    assert "tell your user what is still open" in b
    assert "after two rounds of requested changes" not in b


def test_orc_153_the_example_coder_counts_each_review_requesting_changes_as_a_round():
    """ORC-153: each review that requests changes is a round, one for red CI included; stop once the
    reviewer has requested changes a third time."""
    b = _briefing("coder")
    assert "count each review that requests changes on the pull request as a round, one for red ci included" in b
    assert "stop once the reviewer has requested changes a third time" in b


def test_orc_152_the_example_coder_ends_its_turn_after_a_fix_until_messaged_with_the_next_review():
    """ORC-152 (changed): fix the changes a reviewer requests in the first two rounds, then end its turn
    until it is messaged with the reviewer's next review (no waiting for it)."""
    hit = [p for p in _paragraphs("coder") if re.search(r"requests? changes", p) and re.search(r"\bfix", p)
           and re.search(r"\bnext review", p)]
    assert hit, "no bullet of the coder's says what follows its fix of requested changes"
    said = " ".join(hit)
    assert "wait for its next review" not in said, f"ORC-152: it still waits for the next review: {said}"
    assert ends_turn_until_messaged(said), \
        f"ORC-152: after its fix it ends its turn until it is messaged with the next review: {said}"


def test_orc_146_the_example_coder_undrafts_before_a_fix_and_ends_its_turn_until_messaged_with_the_new_review():
    """ORC-146 (changed): when CI fails after it was marked ready for review, turn it back into a draft
    (`gh pr ready --undo`) before pushing a fix, then end its turn until messaged with the new review."""
    hit = [p for p in _paragraphs("coder") if "gh pr ready --undo" in p]
    assert hit, "no bullet of the coder's turns its pull request back into a draft"
    said = " ".join(hit)
    assert re.search(r"before (you|it) pushe?s? a fix", said), said
    assert not re.search(r"\bwait for it\b", said), f"ORC-146: it still waits for the new review: {said}"
    assert ends_turn_until_messaged(said) and re.search(r"\breview", said), \
        f"ORC-146: it ends its turn until it is messaged with the reviewer's new review: {said}"


def test_orc_218_the_example_coder_ends_its_turn_once_its_draft_is_open_and_is_messaged_on_ci_and_review():
    """ORC-218 (changed): once it has opened a draft pull request, end its turn: it will be messaged when
    its pull request's CI has finished and when the reviewer reviews it (its triggers, ORC-277)."""
    b = _briefing("coder")
    assert "do not end your turn" not in b, "ORC-218: the coder is still told not to end its turn"
    hit = [p for p in _paragraphs("coder") if re.search(r"opened a draft pull request", p)]
    assert hit, "no bullet of the coder's says what follows once it opened a draft pull request"
    said = " ".join(hit)
    assert re.search(r"\bend (your|its) turn", said), f"ORC-218: once its draft is open, it ends its turn: {said}"
    assert re.search(MESSAGED, said) and re.search(r"\bci\b", said) and re.search(r"\breview", said), \
        f"ORC-218: it is told it will be messaged when its CI has finished and when the reviewer reviews: {said}"


def test_orc_152_the_example_coder_is_finished_only_once_approved_with_green_ci():
    """ORC-152: the task is finished only once the reviewer approved the pull request and its CI is green."""
    assert "the task is not finished until the reviewer has approved the pull request and its ci is green" in _briefing("coder")


# --- the reviewer (examples/roles/reviewer.json) ---------------------------------------------------

def test_orc_116_the_example_reviewer_requests_changes_on_red_ci_on_a_draft_too():
    """ORC-116: always request changes on red CI on the head commit, on a draft too."""
    assert "red ci on its head commit, on a draft too" in _briefing("reviewer")


def test_orc_119_the_example_reviewer_approves_a_marked_ready_draft_once_messaged_that_its_ci_finished_green():
    """ORC-119 (changed): after its comment on a draft, end its turn until it is messaged that the coder
    marked it ready for review and that its CI has finished on its head commit; approve it where that CI
    is green."""
    hit = [p for p in _paragraphs("reviewer") if re.search(r"after your comment on a draft", p)]
    assert hit, "no bullet of the reviewer's says what follows its comment on a draft"
    said = " ".join(hit)
    assert "approve it where that ci is green" in said, said
    assert "--watch" not in said and "wait until" not in said, f"ORC-119: it still waits for the draft's CI: {said}"
    assert ends_turn_until_messaged(said) and re.search(r"\bready for review", said) \
        and re.search(r"\bci\b[^.;]*\bfinish", said), \
        f"ORC-119: it ends its turn until messaged that it was marked ready and its CI finished: {said}"


def test_orc_151_the_example_reviewer_ends_its_turn_between_reviews_and_reviews_again_when_messaged():
    """ORC-151 (changed): stay until it approves or stops (ORC-153), ending its turn between its reviews;
    review again what the coder pushed when it is messaged that CI has finished on the new head commit."""
    b = _briefing("reviewer")
    assert "stay with the pull request until you approve it or stop" in b
    said = near(b, "stay with the pull request until you approve it or stop", 700)
    assert "every minute or so" not in said, f"ORC-151: it still checks the pull request every minute or so: {said}"
    assert re.search(r"\bend(ing)? (your|its) turn", said), f"ORC-151: it ends its turn between its reviews: {said}"
    assert re.search(MESSAGED + r"[^.;]*\bci\b[^.;]*\bfinish[^.;]*\bnew head commit", said), \
        f"ORC-151: it reviews again when messaged that CI has finished on the new head commit: {said}"


def test_orc_153_the_example_reviewer_stops_at_its_third_request_for_changes():
    """ORC-153: each review requesting changes is a round, one for red CI included; stop once it has
    requested changes a third time."""
    b = _briefing("reviewer")
    assert "count each review that requests changes on the pull request as a round, one for red ci included" in b
    assert "stop once you have requested changes a third time" in b
    assert "after two rounds of requested changes" not in b


# --- the quality engineer (examples/roles/quality-engineer.json) -----------------------------------

def test_orc_133_the_example_quality_engineer_writes_a_first_draft_before_the_code():
    """ORC-133 (changed): what it writes before the code exists is a first draft of the acceptance tests."""
    missing = close(_briefing("quality-engineer"), r"\bfirst draft\b", r"\bacceptance tests\b", r"\bbefore the code\b")
    assert not missing, f"ORC-133: {missing}"


def test_orc_134_the_example_quality_engineers_tests_cause_no_import_error_and_need_not_be_shown_to_fail():
    """ORC-134 (changed): no import or collection error, on the code without the requirement either; whether
    they fail on that code is not to be checked."""
    b = _briefing("quality-engineer")
    assert sentences("quality-engineer", r"\b(no|not|none|never)\b[^.;]*\b(import or collection|collection or import) error",
                     r"\bwithout the requirement\b|\bbefore the code\b|\bcode as it is\b"), \
        "ORC-134: no import or collection error, on the code without the requirement either"
    assert re.search(r"\b(not|never|without|no need to)\b[^.;:]{0,60}\b(check|prove|verify|confirm|show|test)(ing)?\b[^.;:]{0,20}\b(whether|that|if)\b[^.;:]{0,40}\bfail", b), \
        "ORC-134: it is not told to leave unchecked whether they fail on the code without the requirement"


def test_orc_134_the_example_quality_engineer_is_no_longer_told_that_its_tests_must_fail_before_the_code():
    """ORC-134 (changed): the old rule is gone, from the briefing and the description."""
    role = _role("quality-engineer")
    for where in ("briefing", "description"):
        text = " ".join(role[where].split()).lower()
        old = re.findall(r"\bred before the code\b|\bmust fail\b|\b(?:each|all) failing\b|\bfailing until\b|\bcheck that (?:each|they|all)\b[^.;]{0,20}\bfails?\b"
                         r"|\buntil it fails\b|\bthat they fail shows\b|\bwhether it failed in your local run\b", text)
        assert not old, f"ORC-134: the {where} still says {old}"


def test_orc_136_the_example_quality_engineer_ends_its_turn_after_each_push_until_messaged_that_ci_finished():
    """ORC-136 (changed): CI runs none of its acceptance tests on its push (ORC-143); end its turn after each push
    until it is messaged that CI has finished on its head commit."""
    b = _briefing("quality-engineer")
    assert re.search(r"\bci runs none (of your acceptance tests )?on (a|that|your|each) push\b", b), "ORC-136"
    assert "ci runs your acceptance tests on that push" not in b and "the tests of each `acceptance/` folder the branch changes" not in b, "ORC-136: it still says that a push runs them"
    assert "gh run watch" not in b, "ORC-136: the quality engineer still watches its CI run"
    hit = [p for p in _paragraphs("quality-engineer") if re.search(r"\bafter (each|every) push\b", p) and ends_turn_until_messaged(p)]
    assert hit, "ORC-136: no bullet of the quality engineer's ends its turn after each push until it is messaged"
    assert any(re.search(r"\bci\b[^.;]*\bfinish[^.;]*\bhead commit", p) for p in hit), \
        f"ORC-136: until it is messaged that CI has finished on its head commit: {hit}"


def test_orc_136_the_example_quality_engineers_final_message_names_its_tests_and_once_validated_their_results():
    """ORC-136 (changed): its head commit, that CI run and every acceptance test it wrote; once validated, whether
    each passed in its local run and, where not, whether the code misses the requirement or what else is why."""
    final = near(_briefing("quality-engineer"), "in your final message", 600)
    for what in ("head commit", r"\bci run\b", "acceptance test", r"\bvalidat", r"\bpass(ed|es)?\b", r"\blocal(ly)?\b",
                 r"\bmiss(es|ing|ed)?\b", r"\bwhy\b|\breason\b|\bwhat else\b"):
        assert re.search(what, final), (what, final)
    assert [p for p in _paragraphs("quality-engineer") if re.search(r"\bfinal message\b", p) and re.search(r"\bvalidat", p)
            and re.search(r"\bmiss(es|ing|ed)?\b[^.;]*\brequirement", p) and re.search(r"\bwhat else\b|\bother reason\b|\banother reason\b|\bor why\b", p)], \
        "ORC-136: not, for a test that did not pass, whether the code misses the requirement or what else is the reason"


NOT_RUN = r"\b(could not|couldn't|cannot|can't) run\b"


def runs_locally_before_each_push(name, *words) -> list:
    """The bullets that have the role run acceptance tests locally before each push, since CI runs none then, with all of `words`."""
    return [p for p in _paragraphs(name) if all(re.search(w, p) for w in (r"\bbefore (each|every) push\b", r"\blocally\b", r"\bacceptance tests\b", r"\bci runs none on a push\b", *words))]


def test_orc_306_the_example_quality_engineer_validates_its_tests_once_told_that_the_code_is_there():
    """ORC-306 (changed): once its user tells it that the coder has implemented the changes, it runs its new and
    changed acceptance tests locally on its branch's head commit, since CI runs none on a push."""
    missing = close(_briefing("quality-engineer"), r"\bvalidat", r"\b(user|told|tells|messaged)\b", r"\bcoder\b[^.;]*\bimplement|\bimplemented\b",
                    r"\blocal(ly)?\b", r"\bnew\b", r"\bchanged\b", r"\bhead commit\b", r"\bci runs none\b", span=700)
    assert not missing, f"ORC-306: {missing}"


def test_orc_306_the_example_quality_engineer_corrects_wrong_tests_but_weakens_none_the_code_misses():
    """ORC-306 (changed)."""
    missing = close(_briefing("quality-engineer"), r"\bweaken", r"\b(no|not|none|never)\b", r"\b(correct|fix)", r"\bwrong\b",
                    r"\bmiss(es|ing|ed)?\b", r"\brequirement")
    assert not missing, f"ORC-306: {missing}"


def test_orc_306_the_example_quality_engineer_runs_them_again_before_each_later_push_and_names_what_it_could_not_run():
    """ORC-306 (changed): again before each push from the validation on; its final message names each test that
    it could not run locally, and why."""
    b = _briefing("quality-engineer")
    missing = close(b, r"\bbefore (each|every) (later |further )?push\b", r"\bagain\b", r"\bfrom then on\b|\bafter that\b|\blater\b|\bfurther\b|\bsince\b|\bvalidat")
    assert not missing, f"ORC-306: {missing}"
    missing = close(b, NOT_RUN, r"\bfinal message\b", r"\bwhy\b", span=300)
    assert not missing, f"ORC-306: {missing}"


def test_orc_307_the_example_coder_runs_the_acceptance_tests_of_what_it_touches_locally_before_each_push():
    """ORC-307: those its task names among them, since CI runs none on a push; its message names each that it could not run there, and why."""
    hit = runs_locally_before_each_push("coder", r"\btouch", r"\btask names\b")
    assert hit and any(re.search(r"\bmessage\b[^.]*" + NOT_RUN + r"[^.]*\bwhy\b", p) for p in hit), f"ORC-307: {hit}"


def test_orc_142_the_example_reviewer_compares_with_the_quality_engineers_local_run():
    """ORC-142 (changed): the results of that local run against the implementation, which its task names, with the
    pull request's CI; blocking: an acceptance test that neither passed in it nor has a reason, or does not pass
    once the pull request is ready."""
    said = _paragraphs("reviewer")
    assert any(re.search(r"\btask names\b", p) and re.search(r"\bresults?\b", p) and re.search(r"\blocal(ly)?\b", p) and "acceptance test" in p for p in said), \
        "ORC-142: not that its task names the results of the quality engineer's local run"
    assert any(re.search(r"\bcompar[^.;]*\bci\b", p) and re.search(r"\bresults?\b", p) for p in said), "ORC-142: it does not compare them with the pull request's CI"
    assert any(re.search(r"\bneither passed in [^.;]*\blocal run\b", p) and "reason" in p and "ready for review" in p for p in said), "ORC-142: what counts as a blocking finding"


def test_orc_141_the_example_reviewer_counts_acceptance_changes_after_the_latest_head_commit_named_to_it():
    """ORC-141 (changed): blocking: a change under `acceptance/` after the quality engineer's head commit that its
    task names, or after the latest one that its user has named to it since."""
    missing = close(_briefing("reviewer"), r"\bacceptance test changed after|\bacceptance/`[^.;]{0,40}\bafter\b|\bafter the quality engineer's (latest )?head commit",
                    r"\bquality engineer's\b", r"\bhead commit\b", r"\blatest\b|\blast\b|\bnewest\b|\bnewer\b", r"\buser\b|\bmessage|\btold\b|\bnamed\b", span=300)
    assert not missing, f"ORC-141: {missing}"


# --- the requirements engineer (examples/roles/requirements-engineer.json) ------------------------

def test_orc_166_the_example_requirements_engineer_changes_architecture_only_when_told():
    """ORC-166."""
    b = _briefing("requirements-engineer")
    assert "change `architecture.md` only when the user explicitly says so" in b
    assert "where the requirements leave it stale, name what and ask" in b


def test_orc_312_the_example_requirements_engineer_keeps_architecture_to_diagrams_structure_and_schemas():
    """ORC-312: `ARCHITECTURE.md` holds diagrams, structure and schemas (tables of fields and types), with as
    little text as possible, in the manner of the file's existing sections."""
    missing = close(_briefing("requirements-engineer"), r"`architecture\.md`", r"\bdiagrams\b", r"\bstructure\b",
                    r"\bschemas\b", r"\bfields and (their )?types\b", r"\bas little text as possible\b", r"\bexisting sections\b")
    assert not missing, f"ORC-312: around `ARCHITECTURE.md` the briefing lacks {missing}"


def test_orc_313_the_example_requirements_engineer_writes_rules_and_values_as_requirements_not_into_architecture():
    """ORC-313: each behavioural rule, limit, default value, command and decision goes into `REQUIREMENTS.md`, as a
    requirement with an ID, and not into `ARCHITECTURE.md`, also where the task itself names that file."""
    missing = close(_briefing("requirements-engineer"), r"\bbehaviou?ral rules?\b", r"\blimits?\b", r"\bdefault values?\b",
                    r"\bcommands?\b", r"\bdecisions?\b", r"`requirements\.md`", r"\brequirements? with an id\b",
                    r"\b(not|never|none|nothing)\b[^.;]*`architecture\.md`", r"\btask\b[^.;]*\bnames?\b[^.;]*(`architecture\.md`|\bit\b|\bthat file\b)")
    assert not missing, f"ORC-313: around the behavioural rules the briefing lacks {missing}"


def test_orc_167_the_example_requirements_engineer_writes_one_bullet_per_requirement_with_a_stable_id():
    """ORC-167."""
    b = _briefing("requirements-engineer")
    assert "each requirement is one bullet: `- **area-nn** <ears sentence>.`" in b
    assert "an id never changes and is never reused" in b
    assert re.search(r"a new one takes the next (free )?number (not yet used )?(in|of) its area", b), "a new requirement's ID"


def test_orc_168_the_example_requirements_engineer_makes_each_requirement_testable_and_tool_free():
    """ORC-168."""
    b = _briefing("requirements-engineer")
    assert "each requirement is testable" in b and "names the number, limit or observable result" in b
    assert "one behaviour of a named actor" in b and "not which tool or library does it" in b


def test_orc_169_the_example_requirements_engineer_restates_asks_and_writes_down_once_confirmed():
    """ORC-169."""
    b = _briefing("requirements-engineer")
    assert "restate each in ears" in b
    assert "question tool" in b
    assert "unclear, incomplete or conflicts with an existing requirement or with another thing the user said" in b
    assert "once the user confirms a requirement, write it down" in b


def test_orc_170_the_example_requirements_engineer_always_asks_about_security_requirements():
    """ORC-170."""
    assert "always ask if a security requirement changes or is deleted" in _briefing("requirements-engineer")


def test_orc_171_the_example_requirements_engineer_points_out_issues_unasked():
    """ORC-171."""
    assert "point out any issues you find in the requirements, unasked" in _briefing("requirements-engineer")


def test_orc_172_the_example_requirements_engineer_keeps_the_formal_model_and_its_diagram_in_line():
    """ORC-172."""
    b = _briefing("requirements-engineer")
    assert "bring the model in line whenever you add, change or remove that requirement" in b
    assert "`statediagram-v2`" in b
    assert "each transition labelled with its trigger and the requirement ids behind it" in b


def test_orc_173_the_example_requirements_engineer_offers_to_start_a_missing_document():
    """ORC-173."""
    b = _briefing("requirements-engineer")
    assert "`requirements.md`, `security.md` or `architecture.md` does not exist" in b
    assert "say so and offer to start it from what the user tells you" in b


def test_orc_174_the_example_requirements_engineer_commits_pushes_and_names_branch_and_ids():
    """ORC-174: commit and push its branch when done; name the branch and the IDs of the requirements
    it added, changed or removed in its final message."""
    b = _briefing("requirements-engineer")
    assert "commit and push your branch" in b
    assert "in your final message, name the branch and the ids of the requirements you added, changed or removed" in b


# --- integration branches (ORC-107, ORC-116, ORC-131, ORC-133, ORC-193..ORC-196, ORC-290) ----------------

def test_orc_107_the_example_lead_finds_which_files_conflict_with_each_pull_requests_base_branch():
    """ORC-107: for each pull request's branch, find out which files conflict where it is merged
    into the pull request's base branch (the default branch, or an integration branch, ORC-193), for
    example with `git merge-tree --write-tree`."""
    b = _briefing("lead")
    said = near(b, "git merge-tree --write-tree")
    assert said, "the briefing never names git merge-tree --write-tree"
    for word in ("which files conflict", "base branch", "integration branch"):
        assert word in said, (word, said)
    assert "have the coder rebase the branch" not in b


def test_orc_107_the_example_lead_picks_the_role_by_where_the_conflicted_files_lie():
    """ORC-107: the quality engineer brings the branch up to date with that base branch where every
    conflicted file lies under its push paths (`acceptance/` folders and `.github/`, ORC-135; its `spec/` apart: test_example_roles_ci.py), the
    coder where none lies under them or `lab/`, and the lead asks the user which role does it where
    they lie both under the quality engineer's push paths and outside them."""
    b = _briefing("lead")
    said = near(b, "git merge-tree --write-tree", 2500)
    for word in ("bring the branch up to date", "quality engineer", "every conflicted file",
                 "`acceptance/`", "`.github/`", "the coder", "ask the user which role"):
        assert word in said, (word, said)
    assert re.search(r"the coder\b.{0,60}\bnone\b|\bnone\b.{0,80}\bthe coder", said), said


def test_orc_107_the_example_lead_has_the_poc_engineer_resolve_conflicts_that_all_lie_under_lab():
    """ORC-107 (changed): the PoC engineer brings the branch up to date where every conflicted file lies
    under `lab/`."""
    missing = close(_briefing("lead"), r"`lab/", POC, r"\b(every|all|only)\b", r"\bconflict", span=300)
    assert not missing, f"nothing has the PoC engineer resolve conflicts under `lab/` alone: {missing}"


def test_orc_107_the_example_lead_has_the_poc_engineer_push_lab_first_and_then_the_coder_merge():
    """ORC-107 (changed): where some conflicted files lie under `lab/` and all others outside it and the
    quality engineer's push paths: first the PoC engineer pushes, without merging, the `lab/` files as they
    are to be after the merge, with both sides' content, then the coder merges the base branch, keeping the
    branch's version of them unchanged."""
    missing = close(_briefing("lead"), r"\bwithout (a )?merg|\bnot merg|\bno merge", POC, r"`lab/", r"\bconflict",
                    r"\bpush", r"\bboth sides", r"\bthen\b", r"\bthe coder\b", r"\bbase branch",
                    r"\bkeep", r"\bversion|\bunchanged", span=700)
    assert not missing, f"the lead's briefing on conflicts both under `lab/` and elsewhere lacks {missing}"


def test_orc_107_the_example_lead_may_start_a_poc_engineer_session_for_conflicts():
    """ORC-107 (changed): it starts a new session of the role on the branch (`branch`) where it has none, a
    `poc-engineer` session for this too, as an exception to ORC-253."""
    said = near(_briefing("lead"), "git merge-tree --write-tree", 2500)
    missing = close(said, r"\bstart a new session\b", r"`poc-engineer`", r"\bon the branch\b", span=300)
    assert not missing, f"nothing lets the lead start a `poc-engineer` session to resolve conflicts: {missing}"


def test_orc_107_the_example_lead_tells_resumes_or_starts_the_roles_session_on_the_branch():
    """ORC-107: to have a role bring the branch up to date, tell that role's session on the branch
    where it is running, resume it (`resume_session`, ORC-80) where it has ended, and start a new
    session of that role on the branch where it has none."""
    b = _briefing("lead")
    said = near(b, "git merge-tree --write-tree", 2500)
    for word in ("where it is running", "`resume_session`", "where it has ended", "start a new session",
                 "where it has none"):
        assert word in said, (word, said)


def test_orc_193_the_example_lead_creates_an_integration_branch_for_a_task_split_into_parts():
    """ORC-193: where it splits a task's work on a repository into more than one part: an
    integration branch first (`create_branch`), each part through the workflow to one pull request
    into it, every session of the part started with it as its `target` and each one cutting a
    branch of its own with it as its `base` too; a part that builds on another only once that one's
    pull request is merged into the integration branch."""
    b = _briefing("lead")
    said = near(b, "create_branch")
    assert said, "the briefing never names create_branch"
    for word in ("integration branch", "part", "`target`", "`base`", "merged into the integration branch"):
        assert word in said, (word, said)


def test_orc_193_the_example_lead_creates_the_integration_branch_before_any_researcher_or_poc_engineer():
    """ORC-193 (changed): in any case before the first `researcher` or `poc-engineer` session on the
    repository, also where that is the only one."""
    missing = close(_briefing("lead"), r"`create_branch`", r"\bintegration branch", r"\bresearcher\b", POC,
                    r"\bbefore\b|\bfirst\b", r"\bonly one\b|\beven\b|\bin any case\b|\balways\b|\balso where\b|\bsingle\b",
                    span=450)
    assert not missing, f"nothing creates the integration branch before a researcher or a PoC engineer: {missing}"


def test_orc_193_the_example_lead_takes_unsplit_work_as_one_part_into_the_integration_branch():
    """ORC-193 (changed): where it has created an integration branch, the whole work goes through the
    workflow as one part where it is not split."""
    missing = close(_briefing("lead"), r"\b(one|a single) part\b", r"\bwhole\b|\bnot split\b|\bunsplit\b",
                    r"\bintegration branch")
    assert not missing, f"nothing takes work that is not split as one part into the integration branch: {missing}"


def test_orc_193_the_example_lead_starts_a_part_that_builds_on_research_or_a_poc_only_once_it_is_merged():
    """ORC-193 (changed): a part that builds on a researcher's or a PoC engineer's work starts only once
    that one's pull request is merged into the integration branch."""
    said = " ".join(p for p in _paragraphs("lead") if re.search(r"\bpart\b", p) and re.search(r"\bbuilds? on\b", p))
    missing = close(said, r"\bbuilds? on\b", r"\bresearcher", POC, r"\bonly (once|after|when)\b",
                    r"\bmerged into\b", span=300)
    assert not missing, f"the lead's bullet on a part that builds on other work lacks {missing}: {said}"


@pytest.mark.parametrize("says", [
    r"as few parts as possible.{0,120}?a full integration run and a review",
    r"a part of its own only where work has to be reviewed or merged by itself.{0,30}?another part builds on it.{0,30}?different sessions can build parts side by side",
    r"never one part for each small step",
    r"where you are unsure, take fewer and larger parts",
], ids=["as few as possible, for what each costs", "when a part is one of its own", "none for each small step", "where it is unsure"])
def test_orc_305_the_example_lead_splits_a_tasks_work_into_as_few_parts_as_possible(says):
    """ORC-305, in the section on the integration branch, beside what it says of parts (ORC-193)."""
    sections = re.split(r"(?m)^## ", _role("lead")["briefing"])
    [its] = [" ".join(s.split()) for s in sections if s.startswith("The integration branch")] or [""]
    assert its, "the check itself: the briefing has no section on the integration branch"
    assert re.search(says, its, re.I), f"ORC-305: the section does not say: {says}"


def test_orc_290_the_example_lead_asks_the_user_where_the_integration_branch_cannot_be_created():
    """ORC-290: where `create_branch` is refused or fails, ask the user how to go on, and start no
    `researcher` or `poc-engineer` session with the default branch as its target instead."""
    missing = close(_briefing("lead"), r"\bcan(no|')t be created|\bcan(no|')t create|\brefuse|`create_branch`[^.]{0,40}\bfail",
                    r"\bintegration branch|`create_branch`", r"\bask the user", r"\bno\b|\bnot\b|\bnever\b",
                    r"\bresearcher\b", POC, r"\bdefault branch")
    assert not missing, f"the lead's briefing on an integration branch it cannot create lacks {missing}"


def test_orc_194_the_example_lead_merges_a_parts_pull_request_only_once_approved_green_and_not_merged_already():
    """ORC-194: `merge_pull_request` into the integration branch only once its reviewer session
    approved it and its CI is green on its head commit, and only where it is not merged already
    (a repository's own workflow may merge it on approval)."""
    b = _briefing("lead")
    said = near(b, "merge_pull_request")
    assert said, "the briefing never names merge_pull_request"
    for word in ("approved", "green", "head commit", "merged already", "integration branch"):
        assert word in said, (word, said)


def test_orc_195_the_example_lead_ends_with_one_pull_request_from_the_integration_branch_left_to_a_person():
    """ORC-195: once every part is merged into it, a coder session on the integration branch
    (`branch`, no `target`) opening one pull request from it into the default branch, then a
    reviewer session whose task names it a pull request from an integration branch; its merge left
    to a person."""
    b = _briefing("lead")
    said = near(b, "a pull request from an integration branch")
    assert said, "the briefing never says 'a pull request from an integration branch'"
    for word in ("every part", "`branch`", "no `target`", "default branch", "reviewer", "person"):
        assert word in said, (word, said)


def test_orc_195_the_example_lead_opens_the_one_final_pull_request_only_once_nothing_is_still_to_come():
    """ORC-195 (changed): once every part's, researcher's and PoC engineer's pull request is merged into the
    integration branch and no other is still to come; exactly one pull request into the default branch."""
    hit = " ".join(p for p in _paragraphs("lead") if "a pull request from an integration branch" in p
                   or re.search(r"\bevery part's", p))
    assert hit, "no bullet of the lead's says when the final pull request is opened"
    for what in (r"\bresearcher", POC, r"\bmerged into\b",
                 r"\bstill to come|\b(no|none|nothing)\b[^.;]*\b(come|follow|left|open|outstanding|planned|start)",
                 r"\bexactly one\b|\bonly one\b|\ba single\b|\bone single\b"):
        assert re.search(what, hit), (what, hit)


def test_orc_116_orc_196_the_example_reviewer_on_a_pull_request_from_an_integration_branch():
    """ORC-196: on a pull request from an integration branch into the default branch: check that
    its commits are the pull requests approved and merged into that branch and their merges, review
    in full only the commits none of them held (conflict resolutions), and count as blocking a
    commit in no approved pull request that it cannot review. ORC-116: there, a diff it cannot read
    in full is one of those commits'."""
    b = _briefing("reviewer")
    said = near(b, "from an integration branch")
    assert said, "the reviewer's briefing never names a pull request from an integration branch"
    for word in ("approved", "merged", "conflict resolution", "blocking", "in full"):
        assert word in said, (word, said)
    assert "cannot read in full" in b


def test_orc_131_the_example_coder_compares_with_its_target_branch_where_it_has_one():
    """ORC-131: what its branch adds or changes in the spec documents, compared with its target
    branch (TARGET_BRANCH) where it has one, else with the default branch."""
    b = _briefing("coder")
    said = near(b, "target_branch")
    assert said, "the coder's briefing never names TARGET_BRANCH"
    assert "default branch" in said and "requirements.md" in said, said


def test_orc_133_the_example_quality_engineer_compares_with_its_target_branch_where_it_has_one():
    """ORC-133: the requirements its branch adds or changes, compared with its target branch
    (TARGET_BRANCH) where it has one, else with the default branch."""
    b = _briefing("quality-engineer")
    said = near(b, "target_branch")
    assert said, "the quality engineer's briefing never names TARGET_BRANCH"
    assert "default branch" in said and "adds or changes" in said, said


# --- issue #483: the lead reads a session whose CI went ok; the coder that cannot get CI green reports why ---

def _paragraphs(name):
    """The briefing's bullets and numbered steps, each folded to one lower-case line."""
    out = []
    for line in _role(name)["briefing"].splitlines():
        if re.match(r"\s*(- |\d+\. |#)", line) or not out or not line.strip():
            out.append(line.strip())
        else:
            out[-1] += " " + line.strip()
    return [" ".join(p.split()).lower() for p in out if p.strip()]


def test_orc_121_the_example_lead_reads_a_coder_session_whose_status_wait_sessions_reports_changed():
    """ORC-121 (changed): when `wait_sessions` reports that a coder session's status changed, read that
    session with `read_session` for its report; start the reviewer once it has reported the draft pull
    request with green CI. `wait_sessions` reports no CI any more (ORC-97)."""
    hit = [p for p in _paragraphs("lead")
           if "read_session" in p and "wait_sessions" in p and re.search(r"\bstatus\b[^.;]*\bchang", p)
           and "coder" in p and "reviewer" in p and "green ci" in p]
    assert hit, "no bullet of the lead's has it read a coder session with `read_session` when " \
                "`wait_sessions` reports its status changed, before starting the reviewer"
    assert not any(re.search(r"wait_sessions`? reports (its|the)[^.;]*\bci\b", p) for p in _paragraphs("lead")), \
        "ORC-121: the lead still reads a session when `wait_sessions` reports its pull request's CI"


def _cannot_get_ci_green(name):
    return [p for p in _paragraphs(name)
            if re.search(r"\bcan(no|')t\b", p) and re.search(r"\bci\b", p) and "green" in p
            and re.search(r"\bend (your|its) turn", p)]


def test_orc_230_the_example_coder_that_cannot_get_ci_green_reports_why_and_ends_its_turn():
    """ORC-230 (changed): if the coder cannot get its pull request's CI green on its head commit itself, it
    names the pull request's number, the failing check, why it fails and why it cannot fix it, and ends
    its turn (no longer an exception to waiting: ORC-218 ends its turn too)."""
    hit = _cannot_get_ci_green("coder")
    assert hit, "no bullet of the coder's has it end its turn when it cannot get its CI green itself"
    text = " ".join(hit)
    for what in (r"\bnumber\b", r"\bcheck\b", r"\bwhy\b[^.;]*\bfails?\b", r"\bwhy\b[^.;]*\bcan(no|')t\b[^.;]*\bfix"):
        assert re.search(what, text), (what, hit)


# --- the roles' triggers (ORC-269, ORC-277..ORC-280) ------------------------------------------------

# Each event a role's trigger names, and what its message says happened (a word of it, folded).
SAYS = {"github.pr.ci-passed": r"\bpass|\bgreen\b|\bsucce", "github.pr.ci-failed": r"\bfail|\bred\b",
        "github.pr.approved": r"\bapprov", "github.pr.changes-requested": r"\bchanges\b|\brequest",
        "github.pr.commented": r"\bcomment", "github.pr.pushed": r"\bpush", "github.pr.ready": r"\bready\b",
        "github.branch.ci-passed": r"\bpass|\bgreen\b|\bsucce", "github.branch.ci-failed": r"\bfail|\bred\b"}
REVIEWS = {"github.pr.approved", "github.pr.changes-requested", "github.pr.commented"}
PULL_EVENTS = {"github.pr.ci-passed", "github.pr.ci-failed", *REVIEWS}  # ORC-277
REVIEWER_EVENTS = {"github.pr.pushed", "github.pr.ready", "github.pr.ci-passed", "github.pr.ci-failed"}  # ORC-278
BRANCH_EVENTS = {"github.branch.ci-passed", "github.branch.ci-failed"}  # ORC-277, ORC-279


def _triggers(name):
    """The role's triggers (`triggers` beside its `briefing`, ORC-269), each checked for its shape."""
    found = _role(name).get("triggers")
    assert isinstance(found, list) and found, f"the example role {name} has no triggers (ORC-269)"
    for t in found:
        assert isinstance(t, dict) and set(t) == {"event", "message"}, f"{name}: a trigger is {{event, message}}: {t}"
        assert isinstance(t["event"], str) and t["event"], t
        assert isinstance(t["message"], str) and t["message"].strip(), t
    return found


def _check_triggers(name, events, placeholders):
    """The role has a trigger for each of `events` and for no other; each message says which happened
    and names `placeholders` (a tuple, or a function of the event; and `{reviewer}` for a review)."""
    triggers = _triggers(name)
    assert {t["event"] for t in triggers} == events, f"{name}'s triggers are for {sorted(t['event'] for t in triggers)}"
    for t in triggers:
        message = t["message"].lower()
        assert re.search(SAYS[t["event"]], message), f"{name}: the message for {t['event']} does not say it: {t['message']}"
        wanted = (placeholders(t["event"]) if callable(placeholders) else placeholders) + (("{reviewer}",) if t["event"] in REVIEWS else ())
        for p in wanted:
            assert p in t["message"], f"{name}: the message for {t['event']} names no {p}: {t['message']}"


@pytest.mark.parametrize("name", ["coder", "researcher", "poc-engineer"])
def test_orc_277_the_example_coder_researcher_and_poc_engineer_have_triggers_for_their_pull_requests_and_branchs_ci_and_reviews(name):
    """ORC-277: triggers for `github.pr.ci-passed`, `github.pr.ci-failed`, `github.pr.approved`,
    `github.pr.changes-requested` and `github.pr.commented`, each message saying which happened and
    naming the event's branch (`{branch}`, changed), the pull request's number (`{number}`) and head
    commit (`{head}`), and the reviewer (`{reviewer}`) for a review; and (changed) for
    `github.branch.ci-passed` and `github.branch.ci-failed`, each message saying which happened and naming
    the branch (`{branch}`), the head commit (`{head}`) and the run's URL (`{url}`)."""
    _check_triggers(name, PULL_EVENTS | BRANCH_EVENTS,
                    lambda event: ("{branch}", "{head}", "{url}") if event in BRANCH_EVENTS else ("{branch}", "{number}", "{head}"))


def test_orc_278_the_example_reviewer_has_triggers_for_pushes_ready_and_ci():
    """ORC-278: triggers for `github.pr.pushed`, `github.pr.ready`, `github.pr.ci-passed` and
    `github.pr.ci-failed`, each message saying which happened and naming `{branch}` (changed), `{number}`
    and `{head}`."""
    _check_triggers("reviewer", REVIEWER_EVENTS, ("{branch}", "{number}", "{head}"))


def test_orc_279_the_example_quality_engineer_has_triggers_for_its_branchs_ci():
    """ORC-279: triggers for `github.branch.ci-passed` and `github.branch.ci-failed`, each message
    saying which happened and naming the branch (`{branch}`, changed), the head commit (`{head}`) and the
    run's URL (`{url}`)."""
    _check_triggers("quality-engineer", BRANCH_EVENTS, ("{branch}", "{head}", "{url}"))


def test_orc_286_the_example_lead_has_triggers_for_branch_ci():
    """ORC-286: the lead (`lead.json`) has triggers for `github.branch.ci-passed` and
    `github.branch.ci-failed` and no other, each message saying which happened and naming the branch
    (`{branch}`), the head commit (`{head}`) and the run's URL (`{url}`)."""
    _check_triggers("lead", BRANCH_EVENTS, ("{branch}", "{head}", "{url}"))


def _default_branch_ci(p):
    return "default branch" in p and re.search(r"\bci\b", p) and re.search(MESSAGED, p)


def _own_branch_ci(p):
    return re.search(r"\byour own branch\b|\bintegration branch\b", p) and re.search(r"\bci\b", p) \
        and re.search(MESSAGED, p)


def test_orc_280_the_example_lead_watches_no_ci_of_the_default_or_its_own_branch_but_learns_of_it_from_its_triggers():
    """ORC-280 (changed): the lead is briefed to wait for, watch or poll no CI run of the default branch
    or of its own branch (no `gh run watch`, no `sleep`), but to learn of each from its triggers'
    messages (ORC-286)."""
    hit = [p for p in _paragraphs("lead") if (_default_branch_ci(p) or _own_branch_ci(p))
           and re.search(r"\b(no|not|never|nor|don't|without)\b[^.;]*(gh run watch|\bwatch|\bpoll|\bwait for)", p)]
    assert hit, "ORC-280: no bullet of the lead's has it watch no CI run of the default or its own branch " \
                "but learn of it when messaged"
    said = " ".join(hit)
    assert "gh run watch" in said and "sleep" in said, f"ORC-280: it names neither `gh run watch` nor `sleep`: {said}"
    assert "default branch" in said and re.search(r"\byour own branch\b|\bintegration branch\b", said), said


def test_orc_287_the_example_lead_makes_sure_each_push_to_the_default_branch_deploys():
    """ORC-287: the default branch has deployment workflows that run on a push to it, and the lead makes
    sure each push to it succeeds: messaged that CI failed there, it reads why (`gh run view
    --log-failed` on the run its message names), then starts a session to fix it or asks the user how
    to go on; messaged that CI passed there, it does nothing more for it."""
    hit = [p for p in _paragraphs("lead") if "default branch" in p and re.search(r"\bdeploy", p)]
    assert hit, "ORC-287: no bullet of the lead's says the default branch has deployment workflows"
    said = " ".join(hit)
    assert re.search(r"\bpush", said) and re.search(r"\bsucceed|\bsuccess", said), \
        f"ORC-287: it does not have the lead make sure each push to the default branch succeeds: {said}"
    assert "gh run view --log-failed" in said and re.search(r"\bfail", said), \
        f"ORC-287: messaged that CI failed there, it does not read why with `gh run view --log-failed`: {said}"
    assert re.search(r"start(s|ing)? a session", said) and re.search(r"\bask[^.;]*\buser\b", said), \
        f"ORC-287: it does not start a session to fix it or ask the user: {said}"
    assert re.search(r"\b(pass|green|succeed)[^.;]*\bnothing more\b|\bnothing more\b[^.;]*\b(pass|green|succeed)", said), \
        f"ORC-287: messaged that CI passed there, it is not told to do nothing more for it: {said}"


def test_orc_288_the_example_lead_sees_that_a_failure_on_its_own_branch_is_acted_on():
    """ORC-288: messaged that CI failed on its own branch (its integration branch), the lead checks
    whether the session whose work it is (the live session on that branch, else the one whose pull
    request was last merged into it) is live and acting on it (`list_sessions`, `read_session`), and
    where not, instructs it (`send_message`, or `resume_session` where it has ended); messaged that CI
    passed there, it does nothing more for it."""
    hit = [p for p in _paragraphs("lead") if _own_branch_ci(p) and re.search(r"\bfail", p) and "send_message" in p]
    assert hit, "ORC-288: no bullet of the lead's says what to do when messaged that CI failed on its own branch"
    said = " ".join(hit)
    for tool in ("list_sessions", "read_session", "send_message", "resume_session"):
        assert tool in said, f"ORC-288: it does not name `{tool}`: {said}"
    assert re.search(r"\blast merged\b|\bmerged[^.;]*\blast\b", said), \
        f"ORC-288: it does not name the session whose pull request was last merged into it: {said}"
    assert re.search(r"\blive\b", said) and re.search(r"\bact(s|ing)? on\b", said), \
        f"ORC-288: it does not check that the session is live and acting on the failure: {said}"
    assert re.search(r"\b(pass|green|succeed)[^.;]*\bnothing more\b|\bnothing more\b[^.;]*\b(pass|green|succeed)", said), \
        f"ORC-288: messaged that CI passed there, it is not told to do nothing more for it: {said}"


WAITING = (r"--watch", r"\bgh run watch\b", r"\bsleep\b", r"\bevery minute\b", r"\bminute or so\b",
           r"\bwatch(es|ing)?\b(?! how long)[^.;]*\b(ci|checks?|run)\b", r"\bpoll")


@pytest.mark.parametrize("name", ["coder", "reviewer", "researcher", "poc-engineer", "quality-engineer"])
def test_orc_280_the_example_roles_with_triggers_wait_for_watch_or_poll_no_ci_run_and_no_review(name):
    """ORC-280: the coder, reviewer, researcher, PoC engineer and quality engineer are briefed to wait
    for, watch or poll no CI run and no review (no `gh pr checks --watch`, no `gh run watch`, no
    `sleep`, no looking again every minute or so): a sentence may name these only after a word that
    forbids them."""
    told = [(w, x) for p in _paragraphs(name) for x in re.split(r"(?<=[.;])\s", p) for w in WAITING
            if (m := re.search(w, x)) and not re.search(r"\b(no|not|never|nor|don't|without)\b", x[:m.start()])]
    assert not told, f"ORC-280: the {name} is still briefed to wait for, watch or poll: {told}"


@pytest.mark.parametrize("name", ["coder", "reviewer", "researcher", "poc-engineer", "quality-engineer"])
def test_orc_280_the_example_roles_with_triggers_end_their_turn_and_go_on_when_messaged(name):
    """ORC-280: they end their turn and go on when they are messaged that the event has come (their
    triggers, ORC-277..ORC-279)."""
    hit = [p for p in _paragraphs(name) if ends_turn_until_messaged(p)]
    assert hit, f"ORC-280: no bullet of the {name}'s has it end its turn and go on when it is messaged"


@pytest.mark.parametrize("name", ["coder", "reviewer", "researcher", "poc-engineer", "quality-engineer"])
def test_orc_289_the_example_roles_act_on_their_target_branchs_events_only_for_failures_of_their_own_changes(name):
    """ORC-289: a message of their triggers names the event's branch, their own branch or their target
    branch (`TARGET_BRANCH` where they have one, else the default branch); for one naming their
    target branch (not their own), they act only where it reports CI failed: read why (such as `gh run
    view --log-failed`) and, only where the failure comes from their own branch's changes (the
    reviewer's: the pull request it reviews), act on it as on their own branch, else do nothing."""
    hit = [p for p in _paragraphs(name) if "target_branch" in p and re.search(MESSAGED + r"|\btriggers?\b", p)
           and re.search(r"\bfail", p)]
    assert hit, f"ORC-289: no bullet of the {name}'s says what to do with a message naming its target branch"
    said = " ".join(hit)
    assert "default branch" in said and re.search(r"\b(your|its) own branch\b", said), \
        f"ORC-289: the {name} is not told the branch is its own or its target (else the default branch): {said}"
    assert "gh run view --log-failed" in said, f"ORC-289: the {name} does not read why it failed: {said}"
    own = r"\bpull request (you|it) review" if name == "reviewer" else r"\b(your|its) own (branch'?s? )?changes\b"
    assert re.search(own, said), f"ORC-289: the {name} does not act only on failures from its own changes: {said}"
    assert re.search(r"\bnothing\b", said) and re.search(r"\bonly\b", said), \
        f"ORC-289: the {name} is not told to do nothing for any other event of its target branch: {said}"
