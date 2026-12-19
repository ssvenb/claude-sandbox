"""Acceptance tests of REQUIREMENTS.md › Logging, as `common.host` gives it to the host's Python code:
the user output functions (LOG-01) and the diagnostics logger `get_logger(COMPONENT)` (LOG-08) with
its two formats, on the journal's stream (LOG-09) and elsewhere (LOG-10), its multi-line messages
(LOG-11) and its levels (LOG-12).

Each diagnostic line is written by a process of its own (as a service daemon or a job writes it),
whose standard error is a file the test reads: the journal's stream where JOURNAL_STREAM names that
file's device and inode (as systemd sets it for a unit), else not. Nothing of `common.host` that does
not exist yet is imported here at module level: the process that writes the lines imports it."""
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from support.harness import REPO

COMPONENT = "polling service"
# The process that writes: get_logger(argv[1]), then each (level, message) pair of the rest.
EMIT = r"""
import sys
sys.path.insert(0, sys.argv[1])
from common.host import get_logger
log = get_logger(sys.argv[2])
for level, message in zip(sys.argv[3::2], sys.argv[4::2]):
    getattr(log, level)(message)
"""
LEVELS = ("error", "warning", "info", "debug")
PRIORITY = {"error": 3, "warning": 4, "info": 6, "debug": 7}  # LOG-09: syslog's
STAMPED = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d) (ERROR|WARNING|INFO|DEBUG) (.*)$")


def emit(tmp_path: Path, pairs, journal: str = "none", log: str | None = None, tz: str = "Etc/GMT-1",
         component: str = COMPONENT):
    """The lines a process writes with get_logger(component) and `pairs` [(level, message)], its
    standard error a file: the journal's stream (`journal` "self": JOURNAL_STREAM names it), or not
    ("none": JOURNAL_STREAM unset; "other": it names another file). `log` CLAUDE_SANDBOX_LOG's value
    (None: unset). (exit status, its standard error's lines, its standard output)."""
    err = tmp_path / f"stderr-{len(list(tmp_path.iterdir()))}"
    err.write_text("")
    env = {k: v for k, v in os.environ.items() if k not in ("JOURNAL_STREAM", "CLAUDE_SANDBOX_LOG")}
    env["TZ"] = tz
    if journal == "self":
        st = err.stat()
        env["JOURNAL_STREAM"] = f"{st.st_dev}:{st.st_ino}"
    elif journal == "other":
        other = tmp_path / "another-file"
        other.write_text("")
        st = other.stat()
        env["JOURNAL_STREAM"] = f"{st.st_dev}:{st.st_ino}"
    if log is not None:
        env["CLAUDE_SANDBOX_LOG"] = log
    argv = [sys.executable, "-I", "-c", EMIT, str(REPO / "src"), component]
    for level, message in pairs:
        argv += [level, message]
    with open(err, "a") as stderr:
        done = subprocess.run(argv, env=env, stdout=subprocess.PIPE, stderr=stderr, text=True, timeout=60)
    return done.returncode, err.read_text().splitlines(), done.stdout


# --- LOG-01: the user output functions -----------------------------------------------------------

def test_LOG_01_common_host_has_the_user_output_functions_say_step_ok_warn_and_Die():
    """LOG-01: the host's Python code writes its user output through `say`, `step`, `ok`, `warn` and
    `Die` of `common.host`: each is there (Die a refusal, an exception)."""
    done = subprocess.run([sys.executable, "-I", "-c",
                           "import sys, json; sys.path.insert(0, sys.argv[1]); from common import host\n"
                           "print(json.dumps({n: callable(getattr(host, n, None)) for n in ('say', 'step', 'ok', 'warn')}"
                           " | {'Die': isinstance(getattr(host, 'Die', None), type) and issubclass(host.Die, Exception)}))",
                           str(REPO / "src")], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    found = json.loads(done.stdout)
    assert all(found.values()), f"LOG-01: common.host lacks {[n for n, there in found.items() if not there]}"


# --- LOG-08: the diagnostics logger --------------------------------------------------------------

def test_LOG_08_get_logger_writes_a_line_at_each_of_the_four_levels_on_standard_error(tmp_path):
    """LOG-08: get_logger(COMPONENT) of common.host writes diagnostic lines at error, warning, info and
    debug, on the process's standard error, nothing on its standard output."""
    code, lines, out = emit(tmp_path, [(level, f"the {level} line") for level in LEVELS], log="debug")
    assert code == 0, "LOG-08: get_logger of common.host failed:\n" + "\n".join(lines)
    assert out == "", f"LOG-08: diagnostics on standard output: {out!r}"
    for level in LEVELS:
        assert [line for line in lines if line.endswith(f"the {level} line")], \
            f"LOG-08: no line at {level}:\n" + "\n".join(lines)


# --- LOG-09: on the journal's stream -------------------------------------------------------------

def test_LOG_09_on_the_journals_stream_each_line_is_its_priority_then_component_and_message_with_no_timestamp(tmp_path):
    """LOG-09: standard error is the journal's stream (JOURNAL_STREAM names its device and inode):
    `<N>COMPONENT: MESSAGE`, N 3 for error, 4 for warning, 6 for info and 7 for debug, no timestamp."""
    code, lines, _ = emit(tmp_path, [(level, f"the {level} line") for level in LEVELS], journal="self", log="debug")
    assert code == 0, "\n".join(lines)
    assert lines == [f"<{PRIORITY[level]}>{COMPONENT}: the {level} line" for level in LEVELS], \
        "LOG-09: the lines written on the journal's stream:\n" + "\n".join(lines)


@pytest.mark.parametrize("component", ["credentials", "gcp-vm", "install.sh"])
def test_LOG_09_the_component_is_written_as_it_is_named(tmp_path, component):
    """LOG-09: COMPONENT as the code names it (lower case, as the user knows it)."""
    code, lines, _ = emit(tmp_path, [("warning", "left out")], journal="self", component=component)
    assert code == 0 and lines == [f"<4>{component}: left out"], "\n".join(lines)


# --- LOG-10: elsewhere ---------------------------------------------------------------------------

@pytest.mark.parametrize("journal", ["none", "other"], ids=["JOURNAL_STREAM unset", "JOURNAL_STREAM another file's"])
def test_LOG_10_elsewhere_each_line_is_a_local_iso_timestamp_its_level_component_and_message(tmp_path, journal):
    """LOG-10: standard error is not the journal's stream (JOURNAL_STREAM unset, or naming another
    file): `TIMESTAMP LEVEL COMPONENT: MESSAGE`, TIMESTAMP local time in ISO 8601 to the second with
    its UTC offset (here a zone at +01:00), LEVEL ERROR, WARNING, INFO or DEBUG."""
    before = datetime.now(timezone.utc).replace(microsecond=0)
    code, lines, _ = emit(tmp_path, [(level, f"the {level} line") for level in LEVELS], journal=journal, log="debug")
    after = datetime.now(timezone.utc)
    assert code == 0, "\n".join(lines)
    assert len(lines) == 4, "LOG-10: one line a message:\n" + "\n".join(lines)
    for level, line in zip(LEVELS, lines):
        m = STAMPED.match(line)
        assert m, f"LOG-10: not `TIMESTAMP LEVEL COMPONENT: MESSAGE`: {line!r}"
        stamp, name, rest = m.groups()
        assert name == level.upper() and rest == f"{COMPONENT}: the {level} line", line
        when = datetime.fromisoformat(stamp)
        assert when.utcoffset() == timedelta(hours=1), f"LOG-10: the local time's offset (+01:00): {stamp}"
        assert before - timedelta(seconds=1) <= when <= after + timedelta(seconds=1), f"LOG-10: {stamp} is not now"


def test_LOG_10_the_offset_is_the_local_zones(tmp_path):
    """LOG-10: the UTC offset is the local zone's: UTC's +00:00."""
    code, lines, _ = emit(tmp_path, [("info", "now")], tz="UTC")
    assert code == 0 and len(lines) == 1, "\n".join(lines)
    m = STAMPED.match(lines[0])
    assert m and m.group(1).endswith("+00:00"), f"LOG-10: {lines[0]!r}"


# --- LOG-11: a message of several lines ------------------------------------------------------------

@pytest.mark.parametrize("journal", ["self", "none"], ids=["on the journal", "elsewhere"])
def test_LOG_11_each_line_of_a_message_of_several_lines_has_the_same_prefix(tmp_path, journal):
    """LOG-11: a message of several lines (a command's last lines of standard error): each line written
    with the same prefix (LOG-09, LOG-10), none without its level and component."""
    code, lines, _ = emit(tmp_path, [("warning", "git failed (exit 128):\nfatal: no remote\nhint: add one")], journal=journal)
    assert code == 0, "\n".join(lines)
    assert len(lines) == 3, "LOG-11: one written line a line of the message:\n" + "\n".join(lines)
    texts = ["git failed (exit 128):", "fatal: no remote", "hint: add one"]
    if journal == "self":
        assert lines == [f"<4>{COMPONENT}: {t}" for t in texts], "LOG-11:\n" + "\n".join(lines)
    else:
        for line, text in zip(lines, texts):
            m = STAMPED.match(line)
            assert m and m.group(2) == "WARNING" and m.group(3) == f"{COMPONENT}: {text}", f"LOG-11: {line!r}"


# --- LOG-12: debug only where CLAUDE_SANDBOX_LOG=debug ----------------------------------------------

@pytest.mark.parametrize("journal", ["self", "none"], ids=["on the journal", "elsewhere"])
def test_LOG_12_debug_lines_are_written_where_CLAUDE_SANDBOX_LOG_is_debug(tmp_path, journal):
    """LOG-12: CLAUDE_SANDBOX_LOG=debug: debug lines too."""
    code, lines, _ = emit(tmp_path, [("debug", "the debug line"), ("info", "the info line")], journal=journal, log="debug")
    assert code == 0, "\n".join(lines)
    assert [line for line in lines if line.endswith("the debug line")], "LOG-12: no debug line:\n" + "\n".join(lines)


@pytest.mark.parametrize("value", [None, "", "info", "DEBUG", "1", "verbose", "debug "],
                         ids=["unset", "empty", "info", "DEBUG", "1", "verbose", "debug and a space"])
def test_LOG_12_without_CLAUDE_SANDBOX_LOG_debug_no_debug_line_but_error_warning_and_info(tmp_path, value):
    """LOG-12: error, warning and info whatever the environment says; debug only for `debug`: any
    other value of CLAUDE_SANDBOX_LOG (or none) leaves it off."""
    code, lines, _ = emit(tmp_path, [(level, f"the {level} line") for level in LEVELS], journal="self", log=value)
    assert code == 0, "\n".join(lines)
    assert lines == [f"<{PRIORITY[level]}>{COMPONENT}: the {level} line" for level in ("error", "warning", "info")], \
        f"LOG-12 (CLAUDE_SANDBOX_LOG={value!r}):\n" + "\n".join(lines)
