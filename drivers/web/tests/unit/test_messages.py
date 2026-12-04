"""drivers/web/domain/messages.py: pictures and files checked, tool calls labelled, streamed events folded."""
import pytest
from domain import messages
from support.web import PNG


def test_a_prompt_without_pictures_or_files_has_none():
    assert messages.pictures(None) == [] and messages.uploads(None) == []


def test_a_picture_is_kept_as_its_type_and_data_only():
    assert messages.pictures([{"type": "image/png", "data": PNG, "name": "x"}]) == [{"type": "image/png", "data": PNG}]


@pytest.mark.parametrize("images, error", [
    ("x", "up to 8 images"),
    ([{"type": "image/png", "data": PNG}] * 9, "up to 8 images"),
    (["x"], "PNG, JPEG, GIF or WebP"),
    ([{"type": "image/svg+xml", "data": PNG}], "PNG, JPEG, GIF or WebP"),
    ([{"type": "image/png", "data": 1}], "PNG, JPEG, GIF or WebP"),
    ([{"type": "image/png", "data": "A" * (7 << 20)}], "at most 5 MB"),
    ([{"type": "image/png", "data": "not base64!"}], "base64"),
])
def test_a_picture_that_is_not_one_the_model_takes_is_refused(images, error):
    with pytest.raises(ValueError, match=error):
        messages.pictures(images)


def test_a_file_is_kept_as_its_name_and_data_only():
    assert messages.uploads([{"name": "a.txt", "data": "aGk=", "x": 1}]) == [{"name": "a.txt", "data": "aGk="}]


@pytest.mark.parametrize("files, error", [
    ({}, "up to 8 files"),
    ([{"name": "a", "data": "aGk="}] * 9, "up to 8 files"),
    ([{"name": "a"}], "its name and its data"),
    ([{"name": 1, "data": "aGk="}], "its name and its data"),
    *[([{"name": name, "data": "aGk="}], "plain name") for name in (" ", "a/b", "a\\b", "a\0", ".", "..")],
    ([{"name": "a", "data": "A" * (14 << 20)}], "at most 10 MB"),
    ([{"name": "a", "data": "%%"}], "base64"),
])
def test_a_file_without_a_plain_name_or_base64_bytes_is_refused(files, error):
    with pytest.raises(ValueError, match=error):
        messages.uploads(files)


@pytest.mark.parametrize("given, label", [
    ({"command": "ls -l\nrm x", "description": " "}, "Bash: ls -l"),
    ({"description": "List files", "command": "ls"}, "Bash: List files"),
    ({"file_path": "/a/b"}, "Bash: /a/b"),
    ({"url": "https://x"}, "Bash: https://x"),
    ({"other": "x"}, "Bash"),
    ("not a dict", "Bash"),
    ({"command": "x" * 300}, ("Bash: " + "x" * 300)[:160]),
])
def test_a_tool_call_is_labelled_by_what_it_runs_reads_or_looks_for(given, label):
    assert messages.tool_label("Bash", given) == label


def test_streamed_text_is_folded_into_its_block():
    events, blocks = [], {}
    first = messages.fold({"type": "delta", "id": "b", "text": "Hel"}, events, blocks, {})
    assert messages.fold({"type": "delta", "id": "b", "text": "lo"}, events, blocks, {}) is first
    assert events == [{"type": "text", "id": "b", "text": "Hello"}]
    messages.fold({"type": "text", "id": "b", "text": "Hi"}, events, blocks, {})
    assert events == [{"type": "text", "id": "b", "text": "Hi"}]


def test_a_tool_calls_input_and_result_are_folded_into_the_call():
    events, tools = [], {}
    call = messages.fold({"type": "tool", "id": "t", "name": "Bash"}, events, {}, tools)
    messages.fold({"type": "tool", "id": "t", "input": {"command": "ls"}}, events, {}, tools)
    assert messages.fold({"type": "tool_result", "id": "t", "output": "a", "partial": True}, events, {}, tools) is call
    assert events == [{"type": "tool", "id": "t", "name": "Bash", "input": {"command": "ls"}, "output": "a", "error": False, "done": False}]
    messages.fold({"type": "tool_result", "id": "t", "error": 1}, events, {}, tools)
    assert (call["output"], call["error"], call["done"]) == ("", True, True)


def test_a_result_without_its_call_is_dropped():
    events = []
    assert messages.fold({"type": "tool_result", "id": "x", "output": "a"}, events, {}, {}) is None
    assert events == []
