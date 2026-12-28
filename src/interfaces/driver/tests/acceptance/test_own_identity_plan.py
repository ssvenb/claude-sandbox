"""Acceptance tests of what a run has of the sandbox's own identity at Google (REQUIREMENTS.md: USR-03, USR-12 to USR-14, AUTH-04; SECURITY.md: SEC-141): a run of a checkout of the test's own, whose plugin
`minter` logs what it is handed and mints with it by Google's own library, behind the stand-in for Google (tests/acceptance/own_identity.py). The credentials service's part: its test_own_identity.py."""
import base64
import json
import os
import time

import pytest

from acceptance import entered
from acceptance.google_stub import PROVIDER, STS
from acceptance.own_identity import claims
from acceptance.services import settings_of




def the_run(identity, **how):
    """A run to its end: the last look of its hook."""
    done = identity.run(**how)
    assert done.returncode == 0, f"exit {done.returncode}\n{done.said}"
    assert done.log, done.said
    return done.log[-1]


def test_USR_12_AUTH_04_a_run_mints_with_the_credential_of_the_sandboxs_identity(identity):
    """USR-12: the plan holds as the entry's credentialFile a Google credential of the type external_account that names the registered provider and, as the one file it takes its token from, the token signed for that
    entry, which lies there in the run's executor's container; Google's library mints the service account's token with the two, and with nothing else of the host."""
    account = identity.entry("vms")
    identity.enter()
    state = identity.registered()
    identity.google.grant(account, "vms")
    seen = the_run(identity, mint=True, auth="vms")
    got = seen["credentials"].get("vms")
    assert got, f"USR-12: no credentialFile of the entry in the run's plan: {sorted(seen['settings'])}"
    credential = json.loads(got["file"])
    assert credential["type"] == "external_account" and credential["audience"] == f"//iam.googleapis.com/{PROVIDER}" and credential["token_url"] == f"https://{STS}/v1/token", f"USR-12: {credential}"
    assert set(credential["credential_source"]) <= {"file", "format"} and got["token"], f"USR-12: its token is not in the file that it names: {credential['credential_source']}"
    assert claims(got["token"])["sub"] == "vms" and claims(got["token"])["iss"] == state["issuer"]
    assert seen["minted"]["vms"].startswith(f"ya29.{account}."), f"USR-12: {seen['minted']}"
    assert not {"GOOGLE_APPLICATION_CREDENTIALS", "CLOUDSDK_CONFIG"} & set(seen["env"]), f"USR-14: {seen['env']}"


@pytest.mark.parametrize("how", ["filled", "routes"])
def test_USR_12_a_setting_whose_fills_names_the_file_and_one_in_a_list_mint_too(identity, how):
    """USR-12: a setting whose `fills` names the credentialFile, whose variable then is the path of the credential (AUTH-04), and an entry of a list, which has no `fills`."""
    account = identity.entry("e")
    identity.enter()
    identity.registered()
    identity.google.grant(account, "e")
    seen = the_run(identity, mint=True, **({"filled": "e"} if how == "filled" else {"routes": [{"auth": "e"}]}))
    assert seen["minted"].get("e", "").startswith(f"ya29.{account}."), f"USR-12: {seen}"
    if how == "filled":
        at = seen["env"].get("MINTER_FILLED_FILE", "")
        assert at.endswith("/auth-files/e/credential") and seen["env"]["MINTER_FILLED_ACCOUNT"] == account, f"AUTH-04: {seen['env']}"


def test_USR_12_SEC_141_the_run_has_the_signed_tokens_of_what_it_mints_with_and_of_no_other_entry(identity):
    """SEC-141, USR-03: of three entries on the sandbox's identity the run's settings name one to mint with, one for its account's name alone (its `fills` names no file) and one not at all: the first has a token
    signed, the second is in the plan without, nothing is signed for it, and the third is nowhere in the plan."""
    for name in ("minted", "attached", "unnamed"):
        identity.google.grant(identity.entry(name), name)
    identity.enter()
    identity.registered()
    seen = the_run(identity, auth="minted", attached="attached")
    assert set(seen["credentials"]) == {"minted"}, f"SEC-141: {sorted(seen['settings'])}"
    assert set(json.loads(seen["settings"]["auth.json"])) == {"tok", "minted", "attached"}, "USR-03"
    assert seen["env"].get("MINTER_ACCOUNT") == "attached@p.iam.gserviceaccount.com"
    signed = [text for text in seen["settings"].values() if text and "eyJ" in text]
    assert "unnamed" not in json.dumps(seen["settings"]) and all(claims(t.strip())["sub"] == "minted" for t in signed), f"SEC-141: {seen['settings'].keys()}"


def test_USR_12_an_uploaded_file_is_the_runs_credential_with_nothing_registered(identity):
    """USR-12, AUTH-04: an entry with an uploaded credentialFile has that one, byte for byte, in the plan, whether or not a provider is registered, and mints with it."""
    key = identity.google.key_file("k@p.iam.gserviceaccount.com")
    identity.entry("filed", "k@p.iam.gserviceaccount.com", key)
    identity.enter()
    seen = the_run(identity, mint=True, auth="filed")
    assert json.loads(seen["credentials"]["filed"]["file"]) == key
    assert seen["minted"]["filed"].startswith("ya29.k@p.iam.gserviceaccount.com.") and not identity.google.exchanges, seen["minted"]
    identity.registered()
    assert json.loads(the_run(identity, auth="filed")["credentials"]["filed"]["file"]) == key


@pytest.mark.parametrize("why", ["nothing is registered", "its name can be no subject"])
@pytest.mark.parametrize("trap", ["nothing else", "the host's own"])
def test_USR_14_an_entry_without_a_credential_stops_the_runs_start_naming_both_ways(identity, why, trap):
    """USR-14: an entry to mint with has no credentialFile, and either no provider is registered or nothing is signed for its name: the run stops with status 1, before any container of it, naming the authentication and
    the two ways to set it right in the menu General; a login in gcloud's directory, a file that GOOGLE_APPLICATION_CREDENTIALS names and a metadata server are not looked at."""
    name = "e" if why == "nothing is registered" else "e" * 128
    identity.entry(name, "sa@p.iam.gserviceaccount.com")
    if trap == "the host's own":
        login = identity.home / ".config/gcloud/application_default_credentials.json"
        login.parent.mkdir(parents=True)
        login.write_text(json.dumps(identity.google.login_file()))
        identity.sb.env.update(GOOGLE_APPLICATION_CREDENTIALS=str(login), CLOUDSDK_CONFIG=str(login.parent), GCE_METADATA_HOST="169.254.169.254")
    identity.enter()
    if why != "nothing is registered":
        identity.registered()
    done = identity.run(auth=name)
    assert done.returncode == 1, f"USR-14: exit {done.returncode}\n{done.said}"
    assert not done.log and not done.created, f"USR-14: a stage of the run ran: {done.log}"
    said = done.said.lower()
    assert name in done.said and "general" in said and "register" in said and "credential file" in said, f"USR-14: {done.said}"
    assert not identity.google.seen, f"USR-14: Google was asked: {identity.google.seen}"


def test_USR_14_an_entry_that_is_not_minted_with_needs_no_credential(identity):
    """USR-14, USR-12: a setting whose `fills` takes the account's name alone starts a run with nothing registered."""
    identity.entry("attached")
    identity.enter()
    seen = the_run(identity, attached="attached")
    assert seen["env"]["MINTER_ACCOUNT"] == "attached@p.iam.gserviceaccount.com" and not seen["credentials"]


def test_USR_13_an_open_run_mints_after_its_token_is_signed_anew_and_every_other_file_stays(identity, faketime):
    """USR-13: 31 and 62 minutes on by the services' clock another token lies at its place in the run's plan within 12 s of being signed, so that a mint goes by one that has not ended; the entry's credential, the
    authentications and an uploaded file stay as they were at the start, though the entry and the file have been changed since."""
    account = identity.entry("e")
    before = identity.google.key_file("filed@p.iam.gserviceaccount.com")
    identity.entry("filed", credential=before)
    identity.services.extra.update(faketime.env)
    identity.services.restart()
    identity.enter()
    identity.registered()
    identity.google.grant(account, "e")
    proc = identity.run(popen=True, auth="e", routes=[{"auth": "filed"}])
    try:
        first = identity.until(lambda one: one["credentials"].get("e", {}).get("token"), 60, "USR-12: the run has no signed token")
        (settings_of(identity.sb) / "auth-files/filed/credential").write_text(json.dumps(identity.google.key_file("filed@p.iam.gserviceaccount.com")))
        identity.entry("e", "changed@p.iam.gserviceaccount.com")
        identity.enter()
        tokens = [first["credentials"]["e"]["token"]]
        for ahead in ("+31m", "+62m"):
            faketime.set(ahead)
            one = identity.until(lambda one: one["credentials"]["e"]["token"] not in (None, *tokens), 45, f"USR-13: no other token at {ahead}")
            tokens.append(one["credentials"]["e"]["token"])
        last = identity.looked()[-1]
        assert last["credentials"]["e"]["file"] == first["credentials"]["e"]["file"], "USR-13: the credential itself is another"
        assert {k: v for k, v in last["settings"].items() if v not in tokens} == {k: v for k, v in first["settings"].items() if v not in tokens}, "USR-13: another file of the plan has changed"
        assert json.loads(last["credentials"]["filed"]["file"]) == before
    finally:
        identity.let_go(proc)


@pytest.mark.parametrize("what", ["removed", "given a file of its own"])
def test_USR_13_an_entry_that_can_be_signed_for_no_more_does_not_keep_the_others_of_the_run_from_being_renewed(identity, faketime, what):
    """USR-13: an open run mints with three entries on the sandbox's own identity; the second is removed, or gets a credential file: 31 and 62 minutes on the first and the third have another token each, and the run mints with them."""
    names = ("first", "middle", "third")
    for name in names:
        identity.google.grant(identity.entry(name), name)
    identity.services.extra.update(faketime.env)
    identity.services.restart()
    identity.enter()
    identity.registered()
    proc = identity.run(popen=True, routes=[{"auth": name} for name in names])
    try:
        seen = identity.until(lambda one: all(one["credentials"].get(name, {}).get("token") for name in names), 60, "USR-12: the run has not the three signed tokens")
        if what == "removed":
            kept = entered.ok(entered.authentications(identity.home, read="auth"))["config"]
            entered.ok(entered.authentications(identity.home, save="auth", value={name: entry for name, entry in kept.items() if name != "middle"}))
        else:
            key = json.dumps(identity.google.key_file("middle@p.iam.gserviceaccount.com")).encode()
            entered.ok(entered.authentications(identity.home, file=["middle", "credentialFile"], data=base64.b64encode(key).decode()))
        had = {name: {seen["credentials"][name]["token"]} for name in ("first", "third")}
        for ahead in ("+31m", "+62m"):
            faketime.set(ahead)
            for name, tokens in had.items():
                one = identity.until(lambda one, name=name, tokens=tokens: one["credentials"][name]["token"] not in (None, *tokens), 45, f"USR-13: {name} has no other token at {ahead}, with `middle` {what}")
                tokens.add(one["credentials"][name]["token"])
    finally:
        identity.let_go(proc)


def test_USR_13_what_was_signed_while_the_sandbox_service_was_away_reaches_the_run_once_it_is_back(identity, faketime):
    """USR-13, USR-09: the sandbox service is stopped as the token is signed anew: the run that went on has the new one within 12 s of the service's return."""
    account = identity.entry("e")
    identity.services.extra.update(faketime.env)
    identity.services.restart()
    identity.enter()
    identity.registered()
    identity.google.grant(account, "e")
    proc = identity.run(popen=True, auth="e")
    try:
        first = identity.until(lambda one: one["credentials"].get("e", {}).get("token"), 60, "USR-12: the run has no signed token")["credentials"]["e"]["token"]
        identity.services.sandbox.kill()
        faketime.set("+40m")
        time.sleep(3)
        identity.services.sandbox.start()
        identity.until(lambda one: one["credentials"]["e"]["token"] not in (None, first), 25, "USR-13: the run has the token of before the service was away")
    finally:
        identity.let_go(proc)


def test_SEC_141_no_signed_token_reaches_the_agents_container(identity):
    """SEC-141, SEC-09: the agent's container of a run that mints has neither a signed token nor the credential: not in its environment, nor in what is mounted into it."""
    account = identity.entry("e")
    identity.enter()
    identity.registered()
    identity.google.grant(account, "e")
    done = identity.run(auth="e")
    assert done.returncode == 0, done.said
    token = done.log[-1]["credentials"].get("e", {}).get("token")
    assert token, "USR-12: the run has no signed token"
    from support.harness import FakeDocker
    from acceptance.services import agents_creates
    [create] = agents_creates(FakeDocker(identity.sb.tmp / "fake-docker").calls())
    assert token not in json.dumps(create) and "external_account" not in json.dumps(create) and token not in json.dumps(done.seen)
    for bind in create[2]["HostConfig"].get("Binds") or []:
        source = bind.split(":")[0]
        texts = [open(os.path.join(at, f), errors="replace").read() for at, _, files in os.walk(source) for f in files] if source.startswith("/") and os.path.isdir(source) else []
        assert not [t for t in texts if token in t], f"SEC-141: a signed token lies in {bind}"
