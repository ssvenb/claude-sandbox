"""bin/show-mermaid's parts: its arguments, its block, and what main says and exits with."""
import importlib.machinery
import importlib.util
import io
import json

import pytest
from support.harness import REPO

loader = importlib.machinery.SourceFileLoader("show_mermaid", str(REPO / "plugins/mermaid/bin/show-mermaid"))
spec = importlib.util.spec_from_loader("show_mermaid", loader)
sm = importlib.util.module_from_spec(spec)
loader.exec_module(sm)


@pytest.mark.parametrize("args, parsed", [
    ([], (None, None)), (["-"], (None, None)), (["f.mmd"], (None, "f.mmd")),
    (["--title", "T", "f.mmd"], ("T", "f.mmd")), (["f.mmd", "--title", "T"], ("T", "f.mmd")), (["--title", "-", "-"], ("-", None)),
])
def test_parse_takes_a_title_and_one_file_or_standard_input(args, parsed):
    assert sm.parse(args) == parsed


@pytest.mark.parametrize("args", [["--nope"], ["a", "b"], ["--title"], ["-x"], ["a", "-"], ["-", "a"], ["-", "-"],
                                  ["--title", "a", "--title", "b"], ["--title=T"]])
def test_parse_refuses_any_other_argument(args):
    with pytest.raises(ValueError):
        sm.parse(args)


def test_block_marks_the_diagram_and_its_title_as_the_web_part_reads_them():
    assert sm.block("graph LR\n  A --> B\n\n", "Flow \"x\"") == (
        '<<<mermaid-plugin diagram {"title": "Flow \\"x\\""}>>>\ngraph LR\n  A --> B\n<<<end of mermaid-plugin diagram>>>\n')
    head = sm.block("graph LR", None).split("\n")[0]
    assert json.loads(head[len(sm.START):-3]) == {}


def run(monkeypatch, capsys, args, stdin=""):
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    code = sm.main(args)
    out, err = capsys.readouterr()
    return code, out, err


def test_main_prints_the_block_and_says_where_it_is_shown(monkeypatch, capsys, tmp_path):
    (tmp_path / "f.mmd").write_text("graph LR\n  A --> B\n")
    code, out, _ = run(monkeypatch, capsys, ["--title", "T", str(tmp_path / "f.mmd")])
    assert code == 0 and out.startswith(sm.block("graph LR\n  A --> B", "T")) and "chat" in out


def test_main_refuses_an_unreadable_file_an_empty_or_too_long_diagram_and_bad_arguments(monkeypatch, capsys, tmp_path):
    assert run(monkeypatch, capsys, [str(tmp_path / "none.mmd")])[0::2] == (1, f"show-mermaid: cannot read {tmp_path / 'none.mmd'}: No such file or directory\n")
    code, out, err = run(monkeypatch, capsys, [], " \n\t")
    assert (code, out) == (1, "") and "empty" in err
    code, out, err = run(monkeypatch, capsys, [], "x" * 50_001)
    assert (code, out) == (1, "") and "50,000" in err
    assert run(monkeypatch, capsys, [], "x" * 50_000)[0] == 0
    code, out, err = run(monkeypatch, capsys, ["a", "b"], "graph LR")
    assert (code, out) == (2, "") and err.startswith("usage: show-mermaid")


def test_briefing_tells_the_agent_to_prefer_a_diagram_over_a_long_description(sb):
    run = sb.sh(f". {REPO}/plugins/mermaid/agent-init.sh", PLUGIN_DIR=REPO / "plugins/mermaid").ok()
    assert "show-mermaid [--title TEXT] [FILE]" in run.prompt
    assert "Prefer drawing a diagram over writing a long description" in run.prompt
