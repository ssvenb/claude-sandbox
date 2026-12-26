"""Acceptance tests of REQUIREMENTS.md's Plugins › The plugin interface › The token interface
(PLG-35, PLG-36): a consumer plugin asks for tokens of a type, in a run and in the project's view,
of a provider plugin it does not name; answered none, or that the provider failed, and why."""
import json

from acceptance.services import agents_creates

# Asks for a token of each type in $ASK, in its run (into $LOG) and in the project's view (a note each).
CONSUMER = '''
import json, os

def register(api):
    api.on_start(start)
    api.source("asked", 60, asked)

def answer(ask, kind):
    try:
        return {"kind": kind, "token": ask(kind)}
    except Exception as e:
        if type(e).__name__ != "TokenError":
            raise
        return {"kind": kind, "failed": e.reason, "message": str(e)}

def start(run):
    with open(run.env["LOG"], "a") as f:
        for kind in run.env["ASK"].split():
            f.write(json.dumps(answer(run.token, kind)) + "\\n")
    run.pass_value("CONSUMER_RAN", "yes")

def asked(view):
    return {"notes": ["answer " + json.dumps(answer(view.token, kind)) for kind in view.env["ASK"].split()]}
'''

# Provides "widget-key" tokens: one, or a complaint of two lines where $PROVIDER_FAILS is set.
PROVIDER = '''
def register(api):
    api.provide_token("widget-key", mint)

def mint(request):
    if request.env.get("PROVIDER_FAILS"):
        raise RuntimeError("widget-key: the vault said no\\nsecond line: try again later")
    return "wk-123"
'''


def answers(sb):
    log = sb.tmp / "asked.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def on(*names):
    return {"plugins": {name: {"enabled": True} for name in names}}


def env_of(done):
    create = [c[2] for c in agents_creates(done.calls)][-1]
    return dict(e.split("=", 1) for e in create["Env"])


def test_PLG_35_a_run_asking_for_a_type_no_enabled_plugin_provides_is_answered_none_and_goes_on(sb, sandbox):
    sandbox.plugin("consumer", CONSUMER)
    sandbox.plugin("provider", PROVIDER, priority=20)
    for config in (on("consumer"), on("consumer") | {"plugins": {"consumer": {"enabled": True}, "provider": {"enabled": False}}}):
        (sb.tmp / "asked.jsonl").unlink(missing_ok=True)
        done = sandbox.run(config, ASK="widget-key", LOG=str(sb.tmp / "asked.jsonl"))
        assert done.returncode == 0, done.stderr
        assert answers(sb) == [{"kind": "widget-key", "token": None}]
        assert env_of(done)["CONSUMER_RAN"] == "yes"


def test_PLG_35_the_projects_view_is_answered_none_with_the_reason_and_lists_on(sb, sandbox):
    sandbox.plugin("consumer", CONSUMER)
    sandbox.plugin("provider", PROVIDER, priority=20)
    said = sandbox.view(on("consumer"), ASK="widget-key")
    assert 'answer {"kind": "widget-key", "token": null}' in said["notes"]
    why = [n for n in said["notes"] if "widget-key" in n and not n.startswith("answer")]
    assert why and "no plugin enabled" in why[0] and "provides widget-key tokens" in why[0]
    assert "consumer" in said["plugins"]


def test_PLG_33_PLG_35_an_enabled_provider_answers_with_its_token(sb, sandbox):
    sandbox.plugin("consumer", CONSUMER)
    sandbox.plugin("provider", PROVIDER, priority=20)
    done = sandbox.run(on("consumer", "provider"), ASK="widget-key", LOG=str(sb.tmp / "asked.jsonl"))
    assert done.returncode == 0, done.stderr
    assert answers(sb) == [{"kind": "widget-key", "token": "wk-123"}]


def test_PLG_36_a_provider_that_fails_is_answered_as_failed_with_its_first_line_of_complaint(sb, sandbox):
    sandbox.plugin("consumer", CONSUMER)
    sandbox.plugin("provider", PROVIDER, priority=20)
    done = sandbox.run(on("consumer", "provider"), ASK="widget-key", LOG=str(sb.tmp / "asked.jsonl"), PROVIDER_FAILS="1")
    assert done.returncode == 0, done.stderr  # the consumer took the answer and went on
    [found] = answers(sb)
    assert found["failed"] == "widget-key: the vault said no"
    assert "token" not in found


def test_PLG_36_the_projects_view_says_the_provider_failed_with_its_first_line(sb, sandbox, credentials_service):
    """PLG-36. A view's provider mints as a job of the credentials service with the daemon's own
    environment (SVC-44): the provider's switch, PROVIDER_FAILS, is the daemon's (and the view's, for a
    checkout whose view still mints in its own job)."""
    sandbox.plugin("consumer", CONSUMER)
    sandbox.plugin("provider", PROVIDER, priority=20)
    if credentials_service is not None:
        credentials_service.restart(PROVIDER_FAILS="1")
    said = sandbox.view(on("consumer", "provider"), ASK="widget-key", PROVIDER_FAILS="1")
    assert 'answer {"kind": "widget-key", "token": null}' in said["notes"]
    why = [n for n in said["notes"] if not n.startswith("answer") and "widget-key" in n]
    assert why and why[0].endswith("widget-key: the vault said no") and "second line" not in why[0]
