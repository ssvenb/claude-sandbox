"""The web UI in a real browser (the chat bars: pasted images and attached files sent with a message, and the background tasks' panel), on the dashboard of
web/tests/e2e/conftest.py (`board`)."""
import base64
import json

from support.browser import (
    new_session,
    opens_tab,
)

PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="  # one pixel
PASTE = """(el, data) => {
    const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0)), files = new DataTransfer();
    files.items.add(new File([bytes], 'shot.png', {type: 'image/png'}));
    el.dispatchEvent(new ClipboardEvent('paste', {clipboardData: files, bubbles: true, cancelable: true}));
}"""


def test_images_are_pasted_into_either_chat_bar_and_sent_with_the_message(board):
    board.focus(".starter textarea")
    board.eval_on_selector(".starter textarea", PASTE, PNG)
    board.eval_on_selector(".starter textarea", PASTE, PNG)
    board.wait_for_selector(".starter .shot >> nth=1")
    board.click(".starter .shot button[aria-label='Remove image']")  # one too many
    assert board.locator(".starter .shot img").count() == 1
    board.fill(".starter textarea", "what is this?")
    tab = opens_tab(board, lambda: board.click(".starter button[type=submit]"))
    assert board.locator(".starter .shot").count() == 0  # sent: the tray is empty again
    tab.wait_for_selector(".you:has-text('what is this?') .shots img")
    assert tab.get_attribute(".you img", "src") == "data:image/png;base64," + PNG
    tab.wait_for_selector(".say:has-text('Done with “what is this?”.')")

    tab.eval_on_selector("#input", PASTE, PNG)  # and one alone, in the session's own bar
    tab.wait_for_selector("#shots .shot img")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".you >> nth=1")
    assert tab.locator("#shots .shot").count() == 0 and tab.locator(".you >> nth=1").locator("img").count() == 1
    tab.wait_for_function("document.querySelectorAll('.turn').length === 2")
    picture = {"type": "image/png", "data": PNG}
    assert [json.loads(line) for line in board.commands.read_text().splitlines()] == [
        {"type": "prompt", "text": "what is this?", "images": [picture]}, {"type": "prompt", "text": "", "images": [picture]}]
    tab.reload()  # a page opened later shows them too
    tab.wait_for_selector(".you >> nth=1")
    assert tab.locator(".you img").count() == 2


def test_files_are_attached_in_the_chat_bar_and_sent_with_the_message(board):
    tab = opens_tab(board, lambda: new_session(board))
    tab.wait_for_selector("#input")
    with tab.expect_file_chooser() as chooser:
        tab.click("#attach")
    chooser.value.set_files([{"name": "notes.txt", "mimeType": "text/plain", "buffer": b"hi"},
                             {"name": "shot.png", "mimeType": "image/png", "buffer": base64.b64decode(PNG)}])
    tab.wait_for_selector("#shots .shot .file:text-is('notes.txt')")
    tab.wait_for_selector("#shots .shot img")
    tab.fill("#input", "read these")
    tab.keyboard.press("Enter")
    tab.wait_for_selector(".you:has-text('read these') .file:text-is('notes.txt')")
    assert tab.locator("#shots .shot").count() == 0 and tab.locator(".you img").count() == 1
    tab.wait_for_function("document.querySelectorAll('.turn').length === 1")
    assert json.loads(board.commands.read_text().splitlines()[-1]) == {
        "type": "prompt", "text": "read these", "images": [{"type": "image/png", "data": PNG}],
        "files": [{"name": "notes.txt", "data": "aGk="}]}


def test_what_runs_in_the_background_has_a_panel_of_its_own_where_each_task_can_be_stopped(board):
    tab = opens_tab(board, lambda: new_session(board))
    tab.wait_for_selector(".boot.ok")
    assert tab.is_hidden("#tasks")  # nothing in the background: no panel
    tab.fill("#input", "run it in the background")
    tab.keyboard.press("Enter")
    tab.wait_for_selector("#tasks summary:has-text('2 running')")
    tab.wait_for_selector("header .state.idle")  # the turn is over; they run on, apart from the conversation
    assert " ".join(tab.inner_text("#tasks summary").split()) == "Background npm run dev · Check the callers 2 running"
    assert tab.locator("#log #tasks").count() == 0 and tab.locator("#dock #tasks").count() == 1
    tab.click("#tasks summary")
    assert [" ".join(t.split()) for t in tab.locator("#tasks li").all_inner_texts()] == [
        "shell npm run dev", "agent Check the callers Reading src/app.py"]
    tab.reload()  # a page opened later has them too
    tab.wait_for_selector("#tasks summary:has-text('2 running')")
    tab.click("#tasks summary")
    tab.click("#tasks li:has-text('npm run dev') button[aria-label='Stop task']")
    tab.wait_for_selector("#tasks summary:has-text('1 running')")
    assert tab.locator("#tasks li").count() == 1 and tab.is_visible("#tasks li")  # still unfolded
    tab.click("#tasks li button[aria-label='Stop task']")
    tab.wait_for_selector("#tasks", state="hidden")
    sent = [json.loads(line) for line in board.commands.read_text().splitlines()]
    assert sent[1:] == [{"type": "task", "id": "bg1a"}, {"type": "task", "id": "bg1b"}]
