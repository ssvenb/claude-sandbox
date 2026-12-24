"""The web UI in a real browser (the files a run's checkout changed and their diffs), on the dashboard of
web/tests/e2e/conftest.py (`board`)."""
import subprocess


def test_the_files_a_runs_checkout_changed_are_beside_its_chat_or_in_a_tab_of_their_own(board):
    git = lambda *a: subprocess.run(["git", "-C", board.checkout, "-c", "user.name=t", "-c", "user.email=t@t", *a],  # noqa: E731
                                    check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    (board.checkout / "app.py").write_text("a\nb\n")
    git("add", ".")
    git("commit", "-qm", "base")
    (board.checkout / "app.py").write_text("a\nc\nd\n")
    (board.checkout / "web/src").mkdir(parents=True)
    (board.checkout / "web/src/New.tsx").write_text("x\n")
    (board.checkout / "web/lib").mkdir(parents=True)
    (board.checkout / "web/lib/util.ts").write_text("1\n2\n")
    (board.checkout / "docs/guide").mkdir(parents=True)
    (board.checkout / "docs/guide/intro.md").write_text("hi\n")
    s = board.resume()
    tab = board.context.new_page()
    tab.set_viewport_size({"width": 1400, "height": 800})
    tab.goto(f"{board.base}/chat#{s['id']}")
    # On a desk: a column of its own left of the chat, the button not needed.
    tab.wait_for_selector("#changes .file:has-text('app.py')")
    # A tree of folders, each with the lines changed below it; a folder holding only a folder is one line with it.
    rows = lambda: [" ".join(t.split()) for t in tab.locator("#changes .file:visible, #changes summary:visible").all_inner_texts()]  # noqa: E731
    assert rows() == ["docs/guide +1", "web +3", "M app.py +2 −1"]  # folders start closed
    assert " ".join(tab.inner_text("#changes .head").split()) == "Changed files +6 −1"
    for name in ["docs/guide", "web", "lib", "src"]:  # a click opens one
        tab.click(f"#changes summary:has-text('{name}')")
    assert rows() == ["docs/guide +1", "A intro.md +1", "web +3", "lib +2", "A util.ts +2", "src +1", "A New.tsx +1", "M app.py +2 −1"]
    tab.click("#changes summary:has-text('web')")  # closed again: its folders and files go, its own line stays
    assert tab.is_hidden("#changes .file:has-text('util.ts')") and tab.is_visible("#changes summary:has-text('web')")
    assert tab.eval_on_selector("#changes", "e => e.getBoundingClientRect().right") < tab.eval_on_selector("#scroll", "e => e.getBoundingClientRect().left") + 1
    assert tab.is_hidden("header .files")
    # Narrower: a button in the header, its count on it, that opens the list in a tab of its own.
    tab.set_viewport_size({"width": 400, "height": 800})
    assert tab.is_hidden("#changes")
    assert tab.inner_text("header .files") == "4"
    with tab.context.expect_page() as opened:
        tab.click("header .files")
    panel = opened.value
    panel.wait_for_selector("#changes .file:has-text('app.py')")
    assert panel.url == f"{board.base}/panel#{s['id']}/left"
    assert tab.is_hidden("#changes")
    # The list follows the checkout.
    (board.checkout / "web/src/New.tsx").unlink()
    tab.wait_for_function("document.querySelector('header .files')?.innerText === '3'")


def test_a_changed_files_diff_opens_in_a_tab_of_its_own_side_by_side_or_in_one_column(board):
    git = lambda *a: subprocess.run(["git", "-C", board.checkout, "-c", "user.name=t", "-c", "user.email=t@t", *a],  # noqa: E731
                                    check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    (board.checkout / "app.py").write_text("a\nb\n")
    git("add", ".")
    git("commit", "-qm", "base")
    (board.checkout / "app.py").write_text("a\nc\nd\n")
    s = board.resume()
    tab = board.context.new_page()
    tab.set_viewport_size({"width": 1400, "height": 800})
    tab.goto(f"{board.base}/chat#{s['id']}")
    with tab.context.expect_page() as opened:
        tab.click("#changes .file:has-text('app.py')")
    diff = opened.value
    diff.set_viewport_size({"width": 1400, "height": 800})
    # In a tab of its own, the chat's left as it was: old and new lines side by side on a desk.
    diff.wait_for_selector("#diff table.split")
    cells = lambda: [[c.strip() for c in r.split("\t")] for r in diff.locator("#diff tr").all_inner_texts()]  # noqa: E731
    assert cells() == [["@@ -1,2 +1,3 @@"], ["1", "a", "1", "a"], ["2", "b", "2", "c"], ["", "", "3", "d"]]
    assert tab.is_visible("#scroll") and tab.is_visible("#changes") and tab.locator("#diff").count() == 0
    (board.checkout / "app.py").write_text("changed again\n")  # the diff stays the file as it was when clicked
    diff.wait_for_timeout(3500)
    assert cells()[1] == ["1", "a", "1", "a"]
    # Narrower: one column, the removed line above the added ones; clicked again, the same tab drawn
    # anew, the file as it is now.
    diff.set_viewport_size({"width": 400, "height": 800})
    tab.click("#changes .file:has-text('app.py')")
    diff.wait_for_function("() => document.body?.innerText.includes('changed again')")  # a function: /page's policy allows no eval
    diff.wait_for_selector("#diff table.unified")
    assert [c[-1] for c in cells()] == ["@@ -1,2 +1 @@", "a", "b", "changed again"]
    assert len(board.context.pages) == 3  # the dashboard, the chat and the diff: no second diff tab
