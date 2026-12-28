"""src/services/credentials/host/authentications.py: the authentications as the credentials service keeps them, served in this process, the stack's executor played by the test."""
import base64
import json
import threading
import types

import pytest

from acceptance.services import token
from interfaces.service.host.client import Client
from interfaces.service.host.credentials import Credentials
from services.credentials.host import authentications, daemon
from services.interface.server import Error
from support.poll import until

PROVIDER = "projects/123/locations/global/workloadIdentityPools/pool/providers/sandbox"
ENTRIES = {"k": {"type": "api-key", "key": "s3cret"}, "g": {"type": "gcp-service-account", "serviceAccount": "a@p"}, "h": {"type": "gcp-service-account", "serviceAccount": "b@p"}}


@pytest.fixture
def svc(home, env, serve, play, monkeypatch):
    """.driver, .executor the callers; .keep(**what) what the worker `settings` would have kept; .checks each input of a check, answered with .says."""
    monkeypatch.setattr(authentications, "LOOK", 0.02)
    s = types.SimpleNamespace(service=serve(daemon.Credentials()), driver=Credentials(None, env), checks=[], says={"ok": True})
    s.executor, s.client = Credentials(token(home, "executor"), env), Client("credentials", token(home, "executor"), env)

    def answer(job):
        s.checks.append((job["args"], json.loads(job["input"])))
        return s.says
    play("credentials", answer)
    s.keep = lambda **what: s.service.authentications._keep(what)
    s.keep(entries=ENTRIES)
    return s


def filed(data: bytes, kind="Key") -> dict:
    return {"data": base64.b64encode(data).decode(), "kind": kind}


def test_AUTH_03_AUTH_20_a_file_is_kept_apart_and_told_of_without_a_byte(svc):
    svc.keep(files={"k": {"pemFile": filed(b"PEM")}})
    note = svc.service.authentications.held()["files"]["k"]["pemFile"]
    assert (note["kind"], note["size"]) == ("Key", 3) and note["modified"] > 1_700_000_000
    said = svc.executor.authentication("k")
    assert said["entry"] == ENTRIES["k"] and said["files"] == {"pem": base64.b64encode(b"PEM").decode()} and "google" not in said
    assert authentications.exported(svc.service.store) == {"authentications": ENTRIES, "authentication-files": {"k": {"pemFile": base64.b64encode(b"PEM").decode()}}}
    svc.keep(files={"k": {"pemFile": None}})
    assert svc.executor.authentication("k")["files"] == {} and svc.service.authentications.held()["files"] == {}


def test_USR_05_an_entry_is_another_once_it_is_saved_its_file_is_or_its_token(svc):
    versions = [svc.executor.entered()["versions"]["auth:g"]]

    def another() -> bool:
        versions.append(svc.executor.entered()["versions"]["auth:g"])
        return versions[-1] != versions[-2]
    assert not another()
    svc.keep(entries=ENTRIES)
    assert another() and not another()
    svc.keep(files={"g": {"credentialFile": filed(b"{}")}})
    assert another()
    svc.keep(files={"g": {"credentialFile": None}})
    assert another()
    svc.driver.google(provider=PROVIDER)
    svc.executor.authentication("g", True)
    assert another() and not another()
    assert "auth:none" not in svc.executor.entered()["versions"]


def test_USR_12_a_token_is_signed_for_who_mints_alone_and_for_no_entry_with_a_file(svc):
    assert "not registered" in svc.executor.authentication("g", True)["google"]["why"]
    svc.driver.google(provider=PROVIDER)
    assert "google" not in svc.executor.authentication("g") and svc.executor.authentication("g", True)["google"]["token"].count(".") == 2
    assert "google" not in svc.executor.authentication("k", True)
    svc.keep(files={"g": {"credentialFile": filed(b"{}")}})
    assert "google" not in svc.executor.authentication("g", True) and svc.driver.google()["subjects"] == {"h": "h"}
    with pytest.raises(Error, match="there is no authentication 'none'"):
        svc.executor.authentication("none")


def test_AUTH_39_what_is_watched_and_was_signed_is_signed_anew_and_nothing_else(svc, monkeypatch):
    identity = svc.service.authentications.identity
    svc.driver.google(provider=PROVIDER)
    svc.executor.authentication("g", True)
    with svc.client.stream("changes", names=["auth:g", "auth:h"]) as stream:
        monkeypatch.setattr(identity, "due", lambda entry: True)
        said = next(one["event"] for one in stream if "event" in one)
        assert said["changed"] == "auth:g" and said["version"] != stream.first["auth:g"]
        assert identity.number("h") is None  # nobody was given one
        monkeypatch.undo()
    until(lambda: svc.service.authentications.changes.followed() == set())


def test_AUTH_44_the_check_is_a_job_that_is_handed_what_a_mint_would_have(svc):
    said = svc.driver.google(check="g")
    assert (said["ok"], said["step"], said["status"]) == (False, "exchange", None) and "not registered" in said["said"] and svc.checks == []
    svc.driver.google(provider=PROVIDER)
    svc.says = {"ok": False, "step": "exchange", "status": 400, "said": "no"}
    assert svc.driver.google(check="g") == svc.says
    [(args, asked)] = svc.checks
    assert args == ["g"] and asked["entry"] == ENTRIES["g"] and asked["google"]["provider"] == PROVIDER
    for name, why in (("none", "there is no authentication 'none'"), ("k", "'k' is a api-key")):
        with pytest.raises(Error, match=why):
            svc.driver.google(check=name)


def test_AUTH_46_the_change_of_the_key_is_made_once_the_check_with_the_second_passed(svc):
    svc.driver.google(provider=PROVIDER)
    with pytest.raises(Error, match="no second signing key"):
        svc.driver.google(go_over="g")
    both = svc.driver.google(new_key=True)["key_sets"]
    with pytest.raises(Error, match="'k' is not on the sandbox's own identity"):
        svc.driver.google(go_over="k")
    svc.says = {"ok": False, "step": "exchange", "status": 400, "said": "no"}
    assert svc.driver.google(go_over="g") == svc.says and svc.driver.google()["key_sets"] == both
    svc.says = {"ok": True}
    assert svc.driver.google(go_over="g") == {"ok": True} and svc.driver.google()["key_sets"] == [both[1]]


def test_one_thing_is_asked_of_the_identity_at_a_time(svc):
    with pytest.raises(Error, match="one of provider, new_key"):
        svc.driver.google(new_key=True, check="g")


# --- the review of #568 ---------------------------------------------------------------------------------------------

def test_SEC_141_a_runs_executor_is_not_the_stacks_and_reads_nothing_though_its_run_is_open(svc, home, env):
    """Regression: the two were one kind of caller, so that plugin and agent code on a run's host side could read every authentication and have a token signed for any."""
    run = "0a1b2c-1a2b3c4d"
    svc.driver.open_run(run, dict(env))
    its = Client("credentials", token(home, f"executor@{run}"), env)
    svc.driver.google(provider=PROVIDER)
    for ask in (lambda: its.call("entered"), lambda: its.call("authentication", name="g", mint=True), lambda: its.stream("changes", names=["auth:g"])):
        with pytest.raises(Error, match=f"executor@{run} may not call") as e:
            ask()
        assert e.value.kind == "refused"
    with its.stream("jobs") as stream:  # as what it is, it is served
        assert stream.first is not None
    assert svc.service.authentications.identity.number("g") is None


def test_USR_05_a_token_signed_anew_for_who_asks_is_told_to_all_who_follow(svc, monkeypatch):
    """Regression: only the thread that signs told of it, and found nothing due any more."""
    monkeypatch.setattr(authentications, "LOOK", 600)
    identity = svc.service.authentications.identity
    svc.driver.google(provider=PROVIDER)
    svc.executor.authentication("g", True)
    for ask in (lambda: svc.executor.authentication("g", True), lambda: svc.driver.google(check="g")):
        with svc.client.stream("changes", names=["auth:g"]) as stream:
            value, when, number = identity.tokens["g"]
            identity.tokens["g"] = (value, when - 1900, number)  # it is due
            told = []
            threading.Thread(target=lambda: told.append(next(one["event"] for one in stream if "event" in one)), daemon=True).start()
            ask()
            until(lambda: told)
            assert told[0]["changed"] == "auth:g" and told[0]["version"] != stream.first["auth:g"]


def test_AUTH_39_a_read_of_the_storage_that_fails_ends_no_renewal(svc, monkeypatch, caplog):
    """Regression: the thread that signs ended with the first error, for as long as the service ran."""
    its, fails = svc.service.authentications, [2]
    svc.driver.google(provider=PROVIDER)
    svc.executor.authentication("g", True)
    own = its._own

    def once():
        if fails[0]:
            fails[0] -= 1
            raise OSError("the disk is away")
        return own()
    monkeypatch.setattr(its, "_own", once)
    first = its.identity.number("g")
    with svc.client.stream("changes", names=["auth:g"]):
        value, when, number = its.identity.tokens["g"]
        its.identity.tokens["g"] = (value, when - 1900, number)
        until(lambda: its.identity.number("g") != first)
    assert caplog.text.count("the disk is away") == 1


def test_AUTH_03_the_files_of_an_entry_go_with_it_and_follow_it_to_another_name(svc):
    """Regression: they stayed, in every export too, for whichever entry got that name next."""
    its = svc.service.authentications
    entries = {**ENTRIES, "app": {"type": "app", "appId": "1"}}
    svc.keep(entries=entries, files={"app": {"pemFile": filed(b"PEM")}, "k": {"pemFile": filed(b"K")}, "never-saved": {"pemFile": filed(b"N")}})
    assert set(authentications.exported(svc.service.store)["authentication-files"]) == {"app", "k"}, "a file that was uploaded for an entry that was never saved"
    note = its.held()["files"]["app"]["pemFile"]
    del entries["app"], entries["k"]
    svc.keep(entries={**entries, "renamed": {"type": "app", "appId": "1"}}, renamed={"app": "renamed"})
    assert its.held()["files"] == {"renamed": {"pemFile": note}}
    assert svc.executor.authentication("renamed")["files"] == {"pem": base64.b64encode(b"PEM").decode()}
    for name in ("app", "k", "never-saved"):
        assert svc.service.kept("blob.get", collection="authentication-files", key=[name, "pemFile"]) is None, name
    svc.keep(files={"another": {"pemFile": filed(b"NEW")}})
    svc.keep(entries={**entries, "another": {"type": "app", "appId": "1"}}, renamed={"renamed": "another"})
    assert svc.executor.authentication("another")["files"] == {"pem": base64.b64encode(b"NEW").decode()}, "one that was uploaded under the new name counts"
