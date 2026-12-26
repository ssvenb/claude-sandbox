"""Acceptance: the settings form's `hostTokens` entry (a group's tokens without a role) notes that its
allowed and denied files have no effect without a role (TOK-64), in a real browser."""
import json
import re

NOTE = re.compile(r"no effect[^.]*without a role|without a role[^.]*no effect", re.I | re.S)
ENTRY = "plugins.token-auth.hostTokens.0"


def open_group_tokens(board, permissions):
    home = board.project.parent / ".config/claude-sandbox"
    (home / "auth.json").write_text(json.dumps({"coder": {"type": "github-app", "appId": "1"}}))
    (home / "auth.json").chmod(0o600)
    (home / "groups").mkdir(exist_ok=True)
    (home / "groups/work.json").write_text(json.dumps({"plugins": {"token-auth": {"hostTokens": [
        {"kind": "github-app", "auth": "coder", "permissions": permissions}]}}}))
    board.click("button[aria-label='Projects']")
    board.click("button[aria-label='Settings of group work']")
    board.wait_for_selector("dialog[open] form h2:text-is('work')")
    board.click("dialog[open] [data-nav='plugin-token-auth']")
    board.wait_for_selector("[data-card='plugin-token-auth'] .item", state="attached")
    toggle = board.query_selector("[data-card='plugin-token-auth'] .item .head .toggle")
    if toggle:
        toggle.click()


def test_TOK_64_the_host_tokens_allowed_and_denied_files_note_they_have_no_effect_without_a_role(board):
    """TOK-64: while the form shows a hostTokens entry's allowed or denied files (contents: write,
    TOK-51, TOK-62), it notes with them that they have no effect without a role."""
    open_group_tokens(board, {"contents": "write"})
    card = "dialog[open] [data-card='plugin-token-auth']"
    for label in ("Allowed files", "Denied files"):
        try:
            board.wait_for_selector(f"{card} label:text-is('{label}')", timeout=10_000)
        except Exception:
            raise AssertionError(f"the form shows no {label!r} of the group's hostTokens entry: "
                                 f"{board.inner_text(card)!r}") from None
    shown = board.inner_text(card)
    assert NOTE.search(shown), f"no note that the allowed/denied files have no effect without a role: {shown!r}"
