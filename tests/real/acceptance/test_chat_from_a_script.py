"""WEB-87, which the command line driver's test of a chat whose run fails checks on the stand-ins and may not name (CMP-08), by its name."""
from support.harness import load

_cli, _chat = load("drivers/cli/tests/acceptance/conftest.py"), load("drivers/cli/tests/acceptance/test_sessions.py")
cli, state, token_broker, own_checkout = _cli.cli, _cli.state, _cli.token_broker, _cli.own_checkout  # fixtures, by name


def test_WEB_87_a_chat_whose_run_fails_shows_what_its_boot_printed(cli):  # noqa: F811
    """WEB-87: what the boot prints is shown: the image's build fails, and its own words are in what the chat's run said."""
    _chat.test_INST_111_a_chat_whose_run_fails_prints_why_after_its_id(cli)
