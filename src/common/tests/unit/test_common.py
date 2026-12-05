"""src/common/host: what layers 3, 4 and 5 share that is no layer's own."""
import io

from support.harness import REPO

from common import host as common


def test_the_checkout_is_where_run_sh_is():
    assert common.SANDBOX == REPO and (common.SANDBOX / "run.sh").exists()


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
