"""src/common/host: what layers 3, 4 and 5 share that is no layer's own."""
import io
import os

import pytest

from support.harness import REPO

from common import host as common


def test_the_checkout_is_where_run_sh_is():
    assert common.SANDBOX == REPO and os.path.lexists(common.SANDBOX / "run.sh")


def test_a_refusal_is_an_exception_with_its_message():
    assert issubclass(common.Die, Exception) and str(common.Die("no repo")) == "no repo"


def test_a_line_is_said_at_once_on_stdout_or_where_it_is_told(capsys):
    common.say("one", "two")
    assert capsys.readouterr().out == "one two\n"

    class Pipe(io.StringIO):
        flushed = 0

        def flush(self):
            self.flushed += 1
    pipe = Pipe()
    common.say("three", file=pipe)
    assert pipe.getvalue() == "three\n" and pipe.flushed  # a chat session's stdout is a pipe
    assert capsys.readouterr().out == ""


def test_the_driver_interface_hands_a_driver_the_same_names():
    """A driver uses its interface alone, so what it says a refusal with comes through it."""
    from interfaces.driver import host as driver
    assert (driver.SANDBOX, driver.Die, driver.say) == (common.SANDBOX, common.Die, common.say)


# --- REQUIREMENTS.md › Logging: user output ---------------------------------------------------------

def test_step_and_ok_are_lines_said_at_once(capsys):
    common.step("Building the image")
    common.ok("built")
    assert capsys.readouterr().out == "\n▸ Building the image\n  ✓ built\n"


def test_a_warning_is_its_component_and_message_on_stderr(capsys):
    """LOG-02."""
    common.warn("certificates", "2 of 4 certificates skipped")
    out, err = capsys.readouterr()
    assert (out, err) == ("", "⚠️  certificates: 2 of 4 certificates skipped\n")


def test_a_refusal_names_its_own_component_else_the_processs_and_ends_with_1(capsys):
    """LOG-03."""
    assert common.Die("no repo").component is None
    assert common.refuse(common.Die("no repo"), "sandbox") == 1
    assert common.refuse(common.Die("bad routes", component="py-demo"), "sandbox") == 1
    assert capsys.readouterr().err == "❌ sandbox: no repo\n❌ py-demo: bad routes\n"


# --- diagnostics ------------------------------------------------------------------------------------

def test_a_refusal_naming_its_plugin_or_agent_first_is_that_ones():
    """LOG-03: the component that refuses, a plugin's or an agent's, named as it is."""
    assert common.refusal(common.Die("Plugin 'demo': no routes"), "sandbox") == "❌ demo: no routes"
    assert common.refusal(common.Die("Agent 'an-agent': no CLI"), "sandbox") == "❌ an-agent: no CLI"
    assert common.refusal(common.Die("Plugin 'old' has a host-stage.sh"), "sandbox") == "❌ old: Plugin 'old' has a host-stage.sh"
    assert common.refusal(common.Die("No project file x"), "sandbox") == "❌ sandbox: No project file x"
    assert common.refusal(common.Die("Plugin 'a': b", component="c"), "sandbox") == "❌ c: Plugin 'a': b"


def test_debug_is_on_for_debug_alone():
    """LOG-12."""
    assert common.debug_on({"CLAUDE_SANDBOX_LOG": "debug"})
    assert not any(common.debug_on(e) for e in ({}, {"CLAUDE_SANDBOX_LOG": "DEBUG"}, {"CLAUDE_SANDBOX_LOG": "1"}))


def test_a_log_files_lines_are_stamped_each_line_of_a_message(monkeypatch):
    """LOG-10, LOG-11, LOG-15."""
    import re
    text = common.stamped("warning", "a-plugin", "one\ntwo", when=0)
    lines = text.splitlines()
    assert text.endswith("\n") and len(lines) == 2
    for line, said in zip(lines, ("one", "two")):
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d WARNING a-plugin: " + said, line), line


def test_a_logger_writes_on_the_journal_stream_with_its_priority(monkeypatch, tmp_path):
    """LOG-09: JOURNAL_STREAM naming stderr's device and inode: `<N>COMPONENT: MESSAGE`."""
    import os
    import sys
    err = open(tmp_path / "err", "w+")
    st = os.fstat(err.fileno())
    monkeypatch.setattr(sys, "stderr", err)
    monkeypatch.setattr(common, "on_journal", lambda fd=2, environ=None: True)
    monkeypatch.delenv("CLAUDE_SANDBOX_LOG", raising=False)
    log = common.get_logger("unit test")
    log.info("hello")
    log.debug("hidden")
    monkeypatch.setenv("CLAUDE_SANDBOX_LOG", "debug")
    log.debug("shown")
    err.seek(0)
    assert err.read() == "<6>unit test: hello\n<7>unit test: shown\n"
    assert st.st_ino


def test_on_journal_compares_the_device_and_inode(tmp_path):
    import os
    with open(tmp_path / "f", "w") as f:
        st = os.fstat(f.fileno())
        assert common.on_journal(f.fileno(), {"JOURNAL_STREAM": f"{st.st_dev}:{st.st_ino}"})
        assert not common.on_journal(f.fileno(), {"JOURNAL_STREAM": f"{st.st_dev}:{st.st_ino + 1}"})
        assert not common.on_journal(f.fileno(), {})
        assert not common.on_journal(f.fileno(), {"JOURNAL_STREAM": "x"})


# --- what never to log ------------------------------------------------------------------------------

def test_a_url_is_logged_without_its_query_fragment_or_credentials():
    """SEC-87."""
    assert common.bare_url("https://u:p@host:8443/path?sig=s#frag") == "https://host:8443/path"
    assert common.bare_url("/v1/x?sig=SECRET#F") == "/v1/x"


def test_a_failed_command_names_its_line_status_and_last_lines_masked():
    """LOG-24, SEC-90."""
    said = common.failed_command(["gh", "auth", "tok-1"], 2, "a\nb\nc\nd\ne\nf: tok-1\n", secrets=["tok-1"])
    assert said == "gh auth *** failed (exit 2):\nb\nc\nd\ne\nf: ***"
    assert common.failed_command(["true"], 1) == "true failed (exit 1)"


# --- repeated operations ----------------------------------------------------------------------------

class Lines:
    def __init__(self):
        self.lines = []

    def __getattr__(self, level):
        return lambda message: self.lines.append((level, message))


def test_a_repeated_failure_warns_once_per_reason_and_says_how_long_it_failed():
    """LOG-34, LOG-35, LOG-36."""
    log = Lines()
    r = common.Repeated(log, "run 1: refreshing github-token")
    assert not r.succeeded(now=0)
    r.failed("502", "retries in a minute", now=100)
    r.failed("502", "retries in a minute", now=160)
    r.failed("503", now=220)
    assert r.succeeded("expires 12:00", now=280)
    assert not r.succeeded(now=340)
    assert [level for level, _ in log.lines] == ["warning", "debug", "warning", "info"]
    assert log.lines[0][1] == "run 1: refreshing github-token failed: 502; retries in a minute"
    assert log.lines[3][1] == "run 1: refreshing github-token succeeded after failing for 180 s: expires 12:00"


def test_a_job_writes_no_info_or_debug_line(monkeypatch, capsys):
    """LOG-16: as_job(): warning and error alone, debug on or not."""
    monkeypatch.setenv("CLAUDE_SANDBOX_LOG", "debug")
    monkeypatch.setattr(common, "_QUIET", [])
    log = common.get_logger("job test")
    common.as_job()
    log.debug("d")
    log.info("i")
    log.warning("w")
    err = capsys.readouterr().err
    assert "job test: w" in err and "job test: i" not in err and "job test: d" not in err


# --- this machine's own loopback (CPX-10, USR-14, USR-15) ----------------------------------------------

@pytest.mark.parametrize("url", ["http://localhost", "http://LOCALHOST:8080/x", "http://localhost./", "https://a.b.localhost:1", "http://127.0.0.1", "http://127.255.0.9:80/x?y",
                                 "http://127.1", "http://2130706433/", "http://0x7f.1/", "http://[::1]:8080/", "http://[::ffff:127.0.0.1]/", "http://[::1%25lo]/", "socks5://u:p@localhost:1080"])
def test_a_url_leads_to_this_machines_loopback_in_whichever_form_a_resolver_takes_its_host(url):
    assert common.on_loopback(url) is True


@pytest.mark.parametrize("url", ["", "localhost", "/localhost", "http://", "http://localhost.example/", "http://mylocalhost", "http://localhost@proxy.example/", "http://128.0.0.1",
                                 "http://127.0.0.1.example", "http://127.0.0.1.2", "http://[::2]/", "http://[::ffff:10.0.0.1]/", "http://[bad", "http://host.docker.internal", "http://\u2603.example"])
def test_any_other_does_not_nor_does_what_is_no_url(url):
    assert common.on_loopback(url) is False
