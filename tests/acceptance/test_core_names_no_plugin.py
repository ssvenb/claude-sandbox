"""PLG-63: the core names no plugin. `tests/unit/test_architecture.py` fails where a string literal in the
code under `src/`, `drivers/` or `web/src` (Python, TypeScript, JavaScript) is a plugin's name or holds a
path to a plugin's section of the settings (`plugins.<name>`, `.plugins["<name>"]`, `"plugins": {"<name>"`
in JSON text), naming the file, the line and the plugin; comments, docstrings and test code (under a
`tests/` directory or in a `*.test.*` file) may name plugins.

Read through the check itself, as SVC-51's tests are (architecture.py): one copy of this checkout, made
once for the module, with stand-in code added, and `tests/unit/test_architecture.py` run on it. Each
offending stand-in is one line at a line number the test knows; the benign ones (a comment, a
docstring, test code) sit beside them in the same copy, so the check is seen to fail on the offending
ones and to name none of the benign ones in the same run."""
from __future__ import annotations

import pytest

from acceptance import architecture as arch

# Offending stand-ins: {key: (path in the checkout, its text, the offending line, the plugin it names)}.
PY = '''"""A stand-in module of the core (PLG-63's acceptance tests)."""


def stand_in(settings):
    {line}
'''
TS = '''// A stand-in module of the core (PLG-63's acceptance tests).
export function standIn(settings: Record<string, unknown>): unknown {{
  {line}
}}
'''
JS = '''// A stand-in module of the core (PLG-63's acceptance tests).
export function standIn(settings) {{
  {line}
}}
'''

OFFENDING = {
    # a plugin's name, alone, as a literal
    "py-name-interfaces": ("src/interfaces/driver/host/plg63_name.py", PY, 'return settings.get("github")', "github"),
    "py-name-service": ("src/services/poll/host/plg63_name.py", PY, 'return "orchestrator" in settings', "orchestrator"),
    "py-name-driver": ("drivers/orchestrator/plg63_name.py", PY, 'return settings["git-workspace"]', "git-workspace"),
    "py-name-web-server": ("drivers/web/domain/plg63_name.py", PY, 'return settings == "token-auth"', "token-auth"),
    "ts-name": ("web/src/lib/plg63Name.ts", TS, 'return settings["vs-code"];', "vs-code"),
    "js-name": ("web/src/lib/plg63Name.js", JS, "return settings['dev-server'];", "dev-server"),
    # a path to a plugin's section of the settings
    "py-dotted-path": ("src/interfaces/driver/host/plg63_dotted.py", PY,
                       'return settings.get("plugins.orchestrator.enabled")', "orchestrator"),
    "py-jq-path": ("drivers/web/domain/plg63_jq.py", PY,
                   """return settings.config('.plugins["git-workspace"].branchPrefix')""", "git-workspace"),
    "py-json-text": ("drivers/orchestrator/plg63_json.py", PY,
                     """return '{"plugins": {"github": {"enabled": true}}}' in settings""", "github"),
    "ts-dotted-path": ("web/src/lib/plg63Dotted.ts", TS,
                       'return settings[`groupSettings.work.plugins.orchestrator.enabled`] ?? settings["plugins.orchestrator.roles"];',
                       "orchestrator"),
    "ts-json-text": ("web/src/lib/plg63Json.ts", TS,
                     """return JSON.parse('{"plugins": {"git-workspace": {"repo": ""}}}');""", "git-workspace"),
}

# Benign stand-ins: a plugin's name in a comment, a docstring or test code; none may be named.
BENIGN = {
    "py-comment": ("src/interfaces/driver/host/plg63_comment.py",
                   '"""A stand-in (PLG-63)."""\n\n\ndef stand_in(settings):\n    # "github", plugins.orchestrator.enabled\n'
                   '    return settings  # .plugins["git-workspace"]\n'),
    "py-docstring": ("drivers/web/domain/plg63_docstring.py",
                     '"""github"""\n\n\nclass StandIn:\n    """orchestrator"""\n\n    def go(self):\n'
                     '        """plugins.git-workspace.repo"""\n        return 1\n'),
    "ts-comment": ("web/src/lib/plg63Comment.ts",
                   '// "github": plugins.orchestrator.enabled\n/* "git-workspace" */\n'
                   'export const standIn = 1; // "vs-code"\n'),
    "py-test-dir": ("src/interfaces/tests/unit/test_plg63_stand_in.py",
                    'NAME = "github"\nKEY = "plugins.orchestrator.enabled"\n\n\ndef test_stand_in():\n'
                    '    assert NAME and KEY\n'),
    "drivers-test-dir": ("drivers/web/tests/unit/test_plg63_stand_in.py",
                         'NAME = "git-workspace"\n\n\ndef test_stand_in():\n    assert NAME\n'),
    "ts-test-file": ("web/src/lib/plg63StandIn.test.ts",
                     'export const name = "github";\nexport const key = "plugins.orchestrator.enabled";\n'),
}


@pytest.fixture(scope="module")
def checked(tmp_path_factory):
    """The copy with every stand-in, and the check's verdict on it: ({key: Placed}, Verdict)."""
    root = arch.copy_checkout(tmp_path_factory.mktemp("plg63"))
    placed = {}
    for key, (path, template, line, _plugin) in OFFENDING.items():
        text = template.format(line=line)
        arch.write(root / path, text)
        placed[key] = arch.Placed(path, arch.line_of(text, line))
    for path, text in BENIGN.values():
        arch.write(root / path, text)
    return placed, arch.run_check(root)


def _lines_naming(verdict: arch.Verdict, path: str) -> list[str]:
    return [ln for ln in verdict.out.splitlines() if path in ln]


@pytest.mark.parametrize("key", OFFENDING)
def test_PLG_63_a_plugin_named_in_a_string_literal_of_the_core_fails_the_check_naming_file_line_and_plugin(key, checked):
    """PLG-63: a plugin's name, or a path to its section of the settings, as a string literal under
    src/, drivers/ or web/src fails tests/unit/test_architecture.py, which names the file, the line and
    the plugin."""
    placed, verdict = checked
    where, plugin = placed[key], OFFENDING[key][3]
    assert verdict.code != 0, (f"tests/unit/test_architecture.py passes, though {where.path}:{where.line} names the "
                               f"plugin {plugin} in a string literal (PLG-63)")
    named = [ln for ln in verdict.out.splitlines() if f"{where.path}:{where.line}" in ln]
    assert named, (f"tests/unit/test_architecture.py fails but does not name {where.path}:{where.line}, where a "
                   f"string literal names the plugin {plugin} (PLG-63):\n{verdict.out[-6000:]}")
    assert any(plugin in ln.replace(where.path, "") for ln in named), (
        f"tests/unit/test_architecture.py names {where.path}:{where.line} but not the plugin {plugin} with it "
        f"(PLG-63):\n" + "\n".join(named))


@pytest.mark.parametrize("key", BENIGN)
def test_PLG_63_a_plugin_named_in_a_comment_docstring_or_test_code_is_not_reported(key, checked):
    """PLG-63: comments, docstrings and test code (a tests/ directory, a *.test.* file) may name a plugin:
    the check, failing on the offending stand-ins beside them, names none of these files."""
    placed, verdict = checked
    first = placed["py-name-interfaces"]
    assert verdict.names(first.path, first.line), (
        "tests/unit/test_architecture.py does not report a plugin's name in a string literal of the core "
        f"({first.path}:{first.line}), so its silence on {BENIGN[key][0]} says nothing (PLG-63):\n{verdict.out[-4000:]}")
    path = BENIGN[key][0]
    assert not _lines_naming(verdict, path), (
        f"tests/unit/test_architecture.py reports {path}, where a plugin is named only in a comment, a "
        f"docstring or test code (PLG-63):\n" + "\n".join(_lines_naming(verdict, path)))
