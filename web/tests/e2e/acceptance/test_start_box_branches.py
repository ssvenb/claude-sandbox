"""Acceptance: REQUIREMENTS.md › Web UI › Dashboard, why the start box lists no branches (WEB-329, WEB-152);
in a real browser, on the dashboard of web/tests/e2e/conftest.py (`board`: project proj, its view the
polling service's with the stand-in polling job, web.json)."""
import json
import urllib.request

import pytest
from acceptance.services import until
from support.browser import tool
from support.poll import write_whole

REASON = "GitHub answered HTTP 502: Server Error"
OTHER = "the issues are out of reach"
NO_PLUGIN = "no plugin of the project lists its branches"

# The stand-in polling job (tests/stubs/poll_job.py, here as web_job.py) with more sources of one plugin, each
# called every second: sources.json beside it, {"plugin": …, "answers": {source: {"ok": …} or {"error": …}}}.
JOB = '''#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
web = [sys.executable, "-I", str(HERE / "web_job.py"), *sys.argv[1:]]
more = lambda: json.loads((HERE / "sources.json").read_text())
if sys.argv[1] == "worker" and sys.argv[4] in more()["answers"]:
    print(json.dumps({"ready": True}), flush=True)
    for _ in sys.stdin:
        print(json.dumps(more()["answers"][sys.argv[4]]), flush=True)
elif sys.argv[1] == "catalog":
    said = json.loads(subprocess.run(web, capture_output=True, text=True, check=True).stdout)
    said["ok"]["sources"] += [{"plugin": more()["plugin"], "name": n, "seconds": 1, "timeout": 10} for n in more()["answers"]]
    print(json.dumps(said))
else:
    os.execv(web[0], web)
'''


@pytest.fixture
def sources(board):
    """sources(plugin, **answers): `plugin` has these sources too, each answering so from now on; waits until
    the project's view has a note of each failure (POLL-12)."""
    home = board.web_json.parent

    def answer(plugin, **answers):
        write_whole(home / "sources.json", json.dumps({"plugin": plugin, "answers": answers}))
        if not (home / "web_job.py").exists():
            tool(home / "web_job.py", (home / "poll_job.py").read_text())
            tool(home / "poll_job.py", JOB)
            write_whole(board.web_json, board.web_json.read_text())  # its catalog made again (POLL-05)
        errors = [a["error"] for a in answers.values() if "error" in a]

        def noted():
            notes = json.load(urllib.request.urlopen(f"{board.base}/api/projects/proj"))["notes"]
            return all(any(e in n for n in notes) for e in errors)
        assert until(noted, 30, 0.2), f"the view has no note of each of {errors}"
    return answer


def why(board):
    """What the open Branch pick says of why it lists no branches, "" where it says nothing."""
    return " ".join(board.eval_on_selector_all(".starter .choices [role=status]", "ns => ns.map(n => n.textContent)"))


def offered(board):
    return board.eval_on_selector_all(".starter .choices [role=option] .name", "ns => ns.map(n => n.textContent)")


@pytest.mark.parametrize("plugin", ["a-plugin", "another-plugin"])
def test_WEB_329_WEB_152_the_start_box_gives_the_failed_branches_sources_reason(board, sources, plugin):
    """WEB-329, WEB-152: no source lists branches; the first call of `plugin`'s source `branches` failed, and
    so did its source `issues`: the start box gives the reason of `branches`, not that of `issues` nor that no
    plugin lists the project's branches, and still offers New branch."""
    sources(plugin, issues={"error": OTHER}, branches={"error": REASON})
    board.click(".starter .pick[aria-label='Branch']")
    until(lambda: REASON in why(board), 15, 0.2)
    said = why(board)
    assert REASON in said, f"WEB-329: the start box does not give the failed source's reason: {said!r}"
    assert NO_PLUGIN not in said and OTHER not in said, said
    assert "New branch" in offered(board)


def test_WEB_329_where_the_view_keeps_the_branches_the_start_box_lists_them_without_a_reason(board, sources):
    """WEB-329 (control, POLL-12): the source `branches` answered, then fails: the view still lists its
    branches, so the start box offers them and gives no reason."""
    sources("a-plugin", branches={"ok": {"branches": [{"branch": "feat/kept", "date": "2026-12-01T00:00:00Z"}]}})
    board.click(".starter .pick[aria-label='Branch']")
    board.wait_for_selector(".starter .choices [role=option] .name:text-is('feat/kept')")
    sources("a-plugin", branches={"error": REASON})
    board.reload()  # the view as it is now, the failure in it
    board.click(".starter .pick[aria-label='Branch']")
    board.wait_for_selector(".starter .choices [role=option] .name:text-is('feat/kept')")
    assert why(board) == "", why(board)
