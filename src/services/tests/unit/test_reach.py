"""src/services/sandbox/host/reach.py: what a plugin or the agent of a run may not ask of the runtime port (SBX-46, SBX-50, SBX-51), told from what was asked alone. That the service refuses it so, whoever asks and however, is the
acceptance tests' (test_plugin_reach.py)."""
import time
import types

import pytest

from support.harness import load

from orchestration.host import image as images
from services.sandbox.host import contained, own, reach, sandbox

RUN = "0a1b2c-0f0f0f0f"


def test_the_names_and_labels_the_code_gives_are_the_sandboxs():
    """Whatever a name or a label is changed to, the rule goes along."""
    assert reach.taken(sandbox.container_name("0a1b2c")) and all(reach.taken(contained.container(kind, "0a1b2c3d")) for kind in (contained.RUN, contained.EXECUTOR))
    given = [images.LABEL, images.OWNER, images.AGENT_LABEL, images.KIND_LABEL, images.NAME_LABEL, images.FILE_LABEL, images.HOST_LABEL, contained.KIND, contained.SESSION, contained.OF, contained.HOME, contained.SERVICE, own.TIED, sandbox.arg_label("AGENT_VERSION")]
    assert [label for label in given if reach.kept({label: "x"}) != label] == []
    assert reach.image(sandbox.image_tag("claude", "project", "app"))
    assert reach.kept({"claude-sandbox.probe": "", "claude-sandbox.runs": "", "mine": ""}) is None and reach.kept(None) is None


@pytest.mark.parametrize("name, his", [
    ("sandbox-0a1b2c", True), ("sandbox-0a1b2cd", False), ("sandbox-0A1B2C", False), ("claude-sandbox-plugin-data-1", True), ("claude-sandbox-plugin-x", True), ("claude-sandbox-poll-12", True), ("claude-sandbox-poll-x", False),
    ("claude-sandbox-pollen-1", False), ("claude-sandbox-run-", True), ("x-sandbox-0a1b2c", False)])
def test_a_containers_name(name, his):
    assert reach.taken(name) is his


@pytest.mark.parametrize("name, his", [
    ("claude-agent", True), ("example.com:5000/x/claude-agent:t", True), ("Claude-Agent", True), (" claude-sandbox-host ", True), ("claude-agent@sha256:" + "0" * 64, True), ("claude-agents", False), ("claude-agent/mine", False)])
def test_an_images_name_whatever_its_registry_tag_or_digest(name, his):
    assert reach.image(name) is his


def test_composes_label_is_kept_with_the_stacks_project_alone():
    """The one by which root's stack program and the broker know the services' containers."""
    api = load("src/broker/sandbox_api.py")
    assert reach.COMPOSE == (api.OF_PROJECT, api.PROJECT) and reach.kept({"a": "b", api.OF_PROJECT: api.PROJECT}) == api.OF_PROJECT
    assert reach.kept({api.OF_PROJECT: "widget"}) is None and reach.given({api.OF_PROJECT: api.PROJECT}, "0", (reach.INPUTS,)) == api.OF_PROJECT


L = "claude-sandbox.service"
C = "com.docker.compose.project"
GIVEN = {
    "split within the word LABEL": f"LAB\\\nEL {L}=x",
    "on the next line, after its spaces": f"LABEL\\\n   {L}=x",
    "past a comment and an empty line in between": f"LABEL a=b \\\n# no\n\n  {L}=x",
    "with another escape character": f"# escape=`\nFROM x\nLABEL a=b `\n {L}=x",
    "after a here-document whose end looks as if it went on": f"RUN <<'E\\'\nx\nE\\\nLABEL {L}=x",
    "after a line that goes on with the other escape character": f"RUN echo `\nLABEL {L}=x",
    "escaped": "LABEL claude\\-sandbox.service=x",
    "quoted in parts": 'LABEL "claude"-sandbox.\'service\'=x',
    "after one with a space in its name": f"LABEL 'a b'=c {L}=x",
    "a Windows file's": f"FROM x\r\nLABEL a=b \\\r\n {L}=x\r\n",
    "after a tab, in no order of letters": f"\t lAbEl\t{L}\tx",
    "with a mark at the file's beginning": f"\ufeffLABEL {L}=x",
    "from a variable with a default": "LABEL ${A:-claude-sandbox.service}=x",
    "part of it from a variable": "ARG S=service\nLABEL claude-sandbox.$S x",
    "on build of another": f"ONBUILD   LABEL a=b {L}=x",
    "a kept build argument's": "LABEL claude-sandbox.arg.anything=x",
    "from a variable whose default is a space, in quotes": f'ARG A={L}\nLABEL x=1 "${{A:- }}"=agent',
    "after a variable that gives nothing, with a space in it": f'LABEL x=1 "${{A:+ }}{L}"=agent',
    "from a variable, a space after it in quotes": 'ARG A=claude-sandbox.arg.x\nLABEL x=1 "$A b"=agent',
    "from a variable, an escaped space after it": 'ARG A=claude-sandbox.arg.x\nLABEL x=1 $A\\ b=agent',
    "after a value whose quotes are escaped": f'ARG A={L}\nLABEL x="a \\" b" "${{A:- }}"=agent',
    "in the older form, past a space that is none there": 'LABEL x\u00a0$A y',
    "on a line that is no comment to Docker": f"LABEL a=b \\\n\x1c#=1 {L}=x",
    "after what ends an instruction's flags": f"LABEL -- {L} x",
    "from a variable after that": f"ARG A={L}\nLABEL -- $A x",
    "after that in ONBUILD": f"ONBUILD -- LABEL {L}=x",
    "Compose's": f"LABEL a=b {C}=claude-sandbox",
    "Compose's, quoted in parts": f'LABEL "{C}"=claude"-sandbox"',
    "Compose's, over two lines": f"LABEL {C}=claude-\\\nsandbox",
    "Compose's, in the older form with spaces": f"LABEL  {C}   claude-sandbox  ",
    "Compose's, one instruction in another": f"LABEL a=b \\\nLABEL {C}=claude-sandbox",
    "on one with a mark that is not the file's first": f"LABEL a=b \\\n\ufeff#=1 {L}=x",
}


@pytest.mark.parametrize("how", GIVEN)
def test_a_label_the_recipe_gives_is_found_however_it_is_written(how):
    why = reach.refused("image.build", {"name": "claude-sandbox-x", "recipe": f"FROM x\n{GIVEN[how]}\n"})
    assert why and why.startswith("recipe: "), f"{how}: {why}"


@pytest.mark.parametrize("recipe", [
    "FROM debian\nLABEL maintainer=me version=$V\nRUN echo claude-sandbox.run=1 \\\n  && true\n", "FROM x\nCOPY LABEL claude-sandbox.run\nENV LABEL=claude-sandbox.run\n", "# syntax=docker/dockerfile:1\nFROM x\n",
    "# syntax = docker.io/docker/dockerfile:1.7-labs\nFROM x\n", "FROM x\nLABEL description costs $5\n",
    "FROM x\nLABEL com.docker.compose.project=widget\nLABEL com.docker.compose.project claude-sandbox-2\nLABEL a=b com.docker.compose.project=$P\nLABEL x=com.docker.compose.project=claude-sandbox\n",
    "FROM x\nLABEL a=b \\\nLABEL com.docker.compose.project=claude-sandbox-2\n",
    'FROM x\nARG REV\nLABEL description="Built from $REV, not claude-sandbox.run=1" mine=\'$5 a=b\'\n', "\ufeff# syntax=docker/dockerfile:1\nFROM x\n", "#!/usr/bin/env docker\nFROM x\n"])
def test_a_recipe_that_gives_none_is_built(recipe):
    assert reach.refused("image.build", {"name": "claude-sandbox-x", "recipe": recipe, "args": {"V": "1"}}) is None


@pytest.mark.parametrize("args, field", [
    ({"recipe": "# syntax=evil/reader\nFROM x"}, "recipe"), ({"recipe": "#syntax = docker/dockerfile.evil/x\nFROM x"}, "recipe"), ({"recipe": "// syntax=evil/reader\nFROM x"}, "recipe"),
    ({"recipe": ' {"syntax": "evil/reader"}'}, "recipe"), ({"recipe": "\ufeff# syntax=evil/reader\nFROM x"}, "recipe"), ({"recipe": '\ufeff{"syntax": "evil/reader"}'}, "recipe"),
    ({"recipe": '#!/bin/x\n{"syntax": "evil/reader"}'}, "recipe"), ({"recipe": "#!/bin/x\n# syntax=evil/reader\nFROM x"}, "recipe"), ({"recipe": "# syntax=docker/dockerfile:1 evil\nFROM x"}, "recipe"), ({"recipe": "FROM x", "args": {"BUILDKIT_SYNTAX": "evil/reader"}}, "args")])
def test_a_recipe_is_read_by_dockers_own_reader_alone(args, field):
    """SBX-51: any other gives the image what labels it likes."""
    assert reach.refused("image.build", {"name": "claude-sandbox-x", **args}).startswith(f"{field}: ")


@pytest.mark.parametrize("recipe", ["LABEL \\\n" * 60000, "\\\n" * 400000, "ONBUILD \\\n" * 60000, " " * 900000 + "\\\n" * 1000, "# syntax=" + " a" * 400000, "LABEL " + "$a " * 200000, "LABEL a=" + "'" * 900000, 'LABEL a="' + "\\" * 900000, "LABEL a=" + "b\\ " * 300000])
def test_a_recipe_made_to_take_long_does_not(recipe):
    """A request may be 1 MiB, and the service answers nobody else meanwhile."""
    began = time.monotonic()
    reach.refused("image.build", {"name": "claude-sandbox-x", "recipe": recipe})
    assert time.monotonic() - began < 10


# --- SBX-50 ---------------------------------------------------------------------------------------------------------------------

def test_the_directories_of_a_runs_route_sockets_and_nothing_beside_them(tmp_path):
    """By the path as it is written: the service's container has them not, and the broker looks (SEC-118)."""
    state = tmp_path / "state"
    has = reach.Sockets(state, types.SimpleNamespace(id=RUN)).has
    routes = f"{state}/credproxy/runs/{RUN}"
    for path in (f"{routes}/net-1/siblings", f"{routes}/net-1/sandbox", f"{routes}/net-1/sandbox/a.sock"):
        assert has(path) is True, path
    for path in (routes, f"{routes}/net-1", f"{routes}/net-1/routes.json", f"{routes}-2/net-1/sandbox", f"{routes}/net-1/sandbox/", f"{routes}/./net-1/sandbox", f"{routes}/net-1/sandbox\0",
                 f"{routes}/net-1/sandbox/../../../x", f"{state}/sessions/runs/{RUN}/sockets/0", f"{state}/delegation/run-{RUN}", str(state), "", "net-1/sandbox"):
        assert has(path) is False, path
