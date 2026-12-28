"""Acceptance tests of REQUIREMENTS.md's Plugins › mermaid, the plugin's own part: when it runs
(MMD-01), its command `show-mermaid [--title TEXT] [FILE]` (MMD-03..MMD-06) as the agent runs it in
the container (the plugin's own file, run as it is), and its web part's own pinned Mermaid (MMD-15).
That the container has the command on the agent's PATH (MMD-02) and the briefing (MMD-07) are the
image's to show: tests/e2e/acceptance/test_mermaid_image.py. What the web UI does with its output
(MMD-08..MMD-14) is tests/real/acceptance/browser/test_mermaid_diagram.py's."""
import json
import re

import pytest
from support.harness import REPO
from support.standins import AN_AGENT, ANOTHER_AGENT

DIAGRAM = "graph LR\n  Alpha --> Beta\n  Beta --> Gamma\n"
LIMIT = 50_000


def no_diagram(done):
    """Nothing of the diagram printed: none of its lines on standard output."""
    return "Alpha --> Beta" not in done.out and "Beta --> Gamma" not in done.out


# --- MMD-01 ----------------------------------------------------------------------------------------

ON = {"plugins": {"mermaid": {"enabled": True}}}


@pytest.mark.parametrize("agent", [AN_AGENT, ANOTHER_AGENT])
def test_MMD_01_switched_on_by_the_role_for_the_group_the_plugin_runs_for_every_agent(run_sh, agent):
    """MMD-01: the run's role switches mermaid on for the run's project group (roles.json's
    groupSettings.test.plugins.mermaid.enabled true): the run runs mermaid, whatever agent it runs."""
    done = run_sh(agent, {"test": ON})
    assert done.returncode == 0 and done.started, done.said
    assert "mermaid" in done.plugins, f"{agent}: ran {done.plugins}\n{done.said}"


@pytest.mark.parametrize("groups", [None, {"test": {"plugins": {"mermaid": {"enabled": False}}}}, {"other": ON}],
                         ids=["no switch", "switched off", "on for another group"])
def test_MMD_01_not_switched_on_by_the_role_for_the_group_the_plugin_does_not_run(run_sh, groups):
    """MMD-01: off by default (PLG-01, PLG-05): the role has no switch, has it off, or has it on only
    for another project group: the run does not run mermaid. The plugin is there to be switched on
    (plugins/mermaid), per role (its manifest's scope role, switched on by a role)."""
    manifest = REPO / "plugins/mermaid/plugin.json"
    assert manifest.is_file(), "there is no mermaid plugin (plugins/mermaid/plugin.json)"
    assert json.loads(manifest.read_text()).get("scope") == "role", "the mermaid plugin is not switched on per role"
    done = run_sh(AN_AGENT, groups)
    assert done.returncode == 0 and done.started, done.said
    assert "mermaid" not in done.plugins, done.plugins


# --- MMD-03 ----------------------------------------------------------------------------------------

def test_MMD_03_a_diagram_from_a_file_is_printed_with_its_title_in_one_marked_block(show):
    """MMD-03: `show-mermaid --title TEXT FILE`: the diagram and its title on standard output, in one
    block marked as the mermaid plugin's (the diagram printed once, marked as Mermaid's), it says the
    diagram is shown in the session's chat, and exits 0."""
    (show.dir / "flow.mmd").write_text(DIAGRAM)
    done = show("--title", "Request flow", "flow.mmd")
    assert done.code == 0, done
    assert done.out.count("Alpha --> Beta\n  Beta --> Gamma") == 1, done.out
    assert "Request flow" in done.out, done.out
    assert "mermaid" in done.out.lower(), f"no mark of the mermaid plugin's block: {done.out}"
    assert "chat" in (done.out + done.err).lower(), f"it does not say the diagram is shown in the chat: {done}"


@pytest.mark.parametrize("args", [[], ["-"]], ids=["no FILE", "-"])
def test_MMD_03_a_diagram_from_standard_input_is_printed_and_exits_0(show, args):
    """MMD-02, MMD-03: no FILE, or `-`: the diagram is read from standard input and printed; no
    --title, so no title (but it is printed all the same)."""
    done = show(*args, stdin=DIAGRAM)
    assert done.code == 0, done
    assert done.out.count("Alpha --> Beta\n  Beta --> Gamma") == 1, done.out
    assert "chat" in (done.out + done.err).lower(), done


def test_MMD_03_two_diagrams_print_blocks_of_the_same_mark(show):
    """MMD-03: the block is marked the same way whatever the diagram and title: what surrounds the
    diagram of two runs differs only by the diagram and the title."""
    a = show("--title", "One", stdin="graph LR\n  P --> Q\n")
    b = show("--title", "Two", stdin="graph TD\n  X --> Y\n")
    assert a.code == b.code == 0, (a, b)
    assert a.out.replace("graph LR\n  P --> Q", "@").replace("One", "#") == \
        b.out.replace("graph TD\n  X --> Y", "@").replace("Two", "#"), (a.out, b.out)


# --- MMD-04 ----------------------------------------------------------------------------------------

def test_MMD_04_a_file_that_does_not_exist_is_named_and_exits_1(show):
    """MMD-04: FILE missing: an error message naming it, no diagram, exit 1."""
    done = show("nowhere/flow.mmd")
    assert done.code == 1, done
    assert "nowhere/flow.mmd" in done.err, done.err
    assert done.out.strip() == "" or "mermaid" not in done.out.lower(), done.out


def test_MMD_04_a_file_that_cannot_be_read_is_named_and_exits_1(show):
    """MMD-04: FILE a directory (it cannot be read as a diagram): named, exit 1."""
    (show.dir / "adir").mkdir()
    done = show("adir")
    assert done.code == 1, done
    assert "adir" in done.err, done.err


@pytest.mark.parametrize("text", ["", "   \n\t\n  "], ids=["empty", "blanks"])
def test_MMD_04_a_diagram_of_nothing_but_blanks_says_it_is_empty_and_exits_1(show, text):
    """MMD-04: a diagram of nothing but blanks, on standard input or in a file: an error message
    saying it is empty, no diagram, exit 1."""
    (show.dir / "blank.mmd").write_text(text)
    for done in (show(stdin=text), show("blank.mmd")):
        assert done.code == 1, done
        assert "empty" in done.err.lower(), done.err
        assert "mermaid" not in done.out.lower(), done.out


# --- MMD-05 ----------------------------------------------------------------------------------------

def test_MMD_05_a_diagram_over_50000_characters_names_the_limit_and_exits_1(show):
    """MMD-05: 50,001 characters: an error message naming the limit of 50,000 characters, no diagram,
    exit 1; 50,000 exactly is shown."""
    body = "graph LR\n  Alpha --> Beta\n  Beta --> Gamma\n%%"
    over = body + "x" * (LIMIT + 1 - len(body))
    assert len(over) == LIMIT + 1
    done = show(stdin=over)
    assert done.code == 1, (done.code, done.err)
    assert re.search(r"50[,. ]?000", done.err), done.err
    assert no_diagram(done), done.out[:200]
    ok = show(stdin=over[:-1])
    assert ok.code == 0, (ok.code, ok.err)
    assert "Alpha --> Beta" in ok.out


# --- MMD-06 ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("args", [["--nope"], ["a.mmd", "b.mmd"], ["--title"], ["-x", "a.mmd"], ["a.mmd", "-"]],
                         ids=["unknown option", "two files", "--title without TEXT", "short option", "FILE and -"])
def test_MMD_06_another_argument_gives_the_usage_and_exits_2(show, args):
    """MMD-06: any argument but --title TEXT, one FILE and -: an error message giving the usage, no
    diagram, exit 2."""
    for name in ("a.mmd", "b.mmd"):
        (show.dir / name).write_text(DIAGRAM)
    done = show(*args, stdin=DIAGRAM)
    assert done.code == 2, (args, done)
    assert "usage" in done.err.lower() and "show-mermaid" in done.err, done.err
    assert no_diagram(done), done.out


# --- MMD-15 ----------------------------------------------------------------------------------------

def test_MMD_15_the_web_part_brings_mermaid_pinned_by_its_own_lock_and_the_core_names_it_not(tmp_path):
    """MMD-15, WEB-289, WEB-290: plugins/mermaid/web has a package.json listing mermaid and a
    package-lock.json pinning it (a version, its tarball's integrity), and its code imports it by
    name; neither web/package.json nor web/package-lock.json names mermaid."""
    web = REPO / "plugins/mermaid/web"
    assert (web / "package.json").is_file(), "plugins/mermaid/web has no package.json of its own"
    assert (web / "package-lock.json").is_file(), "plugins/mermaid/web has no package-lock.json of its own"
    manifest = json.loads((web / "package.json").read_text())
    assert "mermaid" in {**manifest.get("dependencies", {}), **manifest.get("devDependencies", {})}, manifest
    pinned = json.loads((web / "package-lock.json").read_text()).get("packages", {}).get("node_modules/mermaid", {})
    assert pinned.get("version") and pinned.get("integrity"), f"mermaid is not pinned by the lock file: {pinned}"
    code = "\n".join(p.read_text() for p in web.rglob("*") if p.suffix in (".ts", ".tsx") and "node_modules" not in p.parts)
    assert re.search(r"""(from|import\()\s*['"]mermaid['"]""", code), "the web part does not import mermaid by name"
    core = json.loads((REPO / "web/package.json").read_text())
    assert "mermaid" not in {**core.get("dependencies", {}), **core.get("devDependencies", {})}
    lock = json.loads((REPO / "web/package-lock.json").read_text())
    assert not [k for k in lock.get("packages", {}) if k.split("node_modules/")[-1] == "mermaid"], "web/package-lock.json names mermaid"
