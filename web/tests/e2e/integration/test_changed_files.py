"""The web UI in a real browser (the files a run's checkout changed and their diffs), on the dashboard of
web/tests/e2e/conftest.py (`board`)."""
import subprocess


def test_the_files_a_runs_checkout_changed_are_beside_its_chat_or_behind_a_header_button(board):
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
    # Narrower: a button in the header, its count on it, that opens the list over the chat.
    tab.set_viewport_size({"width": 400, "height": 800})
    assert tab.is_hidden("#changes")
    assert tab.inner_text("header .files") == "4"
    tab.click("header .files")
    tab.wait_for_selector("#changes .file:has-text('app.py')")
    tab.keyboard.press("Escape")
    tab.wait_for_selector("#changes", state="hidden")
    # The list follows the checkout.
    (board.checkout / "web/src/New.tsx").unlink()
    tab.wait_for_function("document.querySelector('header .files')?.innerText === '3'")


def test_a_changed_files_diff_shows_over_the_chat_side_by_side_or_in_one_column(board):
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
    tab.click("#changes .file:has-text('app.py')")
    # On a desk: over the chat, old and new lines side by side.
    tab.wait_for_selector("#diff table.split")
    cells = lambda: [[c.strip() for c in r.split("\t")] for r in tab.locator("#diff tr").all_inner_texts()]  # noqa: E731
    assert cells() == [["@@ -1,2 +1,3 @@"], ["1", "a", "1", "a"], ["2", "b", "2", "c"], ["", "", "3", "d"]]
    assert tab.is_hidden("#scroll") and tab.is_visible("#changes")
    (board.checkout / "app.py").write_text("changed again\n")  # the diff stays the file as it was when clicked
    tab.wait_for_timeout(3500)
    assert cells()[1] == ["1", "a", "1", "a"]
    tab.click("button[aria-label='Close the diff']")
    tab.wait_for_selector("#diff", state="detached")
    assert tab.is_visible("#scroll")
    # Narrower: from the header's list, one column, the removed line above the added ones.
    tab.set_viewport_size({"width": 400, "height": 800})
    tab.click("header .files")
    tab.click("#changes .file:has-text('app.py')")
    tab.wait_for_selector("#diff table.unified")
    assert tab.is_hidden("#changes")  # the list made way for it
    assert [c[-1] for c in cells()] == ["@@ -1,2 +1 @@", "a", "b", "changed again"]  # asked afresh: the file as it is now
