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

REPO = os.environ["GITHUB_REPOSITORY"]
API = f"{os.environ.get('GITHUB_API_URL', 'https://api.github.com')}/repos/{REPO}"
REVIEWER = "agent-sandbox-reviewer-app[bot]"  # as GitHub names the App's reviews; no user's login holds a [
TESTS = ".github/workflows/tests.yml"
OWN = ".github/workflows/auto-merge"  # this workflow, and the one a review starts
FILES_CAP = 3000  # GitHub lists no more of a pull request's files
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
    """CI-25: the complete list of its files, each of its paths under plugins/."""
    files = listed(f"/pulls/{pull['number']}/files")
    unmet = []
    if not files:
        unmet.append("it changes no file")
    if len(files) != pull["changed_files"] or len(files) >= FILES_CAP:
        unmet.append(f"the list of its files is not complete ({len(files)} of {pull['changed_files']})")
    paths = [p for f in files for p in (f["filename"], f.get("previous_filename")) if p]
    outside = [p for p in paths if not p.startswith("plugins/")]
    if outside:
        unmet.append(f"it changes {len(outside)} path(s) outside plugins/: {json.dumps(outside[:5])}")
    return unmet


def reviews_unmet(pull) -> list:
    """CI-28, and CI-24's requested changes: each author's latest review that approves or requests changes,
    a dismissed one (GitHub no longer says which it was) neither."""
    latest = {}
    for review in sorted((r for r in listed(f"/pulls/{pull['number']}/reviews")
                          if r["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")),
                         key=lambda r: (r["submitted_at"], r["id"])):
        latest[(review["user"] or {}).get("login")] = review

    def counts(login, review):
        if review["state"] != "APPROVED" or review["commit_id"] != pull["head"]["sha"] or not review["user"]:
            return False
        if review["user"]["type"] == "Bot":
            return login == REVIEWER
        return review["user"]["type"] == "User" and \
            get(f"/collaborators/{login}/permission")["permission"] in ("admin", "write")
    unmet = [f"{login} requests changes" for login, r in latest.items() if r["state"] == "CHANGES_REQUESTED"]
    if not any(counts(login, r) for login, r in latest.items()):
        unmet.append(f"its head commit has no approval by {REVIEWER} or a person with write access")
    return unmet


def ci_unmet(pull) -> list:
    """CI-26: the pull request's own tests have run, and every run, check and commit status on its head
    commit has finished, the latest of each passed, the auto-merge's own left out."""
    sha = pull["head"]["sha"]
    try:
        runs = sorted(listed(f"/actions/runs?head_sha={sha}", "workflow_runs"), key=lambda r: r["id"])
        checks = sorted(listed(f"/commits/{sha}/check-runs", "check_runs"), key=lambda c: c["id"])
        statuses = listed(f"/commits/{sha}/status", "statuses")
    except Incomplete as e:
        return [str(e)]
    own = {r["check_suite_id"] for r in runs if r["path"].startswith(OWN)}
    runs = [r for r in runs if r["check_suite_id"] not in own]
    unmet = []
    # tests.yml's run-name: this pull request, into this base, no draft (that ran none, or other, tests).
    title = f"#{pull['number']} into {pull['base']['ref']}: "
    tests = [r for r in runs if r["path"] == TESTS and r["event"] == "pull_request" and r["display_title"].startswith(title)]
    if not tests or tests[-1]["conclusion"] != "success":
        unmet.append(f"the tests of a pull request into {pull['base']['ref']} that is no draft have not passed on {sha}")
    # A run counts beside its checks: between two of its jobs every check there is may have finished, and
    # one that fails to start has none.
    workflow = {r["check_suite_id"]: (r["path"], r["event"]) for r in runs}
    latest = {(r["path"], r["event"]): (r["path"], r) for r in runs}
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
    return unmet + files_unmet(pull) + reviews_unmet(pull) + ci_unmet(pull)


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
