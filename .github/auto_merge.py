#!/usr/bin/env python3
"""The auto-merge (REQUIREMENTS.md, "Tests in CI": CI-24 to CI-27; SECURITY.md: CI-28 to CI-30): of the open
pull requests whose head is the commit HEAD_SHA (of every one, where it is empty), those that meet every
condition; the log names, for each other one, the conditions it does not meet. Run by
.github/workflows/auto-merge.yml, always the default branch's copy.

    GH_TOKEN     reads
    MERGE_TOKEN  merges; without it nothing is merged, and `ready=true` goes to GITHUB_OUTPUT where a
                 pull request meets every condition

What a pull request's author writes (file names, check names) is logged quoted: a line of the log that
begins with `::` is a command to GitHub. The standard library alone."""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import quote

REPO = os.environ["GITHUB_REPOSITORY"]
API = f"{os.environ.get('GITHUB_API_URL', 'https://api.github.com')}/repos/{REPO}"
REVIEWER = "agent-sandbox-reviewer-app[bot]"  # as GitHub names the App's reviews; no user's login holds a [
TESTS = ".github/workflows/tests.yml"
OWN = ".github/workflows/auto-merge"  # this workflow, and the one a review starts
FILES_CAP = 3000  # GitHub lists no more of a pull request's files
BY_ITSELF = ("plugins/", "web/")  # what a pull request may change to be merged without a person (CI-25), each its spec/ folders included
READY = "Ready for review, every test run"  # tests.yml's job that runs for every pull request that is no draft, and for no draft, once its other jobs have
BASE_CHANGED = ("base_ref_changed", "automatic_base_change_succeeded")  # by a person; by GitHub, its base deleted
PASSED = ("success", "skipped", "neutral")


class Incomplete(Exception):
    """GitHub listed fewer entries than it says there are."""


def ask(url, token, body=None):
    """GitHub's answer and the URL of the list's next page (None: the last); a read tried three times."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, method="PUT" if data else "GET", headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                links = [link.split(";") for link in (answer.headers.get("Link") or "").split(",")]
                following = [link[0].strip(" <>") for link in links if 'rel="next"' in "".join(link[1:])]
                return json.load(answer), following[0] if following else None
        except urllib.error.URLError as e:
            if data or attempt == 2 or getattr(e, "code", 500) < 500:
                raise
            time.sleep(2)


def get(path):
    return ask(API + path, os.environ["GH_TOKEN"])[0]


def listed(path, key=None) -> list:
    """Every entry of a list, page by page (`key`: its field in each answer, beside its total_count)."""
    found, url = [], f"{API}{path}{'&' if '?' in path else '?'}per_page=100"
    while url:
        answer, url = ask(url, os.environ["GH_TOKEN"])
        found += answer[key] if key else answer
    if key and len(found) < answer["total_count"]:
        raise Incomplete(f"the list of {key} is not complete ({len(found)} of {answer['total_count']})")
    return found


def files_unmet(pull) -> list:
    """CI-25: the complete list of its files, each of its paths under one of BY_ITSELF."""
    files = listed(f"/pulls/{pull['number']}/files")
    unmet = []
    if not files:
        unmet.append("it changes no file")
    if len(files) != pull["changed_files"] or len(files) >= FILES_CAP:
        unmet.append(f"the list of its files is not complete ({len(files)} of {pull['changed_files']})")
    paths = [p for f in files for p in (f["filename"], f.get("previous_filename")) if p]
    outside = [p for p in paths if not p.startswith(BY_ITSELF)]
    if outside:
        unmet.append(f"it changes {len(outside)} path(s) outside {' and '.join(BY_ITSELF)}: {json.dumps(outside[:5])}")
    return unmet


def reviews_unmet(pull, changed) -> list:
    """CI-28, and CI-24's requested changes: each author's latest review that approves or requests changes,
    a dismissed one (GitHub no longer says which it was) neither. An approval from before the base was last
    `changed` was of other changes."""
    latest = {}
    for review in sorted((r for r in listed(f"/pulls/{pull['number']}/reviews")
                          if r["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")),
                         key=lambda r: (r["submitted_at"], r["id"])):
        latest[(review["user"] or {}).get("login")] = review

    def counts(login, review):
        if review["state"] != "APPROVED" or review["commit_id"] != pull["head"]["sha"] or not review["user"] \
                or review["submitted_at"] <= changed:
            return False
        if review["user"]["type"] == "Bot":
            return login == REVIEWER
        return review["user"]["type"] == "User" and \
            get(f"/collaborators/{login}/permission")["permission"] in ("admin", "write")
    unmet = [f"{login} requests changes" for login, r in latest.items() if r["state"] == "CHANGES_REQUESTED"]
    if not any(counts(login, r) for login, r in latest.items()):
        unmet.append(f"its head commit has no approval by {REVIEWER} or a person with write access"
                     + (f" since its base was changed ({changed})" if changed else ""))
    return unmet


def runs_unmet(pull, changed) -> list:
    """Why the runs of its branch on its head commit may not all be this pull request's, into its base.
    GitHub does not say which pull request or base a run was for, only its commit and its branch (a run's
    title is its author's, its jobs the base branch's), and starts it seconds or more after its event. So the
    commit itself is the evidence: it came onto the branch after the base was last `changed`, and no other
    pull request of the branch was open since."""
    sha, branch = pull["head"]["sha"], pull["head"]["ref"]
    pushed = min((a["timestamp"] for a in listed(f"/activity?ref={quote(f'refs/heads/{branch}', safe='')}")
                  if a["after"] == sha), default="")  # "": not on record, before everything
    unmet = []
    if changed and pushed <= changed:
        unmet.append(f"its base was changed ({changed}) after its head commit was pushed ({pushed or 'at an unknown time'}): "
                     "its runs may be those into another base; a new commit gets its own")
    owner = REPO.split("/")[0]
    others = [p["number"] for p in listed(f"/pulls?state=all&head={quote(f'{owner}:{branch}', safe='')}")
              if p["number"] != pull["number"] and p["head"]["ref"] == branch
              and (p["head"]["repo"] or {}).get("full_name") == REPO and (p["closed_at"] or "9") >= pushed]
    if others:
        unmet.append(f"its runs may be those of another pull request from its branch: {', '.join(f'#{n}' for n in others)}")
    return unmet


def ci_unmet(pull, changed) -> list:
    """CI-26: the pull request's own tests have run, and every run, check and commit status on its head
    commit has finished, the latest of each passed, the auto-merge's own left out."""
    sha, head = pull["head"]["sha"], ((pull["head"]["repo"] or {}).get("full_name"), pull["head"]["ref"])

    def source(run):
        return (run["head_repository"] or {}).get("full_name"), run["head_branch"]
    try:
        runs = sorted(listed(f"/actions/runs?head_sha={sha}", "workflow_runs"), key=lambda r: r["id"])
        checks = sorted(listed(f"/commits/{sha}/check-runs", "check_runs"), key=lambda c: c["id"])
        statuses = listed(f"/commits/{sha}/status", "statuses")
        own = {r["check_suite_id"] for r in runs if r["path"].startswith(OWN)}
        runs = [r for r in runs if r["check_suite_id"] not in own]
        unmet = runs_unmet(pull, changed) if head[0] == REPO else []
        tests = [r for r in runs if (r["path"], r["event"], *source(r)) == (TESTS, "pull_request", *head)]
        # The run's jobs, not its checks: any workflow may write a check of that name.
        jobs = listed(f"/actions/runs/{tests[-1]['id']}/jobs", "jobs") if tests else []
    except Incomplete as e:
        return [str(e)]
    if not tests or tests[-1]["conclusion"] != "success" \
            or not any(j["name"] == READY and j["conclusion"] == "success" for j in jobs):
        unmet.append(f"the tests of a pull request that is no draft have not passed in its latest run on {sha}")
    # A run counts beside its checks: between two of its jobs every check there is may have finished, and
    # one that fails to start has none. Another branch's or repository's run is another check, so it hides
    # none of this one's.
    workflow = {r["check_suite_id"]: (r["path"], r["event"], *source(r)) for r in runs}
    latest = {workflow[r["check_suite_id"]]: (r["path"], r) for r in runs}
    latest |= {(*workflow.get(c["check_suite"]["id"], (c["app"]["slug"],)), "check", c["name"]): (c["name"], c)
               for c in checks if c["check_suite"]["id"] not in own}
    states = [(r["path"], "unfinished") for r in runs if r["status"] != "completed"]
    states += [(name, x["conclusion"] if x["status"] == "completed" else "unfinished") for name, x in latest.values()]
    states += [(s["context"], "unfinished" if s["state"] == "pending" else s["state"]) for s in statuses]
    return unmet + [f"{json.dumps(name)} on its head commit: {state}"
                    for name, state in dict.fromkeys(states) if state not in PASSED]


def unmet_by(pull) -> list:
    """The conditions of CI-24 (and CI-29) this pull request does not meet."""
    base, unmet = pull["base"], []
    if pull["state"] != "open":
        unmet.append("it is not open")
    if pull["draft"]:
        unmet.append("it is a draft")
    if base["ref"] != base["repo"]["default_branch"]:
        unmet.append(f"its base is {base['ref']}, not the default branch")
    if (pull["head"]["repo"] or {}).get("full_name") != REPO:
        unmet.append("its head branch is in another repository (a fork)")
    changed = max((e["created_at"] for e in listed(f"/issues/{pull['number']}/events") if e["event"] in BASE_CHANGED),
                  default="")
    return unmet + files_unmet(pull) + reviews_unmet(pull, changed) + ci_unmet(pull, changed)


def merge(number, sha, token):
    """Merged with a merge commit, only while its head is `sha`; GitHub's refusal is logged, no failure."""
    try:
        ask(f"{API}/pulls/{number}/merge", token, {"merge_method": "merge", "sha": sha})
        print(f"#{number}: merged at {sha}")
    except urllib.error.HTTPError as e:
        if e.code not in (403, 404, 405, 409, 422):
            raise
        reason = json.loads(e.read() or b"{}").get("message")
        print(f"::warning::#{number}: left unmerged, GitHub refuses the merge ({e.code}): {json.dumps(reason)}")


def main() -> int:
    head, token = os.environ.get("HEAD_SHA"), os.environ.get("MERGE_TOKEN")
    numbers = [p["number"] for p in listed("/pulls?state=open") if not head or p["head"]["sha"] == head]
    print(f"open pull requests with the head {head or '(any)'}: {numbers or 'none'}")
    failed = False
    for number in numbers:
        try:
            pull = get(f"/pulls/{number}")
            unmet = unmet_by(pull)
            if unmet:
                print(f"#{number}: left unmerged:", *unmet, sep="\n  - ")
            elif token:
                merge(number, pull["head"]["sha"], token)
            else:
                print(f"#{number}: meets every condition at {pull['head']['sha']}")
                with open(os.environ["GITHUB_OUTPUT"], "a") as out:
                    out.write("ready=true\n")
        except (OSError, ValueError, LookupError, TypeError) as e:  # what GitHub did not answer, or not as expected
            failed = True
            print(f"::error::#{number}: left unmerged, not looked at to the end: {json.dumps(f'{type(e).__name__}: {e}')}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
