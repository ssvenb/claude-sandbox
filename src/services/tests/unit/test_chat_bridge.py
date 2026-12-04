"""src/services/agent/container/chat-bridge.mjs, what every chat bridge shares, one function at a time under `node`."""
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
    script = f"import {{ emit, clip, images, attach, sdk, commands, executable, questions }} from " \
             f"{json.dumps(str(REPO / 'src/services/agent/container/chat-bridge.mjs'))};\n{js}"
    done = subprocess.run(["node", "--input-type=module", "-e", script], input=stdin, capture_output=True,
                          text=True, timeout=30, env={"PATH": os.environ["PATH"], **env})
    assert done.returncode == 0, done.stderr
    lines = done.stdout.split("\n")[:-1]  # not splitlines(): RS is a line boundary to it
    return [json.loads(line[1:]) for line in lines if line.startswith(RS)], [line for line in lines if not line.startswith(RS)]


def value(js, **env):
    """What the expression js comes to, as JSON."""
    return node(f"console.log(JSON.stringify(await ({js})));", **env)[1][0]


def test_an_event_is_one_line_of_json_led_by_a_record_separator():
    done = subprocess.run(["node", "--input-type=module", "-e",
                           f"import {{ emit }} from {json.dumps(str(REPO / 'src/services/agent/container/chat-bridge.mjs'))};"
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


def test_the_sdk_is_imported_from_where_the_agents_install_put_it():
    assert value("(await sdk('@github/copilot-sdk')).RuntimeConnection.forStdio({path: 'p'})",
                 AGENT_SDK_DIR=str(REPO / "tests/stubs/sdk")) == '{"kind":"stdio","path":"p"}'


@pytest.mark.parametrize("cmd, kind", [(None, "given"), ("  ", "given"), ("/bin/agent", "itself"), ("wrap --x /bin/agent", "wrapper")])
def test_a_launch_command_with_arguments_becomes_one_executable(tmp_path, cmd, kind):
    env = {"TMPDIR": str(tmp_path)} | ({"AGENT_LAUNCH_CMD": cmd} if cmd is not None else {})
    path = json.loads(value("executable('claude', '/usr/bin/claude')", **env))
    if kind == "given":
        assert path == "/usr/bin/claude"
    elif kind == "itself":
        assert path == "/bin/agent"
    else:
        script = tmp_path.joinpath(path).resolve()
        assert script.read_text() == '#!/bin/sh\nexec wrap --x /bin/agent "$@"\n'
        assert oct(script.stat().st_mode & 0o777) == "0o700"


def test_without_a_launch_command_or_a_given_one_the_cli_is_found_on_the_path(tmp_path):
    for tool in ("node", "sh"):
        (tmp_path / tool).symlink_to(shutil.which(tool))
    path = str(tmp_path)  # holding no claude
    other = tmp_path / "other"
    other.mkdir()
    (other / "claude").write_text("#!/bin/sh\n")
    (other / "claude").chmod(0o755)
    assert json.loads(value("executable('claude', '')", PATH=f"{other}:{path}")) == str(other / "claude")
    done = subprocess.run(["node", "--input-type=module", "-e", f"import {{ executable }} from {json.dumps(str(REPO / 'src/services/agent/container/chat-bridge.mjs'))};"
                           "await executable('claude'); console.log('went on');"], capture_output=True, text=True, timeout=30,
                          env={"PATH": path, "AGENT_LAUNCH_CMD": ""})
    assert done.returncode == 1 and "went on" not in done.stdout
    assert json.loads(done.stdout.lstrip(RS)) == {"type": "notice", "level": "error", "text": "There is no claude on the PATH: the agent cannot start."}


def test_commands_are_each_json_line_of_stdin_until_it_closes():
    events, out = node("await commands(c => { if (c.boom) throw new Error('it broke'); console.log(c.n); });"
                       "await new Promise(r => setTimeout(r, 50)); console.log('closed');",
                       stdin='{"n": 1}\nnot json\n"a string"\nnull\n{"boom": true}\n{"n": 2}\n')
    assert out == ["1", "2", "closed"]  # what is no command object is ignored
    assert events == [{"type": "notice", "level": "error", "text": "it broke"}]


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
