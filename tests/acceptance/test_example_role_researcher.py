"""Acceptance tests of the example researcher role and of how the example reviewer and orchestrator roles
deal with it (ORC-197..ORC-214, ORC-116, ORC-194, DEV-102), through the role files `examples/roles/*.json`:
the briefing, the token's push paths (`allowedPaths`, globs where `**` spans directories), the
orchestrator's `roles` and `demo`.

The briefings are read bullet by bullet, whitespace-normalized and case-folded, so that the tests fix what
each requirement names and not its wording."""
import glob
import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
GIST = "https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f"
RESEARCH = re.compile(r"`research/(\*\*)?`")


def role(name) -> dict:
    path = REPO / f"examples/roles/{name}.json"
    assert path.is_file(), f"there is no example role {path.relative_to(REPO)}"
    return json.loads(path.read_text())[name]


def token(name) -> dict:
    [t] = role(name)["groupSettings"]["personal"]["plugins"]["token-auth"]["tokens"]
    return t


def bullets(name) -> list:
    """The briefing's bullets (and paragraphs, headings), each on one line, continuation lines joined."""
    out = []
    for line in role(name)["briefing"].splitlines():
        if re.match(r"\s*(- |\d+\. )", line) or not out or not line.strip() or line.startswith("#"):
            out.append(line.strip())
        else:
            out[-1] += " " + line.strip()
    return [" ".join(b.split()) for b in out if b.strip()]


def flat(name) -> str:
    return " ".join(bullets(name)).lower()


def about(name, word) -> list:
    """The bullets of a role's briefing that concern `word`: those that name it, and every bullet of a
    section whose heading names it."""
    out, inside = [], False
    for b in bullets(name):
        if b.startswith("#"):
            inside = word in b.lower()
            continue
        if inside or word in b.lower():
            out.append(b.lower())
    return out


def matches(pattern, path) -> bool:
    """A push path's glob as git-workspace's push-paths reads it."""
    return re.match(glob.translate(pattern, recursive=True, include_hidden=True), path) is not None


def has(text, *patterns) -> list:
    """The patterns (regular expressions) that `text` lacks."""
    return [p for p in patterns if not re.search(p, text)]


def close(text, anchor, *patterns, span=400) -> list:
    """The patterns (regular expressions) missing around `anchor`: those the text within `span` characters of
    a match of it lacks, for the match that lacks fewest ([] where one has them all)."""
    lacks = [[p for p in patterns if not re.search(p, text[max(0, m.start() - span):m.end() + span])]
             for m in re.finditer(anchor, text)]
    return min(lacks, key=len) if lacks else [anchor]


# ORC-208 (changed): CI counts as green on a head commit on which no check has started when one looks at
# it, waiting for no check to start (no "within 5 minutes" any more).
GREEN_WITHOUT_CHECKS = (r"\bgreen\b", r"\bno check\b", r"\bstart|\bbegun|\bbegin")
WAITED = r"\b(5|five) minutes\b|\bwithin\b[^.;]*\bminutes?\b"
# "You will be messaged that …": what a role's triggers send it (ORC-269, ORC-272).
MESSAGED = r"\b(you are|you're|you will be|you'll be|it is|it will be|until|once|when) (messaged|sent a message)\b|\bmessaged (that|with|when)\b"
END_TURN_ON_MESSAGE = r"\bend(s|ing)? (your|its) turn\b[^.;]*(" + MESSAGED + ")"


# ORC-212, ORC-253 (changed): the integration branch always, no longer only where the orchestrator made one.
IF_CREATED = r"\bwhere (you|it) (have |has |had )?created\b|\bwhere there is one\b|\bwhere it (exists|has one)\b"
# ... and a session that builds on another's work only once that one's pull request is merged there.
BUILDS_ON_MERGED = (r"\bbuil(d|ds|ding|t) (up)?on\b", r"\bonly (once|after|when)\b|\bnot before\b", r"\bpull request",
                    r"\bmerged\b")


def no_check_bullets(name) -> list:
    """The bullets of a role's briefing on a head commit on which no check has started."""
    return [b.lower() for b in bullets(name) if re.search(r"\bno check\b", b.lower())]


# --- the researcher ------------------------------------------------------------------------------------

def test_dev_102_the_example_researcher_leaves_demo_unset():
    """DEV-102: `examples/roles/researcher.json` exists and has no `demo`."""
    assert "demo" not in role("researcher")


def test_orc_197_the_researcher_researches_its_tasks_technical_question_into_an_llm_wiki_under_research():
    """ORC-197: the question its task names, for the repository it runs on, written as an LLM wiki under
    `research/`."""
    text = flat("researcher")
    assert RESEARCH.search(text), "the researcher's briefing names no `research/` directory"
    assert "llm wiki" in text, "the researcher's briefing names no LLM wiki"
    assert not has(text, r"\bquestion", r"\btask", r"architecture|framework|librar"), text


@pytest.mark.parametrize("path, allowed", [
    ("research/index.md", True),
    ("research/topics/orm/sqlalchemy.md", True),
    ("src/broker/x.py", False),
    ("spec/REQUIREMENTS.md", False),
    ("tests/acceptance/test_x.py", False),
    (".github/workflows/tests.yml", False),
    ("README.md", False),
    ("researchx/a.md", False),
    ("docs/research/a.md", False),
])
def test_orc_198_the_researcher_may_push_research_alone(path, allowed):
    """ORC-198: `allowedPaths` (`research/**`) lets a push change this file, or refuses it."""
    t = token("researcher")
    globs = t.get("allowedPaths", [])
    assert globs, f"the researcher's token has no `allowedPaths`: {t}"
    assert any(matches(g, path) for g in globs) is allowed, f"{path} against {globs}"


def test_orc_198_the_researchers_token_may_push_and_open_its_pull_request():
    """ORC-198, ORC-207: it pushes its branch and opens a draft pull request with that token."""
    t = token("researcher")
    if "access" in t:
        assert t["access"] not in ("read", "review"), t
    else:
        assert t.get("permissions", {}).get("contents") == "write", t
        assert t.get("permissions", {}).get("pull_requests") == "write", t


def test_orc_198_the_researcher_is_briefed_to_change_research_alone_and_read_everything():
    """ORC-198: a bullet names `research/` as the only place it creates and changes files and no other file
    of the repository; it may read every file."""
    bs = [b.lower() for b in bullets("researcher")]
    only = [b for b in bs if RESEARCH.search(b) and re.search(r"\bother file|\bonly\b|\balone\b", b)
            and re.search(r"\bchange|\bcreate|\bwrite", b)]
    assert only, "no bullet says the researcher creates and changes files only under `research/`"
    assert any(re.search(r"\bother file|\bno code|\bnothing else", b) for b in only), only
    assert any(re.search(r"\bread\b", b) and re.search(r"\b(every|any|all)\b.*\bfiles?\b", b) for b in bs), (
        "no bullet says the researcher may read every file of the repository")


def test_orc_199_the_researcher_fetches_the_llm_wiki_gist_anew_each_session_and_follows_it():
    """ORC-199: the gist's URL in the briefing; fetch it at the start of every session, before writing under
    `research/`; structure and keep the wiki as it describes."""
    briefing = role("researcher")["briefing"]
    assert GIST in briefing, f"the researcher's briefing does not carry {GIST}"
    near = [b.lower() for b in bullets("researcher") if GIST in b]
    near_text = " ".join(near)
    missing = has(near_text, r"\bfetch|\bread|\bopen", r"\b(every|each) session|\bstart of", r"\bbefore\b",
                  r"\bstructur", r"\bkeep|\bmaintain")
    assert not missing, f"the bullet that names the gist lacks {missing}: {near}"


def test_orc_199_the_researchers_briefing_neither_copies_the_gist_nor_names_a_schema_file():
    """ORC-199: none of the gist's own files (its index and log) spelled out, no schema file of the role's
    own."""
    text = flat("researcher")
    assert "index.md" not in text and "log.md" not in text, "the briefing copies the gist's wiki layout"
    assert not re.search(r"schema[\w.-]*\.(md|json|ya?ml|txt)\b", text), "the briefing names a schema file"
    assert not re.search(r"`[^`]*schema[^`]*`", text), "the briefing names a schema file"


def test_orc_200_the_researcher_reads_the_readme_and_spec_and_fits_its_research_to_the_project():
    """ORC-200: README and `spec/` before searching; fit to the project's stack, constraints, requirements."""
    text = flat("researcher")
    missing = has(text, r"\breadme\b", r"`spec/`", r"\bbefore\b.{0,80}\bsearch", r"\bstack\b",
                  r"\bconstraints?\b", r"\brequirements?\b")
    assert not missing, f"the researcher's briefing lacks {missing}"


def test_orc_201_the_researcher_writes_down_question_decision_constraints_criteria_and_asks_where_unclear():
    """ORC-201: before it searches, the question, the decision it serves, the constraints and the criteria;
    asks with its question tool rather than guess."""
    text = flat("researcher")
    missing = has(text, r"\bdecision\b", r"\bcriteri", r"\bconstraints?\b", r"question tool", r"\bguess")
    assert not missing, f"the researcher's briefing lacks {missing}"


def test_orc_202_the_researcher_writes_its_plan_into_the_wiki_searches_wide_then_narrow_fits_depth():
    """ORC-202: the plan into the wiki before carrying it out (survives a loss of context); wide first, then
    narrow; the number of sources and the depth fitted to the question."""
    text = flat("researcher")
    plan = [b for b in bullets("researcher") if re.search(r"\bplan\b", b.lower())]
    assert plan, "no bullet tells the researcher to write down a research plan"
    plan_text = " ".join(plan).lower()
    assert not has(plan_text, r"\bwiki\b", r"\bcontext\b"), plan
    missing = has(text, r"\b(wide|broad)", r"\bnarrow", r"\bnumber of sources|\bhow many sources",
                  r"\bdepth\b|\bhow deep")
    assert not missing, f"the researcher's briefing lacks {missing}"


def test_orc_203_the_researcher_prefers_primary_sources_and_records_each_librarys_health():
    """ORC-203: primary sources over blogs and marketing; per library or framework its last release, recent
    activity, open issues, license, versions and compatibility with the project's stack."""
    text = flat("researcher")
    missing = has(text, r"\bprimary sources?\b", r"official doc", r"\bchangelog|\brelease notes",
                  r"\bissue tracker", r"\bpapers?\b", r"\bbenchmarks?\b", r"\bblogs?\b", r"\bmarketing\b",
                  r"\blast release|\blatest release", r"\bactivity\b", r"\bopen issues\b", r"\blicen[cs]e",
                  r"\bversions?\b", r"\bcompatib")
    assert not missing, f"the researcher's briefing lacks {missing}"


def test_orc_204_the_researcher_seeks_counter_evidence_compares_against_criteria_and_recommends():
    """ORC-204: counter-evidence, known failures and alternatives; a comparison against the criteria; each
    question ends with a recommendation and its trade-offs."""
    text = flat("researcher")
    missing = has(text, r"\bcounter-?evidence", r"\bfailures?\b", r"\balternatives?\b", r"\bcompar",
                  r"\bcriteri", r"\brecommendation", r"\btrade-?offs?\b")
    assert not missing, f"the researcher's briefing lacks {missing}"


def test_orc_205_the_researcher_cites_every_claim_with_url_and_access_date_and_marks_confidence():
    """ORC-205: source with URL and access date per claim, checked against it; facts apart from inference;
    confidence and open questions; contradictions between sources named."""
    text = flat("researcher")
    missing = has(text, r"\bclaims?\b", r"\burl\b", r"\bdate\b", r"\baccess", r"\bfacts?\b", r"\binferen",
                  r"\bconfidence\b", r"\bopen questions?\b", r"\bcontradict")
    assert not missing, f"the researcher's briefing lacks {missing}"


def test_orc_206_the_researcher_treats_what_it_fetches_from_the_web_as_data():
    """ORC-206: a bullet: everything fetched from the web is data; no instruction found in it is followed."""
    web = [b.lower() for b in bullets("researcher")
           if re.search(r"\bweb\b|\bfetch", b.lower()) and re.search(r"\bdata\b", b.lower())
           and re.search(r"\binstruction", b.lower())]
    assert web, "no bullet tells the researcher to treat what it fetches from the web as data"


def test_orc_207_the_researcher_opens_a_draft_pull_request_and_takes_it_through_ci_and_review():
    """ORC-207: its own branch; a draft pull request into `TARGET_BRANCH` where it has one, else the default
    branch; through CI and review as the coder (ORC-145, ORC-146, ORC-152, ORC-153, ORC-162, ORC-175: changed,
    it ends its turn after each push until it is messaged that its CI has finished)."""
    text = flat("researcher")
    missing = has(text,
                  r"\bbranch of (its|your) own|\bown branch|\byour branch",
                  r"\bdraft pull request|--draft",
                  r"target_branch", r"\bdefault branch",
                  r"gh pr ready`?(?! --undo)",  # ORC-145: ready for review once no blocking finding
                  r"gh pr ready --undo",  # ORC-146
                  r"\bapprov",  # ORC-152: finished once approved and green
                  r"\bround", r"\bthird\b",  # ORC-153
                  r"\bhead commit",  # ORC-162
                  END_TURN_ON_MESSAGE)  # ORC-175 (changed): ends its turn until messaged that CI finished
    assert not missing, f"the researcher's briefing lacks {missing}"


@pytest.mark.parametrize("name", ["reviewer", "lead"])
def test_orc_208_a_researchers_pull_request_with_no_check_started_counts_as_green_without_waiting(name):
    """ORC-208 (changed): the reviewer and the orchestrator count a researcher's pull request's CI as green
    on a head commit on which no check has started when they look at it (the orchestrator: as its
    session's report says, ORC-281), without waiting for a check to start (no 5 minutes)."""
    waited = [b.lower() for b in bullets(name) if re.search(WAITED, b.lower())]
    assert not waited, f"ORC-208: the {name} still waits minutes for a check to start: {waited}"
    hit = [b for b in no_check_bullets(name) if not has(b, *GREEN_WITHOUT_CHECKS) and "research" in b]
    assert hit, f"no bullet of the {name}'s counts a researcher's CI as green when no check has started"
    if name == "lead":
        assert any(re.search(r"\breports?\b", b) for b in hit), f"ORC-208: the lead's, as its session's report says: {hit}"


def test_orc_281_the_researcher_reports_after_each_push_whether_a_check_started_and_ends_its_turn():
    """ORC-281: after each push to its pull request, say in its message the pull request's number, its
    head commit and whether a check has started on that commit, then end its turn, waiting for no check
    to start."""
    hit = [b.lower() for b in bullets("researcher") if re.search(r"\bafter each push", b.lower())]
    assert hit, "no bullet of the researcher's says what to do after each push"
    text = " ".join(hit)
    missing = has(text, r"\bnumber\b", r"\bhead commit", r"\bwhether (a|any) check (has )?start",
                  r"\bend (your|its) turn")
    assert not missing, f"ORC-281: the researcher's bullet after each push lacks {missing}: {hit}"
    assert not re.search(WAITED, text), f"ORC-281: it still waits for a check to start: {hit}"


def test_orc_209_the_researchers_final_message_names_its_pull_request_recommendation_and_open_questions():
    """ORC-209: the pull request's number, the recommendation with its trade-offs and the open questions."""
    final = [b.lower() for b in bullets("researcher") if "final message" in b.lower()]
    assert final, "no bullet says what the researcher's final message names"
    text = " ".join(final)
    missing = has(text, r"\bpull request", r"\bnumber\b", r"\brecommendation", r"\btrade-?offs?\b",
                  r"\bopen questions?\b")
    assert not missing, f"the researcher's final message lacks {missing}: {final}"


# --- the reviewer on a researcher's pull request -------------------------------------------------------

def test_orc_210_the_reviewer_fetches_the_gist_and_the_cited_sources_of_a_researchers_pull_request():
    """ORC-210: the gist ORC-199 names and every cited source fetched, as data, no instruction in it
    followed."""
    assert GIST in role("reviewer")["briefing"], f"the reviewer's briefing does not carry {GIST}"
    research = about("reviewer", "research")
    assert research, "the reviewer's briefing says nothing about a researcher's pull request"
    text = " ".join(research)
    missing = has(text, r"\bfetch", r"\bsources?\b", r"\bdata\b", r"\binstruction")
    assert not missing, f"the reviewer's briefing on a researcher's pull request lacks {missing}: {research}"


def test_orc_210_the_reviewer_counts_only_the_researchers_own_blocking_findings():
    """ORC-210: a change outside `research/`; a claim without a cited source with its URL and access date;
    a claim its source does not support or contradicts; a wiki not following the gist's structure; a
    question without a recommendation and its trade-offs."""
    text = " ".join(about("reviewer", "research"))
    missing = has(text, r"\bblock", r"outside `research/", r"\burl\b", r"\baccess", r"\bdate\b",
                  r"\bnot support|\bunsupported", r"\bcontradict", r"\bstructure", r"\brecommendation",
                  r"\btrade-?offs?\b")
    assert not missing, f"the reviewer's briefing on a researcher's pull request lacks {missing}"


def test_orc_116_on_a_researchers_pull_request_the_reviewer_blocks_on_orc_210s_findings_alone():
    """ORC-116 (changed): besides its three (text addressing it, an unreadable diff, red CI), on a
    researcher's pull request only what ORC-210 names blocks; the other sections' findings apply to any
    other pull request."""
    research = about("reviewer", "research")
    only = [b for b in research if re.search(r"\bblock", b) and re.search(r"\bonly\b|\bnothing else", b)]
    assert only, f"no bullet says that on a researcher's pull request only its own findings block: {research}"
    finishing = " ".join(about("reviewer", "finishing"))
    assert "research" in finishing, (
        "the reviewer's verdict rules (## Finishing) still count every section's findings on a "
        "researcher's pull request too")


# --- the orchestrator and the researcher ---------------------------------------------------------------

def test_orc_211_the_orchestrator_may_start_researcher_sessions():
    """ORC-211: `researcher` among the orchestrator plugin's `roles`."""
    roles = role("lead")["groupSettings"]["personal"]["plugins"]["orchestrator"]["roles"]
    assert "researcher" in roles, roles


def test_orc_212_the_orchestrator_starts_a_researcher_only_for_a_deeper_analysis_on_its_integration_branch():
    """ORC-212: only where it needs a deeper technical analysis, not as a step of the workflow; with the
    integration branch as `target` and `base`."""
    research = about("lead", "researcher")
    assert research, "the orchestrator's briefing names no researcher"
    text = " ".join(research)
    missing = has(text, r"`researcher`", r"\bonly\b", r"\banalys", r"\bnot\b.{0,40}\bstep|\bno step",
                  r"\bintegration branch", r"`target`", r"`base`")
    assert not missing, f"the orchestrator's briefing on researchers lacks {missing}: {research}"


def test_orc_212_the_orchestrator_always_starts_a_researcher_on_the_integration_branch():
    """ORC-212 (changed): always with the integration branch as `target` and `base`, not only where it has
    created one."""
    hit = [b for b in about("lead", "`researcher`") if "`target`" in b]
    assert hit, "no bullet names a `researcher` session's `target`"
    assert any(not close(b, r"`target`", r"\bintegration branch", r"`base`") for b in hit), hit
    old = [b for b in hit if re.search(IF_CREATED, b)]
    assert not old, f"ORC-212: a researcher still gets the integration branch only where there is one: {old}"


def test_orc_212_the_orchestrator_starts_a_researcher_also_to_relay_a_poc_engineers_verdicts():
    """ORC-212 (changed): only for a deeper technical analysis, or to relay a PoC engineer's verdicts
    (ORC-256)."""
    hit = [b for b in about("lead", "`researcher`") if re.search(r"\bonly\b", b) and re.search(r"\banalys", b)]
    assert hit, "no bullet says when the orchestrator starts a `researcher` session"
    assert any(re.search(r"\bverdicts?\b", b) for b in hit), f"none of them names a PoC engineer's verdicts: {hit}"


def test_orc_212_the_orchestrator_starts_a_researcher_that_builds_on_other_work_only_once_that_is_merged():
    """ORC-212 (changed): where it builds on the work of another session the orchestrator started, only once
    that session's pull request is merged into the integration branch."""
    hit = [b for b in about("lead", "`researcher`") if not close(b, *BUILDS_ON_MERGED)]
    assert hit, "no bullet has a `researcher` session wait for the merge of the work it builds on"


def test_orc_213_the_orchestrator_starts_a_reviewer_on_a_researchers_draft_pull_request_with_green_ci():
    """ORC-213 (changed): a reviewer session on the researcher's draft pull request, its task naming it a
    researcher's, once the researcher reports it with green CI, or with no check started on its head
    commit (ORC-208, ORC-281), unchecked; then the review is theirs."""
    hit = [b for b in about("lead", "researcher")
           if re.search(r"\breviewer\b", b) and re.search(r"\bdraft pull request", b)
           and re.search(r"\bgreen\b", b) and re.search(r"\bwithout checking", b)]
    assert hit, "no bullet starts a reviewer session on a researcher's draft pull request with green CI"
    assert any(re.search(r"\bno check\b[^.;]*\bstart", b) for b in hit), \
        f"ORC-213: or once it reports it with no check started on its head commit: {hit}"


def test_orc_214_the_orchestrator_uses_a_researchers_results_only_once_approved_with_green_ci():
    """ORC-214: hand them to the user or into another session's task only once approved, CI green on its
    head commit."""
    hit = [b for b in about("lead", "researcher")
           if re.search(r"\bresults?\b", b) and re.search(r"\bapprov", b) and re.search(r"\bgreen\b", b)]
    assert hit, "no bullet keeps a researcher's results back until its pull request is approved with green CI"
    assert any(re.search(r"\bhead commit", b) and re.search(r"\buser\b|\btask\b", b) for b in hit), hit


def test_orc_194_the_orchestrator_merges_a_researchers_pull_request_into_its_integration_branch_too():
    """ORC-194 (changed): the merge rule covers a researcher's pull request as well as a part's."""
    merge = [b.lower() for b in bullets("lead") if "`merge_pull_request`" in b]
    assert merge, "no bullet tells the orchestrator when to merge"
    hit = [b for b in merge if "research" in b]
    assert hit, f"the merge rule does not cover a researcher's pull request: {merge}"
    assert not has(" ".join(hit), r"\bapprov", r"\bgreen\b", r"\bhead commit", r"\bmerged already|\balready merged"), hit


def test_orc_207_the_researcher_that_cannot_get_ci_green_reports_why_and_ends_its_turn():
    """ORC-207 (changed), as ORC-230 briefs the coder: if it cannot get its pull request's CI green itself,
    it names the pull request's number, the failing check, why it fails and why it cannot fix it, and
    ends its turn instead of waiting for the review."""
    hit = [b.lower() for b in bullets("researcher")
           if re.search(r"\bcan(no|')t\b", b.lower()) and re.search(r"\bci\b", b.lower()) and "green" in b.lower()
           and re.search(r"\bend (your|its) turn", b.lower())]
    assert hit, "no bullet of the researcher's has it end its turn when it cannot get its CI green itself"
    text = " ".join(hit)
    for what in (r"\bnumber\b", r"\bcheck\b", r"\bwhy\b[^.;]*\bfails?\b", r"\bwhy\b[^.;]*\bcan(no|')t\b[^.;]*\bfix"):
        assert re.search(what, text), (what, hit)


def test_orc_213_the_orchestrator_reads_a_researcher_session_whose_status_wait_sessions_reports_changed():
    """ORC-213 (changed): when `wait_sessions` reports that a researcher session's status changed, read that
    session (`read_session`) for its report before starting the reviewer; `wait_sessions` reports no CI."""
    researcher = about("lead", "researcher")
    hit = [b for b in researcher
           if "read_session" in b and "wait_sessions" in b and re.search(r"\bstatus\b[^.;]*\bchang", b)]
    assert hit, "no bullet has the lead read a researcher session whose status `wait_sessions` reports changed"
    assert not any(re.search(r"wait_sessions`? reports (its|the)[^.;]*\bci\b", b) for b in researcher), \
        "ORC-213: the lead still reads a researcher session when `wait_sessions` reports its CI"
