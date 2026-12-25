"""src/services/sandbox/container/chat-wire.mjs, the wire every chat bridge speaks, one function at a time under `node`."""
import json
import os
import shutil
import subprocess

import pytest
from support.harness import REPO

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

RS = "\x1e"
PNG = "iVBORw0KGgo="


def node(js, stdin="", **env):
    """Runs js with the library's exports in scope; (its events, the rest of its stdout)."""
    script = f"import {{ emit, clip, images, attach, commands, questions }} from " \
             f"{json.dumps(str(REPO / 'src/services/sandbox/container/chat-wire.mjs'))};\n{js}"
    done = subprocess.run(["node", "--input-type=module", "-e", script], input=stdin, capture_output=True,
                          text=True, timeout=30, env={"PATH": os.environ["PATH"], **env})
    assert done.returncode == 0, done.stderr
    lines = done.stdout.split("\n")[:-1]  # not splitlines(): RS is a line boundary to it
    return [json.loads(line[1:]) for line in lines if line.startswith(RS)], [line for line in lines if not line.startswith(RS)]


def value(js, **env):
    """What the expression js comes to, as JSON."""
    return node(f"console.log(JSON.stringify(await ({js})));", **env)[1][0]


def test_a_line_that_came_damaged_is_not_taken_though_it_can_be_read():
    """SBX-44: a big prompt goes through the container's input in pieces, and one that came twice, not at all or in another's place in the middle of a text leaves JSON that can be read: it is told by its digest, and asked for again. The lines are
    the service's own (sessions.line_of)."""
    from services.sandbox.host.sessions import line_of
    text = "".join(f"{i:05}" for i in range(4000))
    line = line_of({"type": "prompt", "text": text, "n": 1}).decode()
    a, b, c, d = line[:5000], line[5000:9000], line[9000:13000], line[13000:]
    damaged = [a + b + b + c + d, a + c + d, a + c + b + d]
    assert all(json.loads(one)["n"] == 1 and json.loads(one)["text"] != text for one in damaged)
    events, out = node("await commands(c => console.log(c.n, c.text));", stdin="".join(damaged) + line)
    assert out == [f"1 {text}"] and [e["n"] for e in events] == [0, 0, 0, 1]


def test_an_event_is_one_line_of_json_led_by_a_record_separator():
    done = subprocess.run(["node", "--input-type=module", "-e",
                           f"import {{ emit }} from {json.dumps(str(REPO / 'src/services/sandbox/container/chat-wire.mjs'))};"
                           "emit({type: 'status', state: 'idle'})"], capture_output=True, text=True, timeout=30)
    assert done.stdout == RS + '{"type":"status","state":"idle"}\n'


@pytest.mark.parametrize("text, out", [
    ("'short'", "short"), ("null", ""), ("12", "12"),
    ("'a'.repeat(10) + 'b'.repeat(10)", "aaaa\n… 12 characters left out …\nbbbb"),
])
def test_long_tool_output_keeps_its_head_and_its_tail(text, out):
    assert json.loads(value(f"clip({text}, 8)")) == out


def test_only_pictures_of_a_known_type_in_base64_are_taken_from_a_prompt():
    command = {"images": [{"type": "image/png", "data": PNG, "extra": 1}, {"type": "image/jpeg", "data": PNG},
                          {"type": "image/svg+xml", "data": PNG}, {"type": "text/html", "data": "PGI+"},
                          {"type": "image/png", "data": "<b>"}, {"type": "image/png"}, None]}
    assert json.loads(value(f"images({json.dumps(command)})")) == [
        {"type": "image/png", "data": PNG}, {"type": "image/jpeg", "data": PNG}]
    assert json.loads(value("images({images: 'no'})")) == []


def test_attached_files_are_saved_under_their_last_name_and_listed_after_the_text(tmp_path):
    files = [{"name": "../../notes.txt", "data": "aGk="}, {"name": "a\\b\\notes.txt", "data": ""},
             {"name": "..", "data": ""}, {"name": "bad", "data": "<b>"}, {"name": 7, "data": ""}]
    said = json.loads(value(f"attach({{text: 'read it', files: {json.dumps(files)}}})", TMPDIR=str(tmp_path)))
    [folder] = tmp_path.glob("uploads-*")
    assert said == f"read it\n\nAttached files:\n- {folder}/1-notes.txt\n- {folder}/2-notes.txt\n- {folder}/3-file-3"
    assert sorted(p.name for p in folder.iterdir()) == ["1-notes.txt", "2-notes.txt", "3-file-3"]  # nothing lands elsewhere
    assert (folder / "1-notes.txt").read_text() == "hi"
    assert json.loads(value("attach({text: ' ', files: [{name: 'x', data: ''}]})", TMPDIR=str(tmp_path))).startswith(" Attached files:\n")
    assert json.loads(value("attach({text: 'plain'})")) == "plain"


def test_commands_are_each_json_line_of_stdin_until_it_closes():
    events, out = node("await commands(c => { if (c.boom) throw new Error('it broke'); console.log(c.n); });"
                       "await new Promise(r => setTimeout(r, 50)); console.log('closed');",
                       stdin='{"n": 1}\nnot json\n"a string"\nnull\n{"boom": true}\n{"n": 2}\n')
    assert out == ["1", "2", "closed"]  # what is no command object is ignored
    assert events == [{"type": "got", "n": 1}, {"type": "got", "n": 2}, {"type": "notice", "level": "error", "text": "it broke"}]


def test_a_question_waits_for_its_answer_and_is_settled_once():
    events, out = node("""
const q = questions();
const first = q.ask([{question: 'A?'}]), second = q.ask([{question: 'B?'}]);
q.answer({id: 'q1', answers: {'A?': 'yes'}});
q.answer({id: 'q1', answers: {'A?': 'again'}});   // settled already: nothing
q.answer({id: 'q9', answers: {}});                // no such question
q.answer({id: 'q2', cancel: true});
console.log(JSON.stringify([await first, await second]));
const bare = q.ask([]); q.answer({id: 'q3'});
const dropped = q.ask([]), stopped = new AbortController(), aborted = q.ask([], stopped.signal);
stopped.abort(); q.drop();
console.log(JSON.stringify([await bare, await dropped, await aborted]));
""")
    assert out == ['[{"A?":"yes"},null]', '[{},null,null]']
    assert events[:4] == [{"type": "ask", "id": "q1", "questions": [{"question": "A?"}]}, {"type": "status", "state": "question"},
                          {"type": "ask", "id": "q2", "questions": [{"question": "B?"}]}, {"type": "status", "state": "question"}]
    settled = [e["id"] for e in events if e["type"] == "asked"]
    assert settled == ["q1", "q2", "q3", "q5", "q4"]  # each once: the aborted one before the rest were dropped
    assert events.count({"type": "status", "state": "working"}) == 5
