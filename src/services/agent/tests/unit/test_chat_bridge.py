"""src/services/agent/container/chat-bridge.mjs, how a chat bridge finds its agent's SDK and CLI, one function at a time under `node`."""
import json
import os
import shutil
import subprocess

import pytest
from support.harness import REPO

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

RS = "\x1e"


def node(js, stdin="", **env):
    """Runs js with the library's exports in scope; (its events, the rest of its stdout)."""
    script = f"import {{ sdk, executable }} from " \
             f"{json.dumps(str(REPO / 'src/services/agent/container/chat-bridge.mjs'))};\n{js}"
    done = subprocess.run(["node", "--input-type=module", "-e", script], input=stdin, capture_output=True,
                          text=True, timeout=30, env={"PATH": os.environ["PATH"], **env})
    assert done.returncode == 0, done.stderr
    lines = done.stdout.split("\n")[:-1]  # not splitlines(): RS is a line boundary to it
    return [json.loads(line[1:]) for line in lines if line.startswith(RS)], [line for line in lines if not line.startswith(RS)]


def value(js, **env):
    """What the expression js comes to, as JSON."""
    return node(f"console.log(JSON.stringify(await ({js})));", **env)[1][0]


def test_the_sdk_is_imported_from_where_the_agents_install_put_it(tmp_path):
    package = tmp_path / "node_modules/@example/sdk"
    package.mkdir(parents=True)
    (package / "package.json").write_text('{"name": "@example/sdk", "type": "module", "exports": "./index.mjs"}')
    (package / "index.mjs").write_text("export const connect = path => ({ kind: 'stdio', path });")
    assert value("(await sdk('@example/sdk')).connect('p')", AGENT_SDK_DIR=str(tmp_path)) == '{"kind":"stdio","path":"p"}'


@pytest.mark.parametrize("cmd, kind", [(None, "given"), ("  ", "given"), ("/bin/agent", "itself"), ("wrap --x /bin/agent", "wrapper")])
def test_a_launch_command_with_arguments_becomes_one_executable(tmp_path, cmd, kind):
    env = {"TMPDIR": str(tmp_path)} | ({"AGENT_LAUNCH_CMD": cmd} if cmd is not None else {})
    path = json.loads(value("executable('an-agent', '/usr/bin/an-agent')", **env))
    if kind == "given":
        assert path == "/usr/bin/an-agent"
    elif kind == "itself":
        assert path == "/bin/agent"
    else:
        script = tmp_path.joinpath(path).resolve()
        assert script.read_text() == '#!/bin/sh\nexec wrap --x /bin/agent "$@"\n'
        assert oct(script.stat().st_mode & 0o777) == "0o700"


def test_without_a_launch_command_or_a_given_one_the_cli_is_found_on_the_path(tmp_path):
    for tool in ("node", "sh"):
        (tmp_path / tool).symlink_to(shutil.which(tool))
    path = str(tmp_path)  # holding no an-agent
    other = tmp_path / "other"
    other.mkdir()
    (other / "an-agent").write_text("#!/bin/sh\n")
    (other / "an-agent").chmod(0o755)
    assert json.loads(value("executable('an-agent', '')", PATH=f"{other}:{path}")) == str(other / "an-agent")
    # with none it throws, and says nothing on the wire itself: the bridge that asked tells the page
    events, out = node("console.log(await executable('an-agent').catch(e => `${e.constructor.name}: ${e.message}`));",
                       PATH=path, AGENT_LAUNCH_CMD="")
    assert out == ["Error: There is no an-agent on the PATH: the agent cannot start."] and events == []
