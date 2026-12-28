"""src/services/interface/server/exporting.py: what a service's program prints of an export (CFG-31, SEC-136)."""
import json

import pytest

from orchestration.host import Failed
from services.interface.server import exporting
from services.interface.wire import Error


def test_it_prints_the_object_and_nothing_else(capsys):
    assert exporting.main(lambda: {"roles": {"é": "\ud800"}}) == 0
    out, err = capsys.readouterr()
    assert json.loads(out) == {"ok": {"roles": {"é": "\ud800"}}} and out.isascii() and err == ""


@pytest.mark.parametrize("e", [Error("failed", "settings/system is no JSON"), Failed("settings/system is no JSON"), OSError(13, "Permission denied")])
def test_what_cannot_be_read_is_an_error_that_says_why(capsys, e):
    def exported():
        raise e
    assert exporting.main(exported) == 0
    said = json.loads(capsys.readouterr().out)
    assert set(said) == {"error"} and str(e) in said["error"]
