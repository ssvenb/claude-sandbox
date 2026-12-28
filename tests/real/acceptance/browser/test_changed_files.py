"""Acceptance: a session's changed files, git-workspace's panel, beside the chat, their tree and their diffs, and the side chats' panel (REQUIREMENTS.md › Web UI › Changed files, › Layout and
appearance), in a real browser on the dashboard (`board`). In tabs of their own: test_web_tabs.py."""
import subprocess

from support.browser import opens_tab


def chat(board, s, width=1400, context=None):
    """Session `s`'s page in a tab of its own, `width` px wide."""
    tab = (context or board.context).new_page()
    tab.set_viewport_size({"width": width, "height": 800})
    tab.goto(f"{board.base}/chat#{s['id']}")
    tab.wait_for_selector("#input")
    return tab


def git(checkout, *a):
    subprocess.run(["git", "-C", checkout, "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)


def test_WEB_126_WEB_192_the_changed_files_are_a_tree_with_status_counts_and_path_on_hover(board):
    """WEB-126: while the run's container runs, the files it changed since its base, committed or not,
    untracked ones too. WEB-192: a tree of folders, each file by its name with its full path on hover,
    its status A/M/D and +n/−n where above 0."""
    git(board.checkout, "init", "-q", "-b", "main")
    (board.checkout / "app.py").write_text("a\nb\n")
    (board.checkout / "gone.py").write_text("x\n")
    git(board.checkout, "add", ".")
    git(board.checkout, "commit", "-qm", "base")
    (board.checkout / "app.py").write_text("a\nc\nd\n")
    (board.checkout / "gone.py").unlink()
    (board.checkout / "web/src").mkdir(parents=True)
    (board.checkout / "web/src/New.tsx").write_text("x\n")  # untracked
    s = board.resume()
    tab = chat(board, s)
    tab.wait_for_selector("#changes .file:has-text('app.py')")
    tab.click("#changes summary:has-text('web')")
    if tab.is_hidden("#changes .file:has-text('New.tsx')"):
        tab.click("#changes summary:has-text('src')")
    rows = {" ".join(t.split()) for t in tab.locator("#changes .file:visible").all_inner_texts()}
    assert rows == {"M app.py +2 −1", "D gone.py −1", "A New.tsx +1"}, rows
    assert tab.get_attribute("#changes .file:has-text('New.tsx')", "title") == "web/src/New.tsx" or \
        tab.locator("#changes .file:has-text('New.tsx') [title='web/src/New.tsx']").count() == 1


def test_WEB_199_WEB_200_the_diff_is_side_by_side_from_1200_px_and_one_column_below(board):
    """WEB-199: at 1200 px wide the diff shows old and new side by side. WEB-200: at 1199 px one
    column, the removed lines above the added ones. The diff is in a tab of its own (WEB-195), whose
    window is resized (WEB-197, the diff's close button over the chat, is gone)."""
    git(board.checkout, "init", "-q", "-b", "main")
    (board.checkout / "app.py").write_text("a\nb\n")
    git(board.checkout, "add", ".")
    git(board.checkout, "commit", "-qm", "base")
    (board.checkout / "app.py").write_text("a\nc\n")
    s = board.resume()
    tab = chat(board, s, width=1200)
    tab.wait_for_selector("#changes .file:has-text('app.py')")
    diff = opens_tab(tab, lambda: tab.click("#changes .file:has-text('app.py')"))
    diff.set_viewport_size({"width": 1200, "height": 800})
    diff.wait_for_selector("table.split")
    diff.set_viewport_size({"width": 1199, "height": 800})
    diff.wait_for_selector("table.unified")
    lines = [r.split("\t")[-1].strip() for r in diff.locator("table.unified tr").all_inner_texts()]
    assert lines.index("b") < lines.index("c")


def test_WEB_93_WEB_97_WEB_89_panels_beside_the_chat_from_1200_px_in_tabs_of_their_own_below(board):
    """WEB-93: at 1200 px wide, the changed files and the side chats (WEB-89: the stand-in's bridge,
    claude's, takes them) are panels either side of the chat. WEB-97, WEB-89: at 1199 px, each opens
    in a browser tab of its own from its button in the header (/panel#<id>/left, /panel#<id>/right),
    not over the chat."""
    subprocess.run(["git", "-C", board.checkout, "init", "-q", "-b", "main"], check=True)
    (board.checkout / "app.py").write_text("a\n")
    s = board.resume()
    tab = chat(board, s, width=1200)
    tab.wait_for_selector("#changes .file:has-text('app.py')")
    tab.wait_for_selector("#sidechat .say:has-text('An earlier side answer.')")
    ends = lambda sel: tab.eval_on_selector(sel, "e => { const r = e.getBoundingClientRect(); return [r.left, r.right]; }")  # noqa: E731
    assert ends("#changes")[1] <= ends("#scroll")[0] and ends("#scroll")[1] <= ends("#sidechat")[0]
    tab.set_viewport_size({"width": 1199, "height": 800})
    tab.wait_for_selector("#sidechat", state="hidden")
    assert tab.is_hidden("#changes")
    with tab.context.expect_page(timeout=10_000) as opened:
        tab.click("header button[aria-label='Side chats']")
    side = opened.value
    side.wait_for_selector("text=An earlier side answer.")
    assert side.url == f"{board.base}/panel#{s['id']}/right", side.url
    assert tab.is_hidden("#sidechat")
    with tab.context.expect_page(timeout=10_000) as opened:
        tab.click("header .files")
    files = opened.value
    files.wait_for_selector(".file:has-text('app.py')")
    assert files.url == f"{board.base}/panel#{s['id']}/left", files.url
    assert tab.is_hidden("#changes")


def test_WEB_95_WEB_273_a_panel_is_put_away_from_its_edge_and_brought_back_from_the_header(board):
    """WEB-95: the tab on a panel's edge puts it away, and so does Enter on its focused edge. WEB-273:
    while away, the chat's header has a button that brings it back."""
    subprocess.run(["git", "-C", board.checkout, "init", "-q", "-b", "main"], check=True)
    (board.checkout / "app.py").write_text("a\n")
    s = board.resume()
    tab = chat(board, s, width=1400)
    tab.wait_for_selector("#changes .file:has-text('app.py')")
    assert tab.is_hidden("header button[aria-label='Show side chats']")
    tab.click("#pane-right button[aria-label='Hide side chats']")
    tab.wait_for_selector("#sidechat", state="hidden")
    tab.click("header button[aria-label='Show side chats']")
    tab.wait_for_selector("#sidechat", state="visible")
    tab.locator("#pane-left [role=separator]").press("Enter")
    tab.wait_for_selector("#changes", state="hidden")
    tab.click("header button[aria-label='Show changed files']")
    tab.wait_for_selector("#changes .file:has-text('app.py')")
