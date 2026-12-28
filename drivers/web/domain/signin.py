"""An agent's CLI signed in on this machine, and what it suggests for its settings: the driver
interface's agents (interfaces.driver.host.agents) runs the agent's hooks; this says what comes of
them as the server answers: a refusal is a bad request (ValueError), a code with no sign-in under
way a conflict."""
from domain import errors

from interfaces.driver.host import agents


def _answer(hook, *args):
    try:
        return hook(*args)
    except agents.NoSignIn as e:
        raise errors.Conflict(str(e)) from None
    except agents.HookFailed as e:
        raise ValueError(str(e)) from None


def sign_ins():
    """The agents that have a sign-in: {name, code, used} each (interfaces/driver/host/agents.py)."""
    return agents.sign_ins()


def signed_in(agent):
    return _answer(agents.signed_in, agent)


def sign_in(agent):
    """{"building": text} as the agent's image is built first, where there is none, last {"link": the page to sign in at, which ends on a code}; where the sign-in shows
    a code itself {"link", "code"} and, once it is through, {"signed_in": what failed of the agent's follow-up} (WEB-344)."""
    steps = agents.sign_in(agent)
    while True:
        step = _answer(next, steps)
        yield step
        if "signed_in" in step or "link" in step and "code" not in step:
            return


def sign_in_code(agent, code):
    """The code that page ended on, for the sign-in under way; the agent's follow-up runs after it:
    what failed of it ("" where nothing did)."""
    return _answer(agents.sign_in_code, agent, code)


def suggestions(agent):
    return _answer(agents.suggest, agent)
