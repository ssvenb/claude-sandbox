"""Acceptance tests of the sandbox as its own identity provider for Google (REQUIREMENTS.md: AUTH-37 to AUTH-40, AUTH-43 to AUTH-46; SECURITY.md: SEC-140, SEC-141): what the credentials service
keeps, shows, signs and refuses, asked as a driver asks it (its op `google`, entered.py), and what the stand-in for Google (google_stub.py) is presented with. What a run is handed: the driver
interface's test_own_identity_plan.py. Whether Google itself takes any of it only a person can try (ASM-40, ASM-41)."""
import base64
import contextlib
import json
import re
import time

import pytest

from acceptance import entered
from acceptance.google_stub import IAM, OAUTH, OF_THE_HOST, PROVIDER, STS, external
from acceptance.own_identity import claims, header, public
from acceptance.services import STATE, Daemon, ask, greeted, address_of, holds, service_run, token, until

ISSUER = re.compile(r"https://[0-9a-f]{32}\.claude-sandbox\.invalid")
RUN = "0a1b2c-1a2b3c4d"


def number(text: str) -> int:
    return int.from_bytes(base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)))


# --- the key and the issuer (AUTH-37) ---------------------------------------------------------------------------------

def test_AUTH_37_a_signing_key_and_an_issuer_are_made_once_and_stay(identity):
    """AUTH-37: with nothing done, there is one key, RSA of 2048 bits, and the issuer `https://<32 hexadecimal digits>.claude-sandbox.invalid`; both are the same after the service was started again.
    SEC-140: the key set shown is a JSON Web Key Set, each key with its number and for signing by RS256."""
    first = identity.state()
    assert ISSUER.fullmatch(first["issuer"]), f"AUTH-37: the issuer is {first['issuer']!r}"
    assert len(first["key_sets"]) == 1 and len(first["key_sets"][0]["keys"]) == 1, f"AUTH-37: {first['key_sets']}"
    [key] = first["key_sets"][0]["keys"]
    assert key["kty"] == "RSA" and key["kid"] and key.get("alg") == "RS256" and key.get("use") == "sig", f"AUTH-37: {key}"
    assert number(key["n"]).bit_length() == 2048, f"AUTH-37: a key of {number(key['n']).bit_length()} bits"
    identity.services.restart()
    after = identity.state()
    assert (after["issuer"], after["key_sets"]) == (first["issuer"], first["key_sets"]), f"AUTH-37: after a restart {after}, before {first}"


def test_AUTH_37_another_sandbox_has_another_key_and_another_issuer(identity, home):
    """AUTH-37: the issuer's digits are drawn at random and the key is made on the machine: two sandboxes have neither in common."""
    one = identity.state()
    identity.services.daemon.stop()  # whose address the other's service takes
    other = Daemon(home).start()
    try:
        two = entered.ok(entered.google(home), "AUTH-37")
    finally:
        other.stop()
    assert one["issuer"] != two["issuer"] and one["key_sets"][0]["keys"][0]["n"] != two["key_sets"][0]["keys"][0]["n"], f"AUTH-37: {one}, {two}"


# --- the registered provider (AUTH-38) ------------------------------------------------------------------------------

def test_AUTH_38_from_the_providers_name_on_each_google_entry_without_a_file_is_on_the_sandboxs_identity(identity):
    """AUTH-38: before a provider's name is saved no entry is on the sandbox's own identity; from then on each of the type gcp-service-account without a credentialFile in place is, and one with a
    file is not, nor one of another type; the name is there after a restart. An uploaded file takes its entry out, its removal back in."""
    identity.entry("own")
    identity.entry("filed", credential=identity.google.key_file("filed@p.iam.gserviceaccount.com"))
    identity.enter()
    before = identity.state()
    assert before["provider"] is None and not before["subjects"], f"AUTH-38: with no provider saved: {before}"
    assert identity.registered()["provider"] == PROVIDER
    assert identity.state()["subjects"] == {"own": "own"}, "AUTH-38, AUTH-40"
    identity.services.restart()
    after = identity.state()
    assert after["provider"] == PROVIDER and after["subjects"] == {"own": "own"}, f"AUTH-38: after a restart {after}"
    entered.ok(entered.authentications(identity.home, remove="file:filed/credentialFile"), "USR-19")
    assert set(identity.state()["subjects"]) == {"own", "filed"}, "AUTH-38: the entry whose file was removed is not on the sandbox's identity"


@pytest.mark.parametrize("name, wrong", [
    ("projects/my-project/locations/global/workloadIdentityPools/claude-sandbox/providers/sandbox", "my-project"),
    ("projects/123456789012/locations/europe-west1/workloadIdentityPools/claude-sandbox/providers/sandbox", "europe-west1"),
    ("projects/123456789012/locations/global/workloadIdentityPools/claude-sandbox", "providers"),
    ("projects/123456789012/locations/global/workloadIdentityPools//providers/sandbox", "workloadIdentityPools"),
    ("projects/123456789012/locations/global/workloadIdentityPools/claude-sandbox/providers/sandbox/more", "more"),
    ("//iam.googleapis.com/projects/123456789012/locations/global/workloadIdentityPools/claude-sandbox/providers/sandbox", "iam.googleapis.com"),
    ("", "projects"),
], ids=["the project's ID", "another place", "no provider", "an empty pool", "something after it", "an address", "nothing"])
def test_AUTH_38_a_name_that_is_no_providers_is_refused_naming_what_is_wrong_and_the_one_before_stays(identity, name, wrong):
    """AUTH-38: a name of another form, the project's ID in the place of its number among them, is refused, naming the part that is wrong, and what was saved is kept."""
    identity.registered()
    error = entered.error(entered.google(identity.home, provider=name), "AUTH-38")
    assert error["kind"] == "bad_request" and wrong in error["message"], f"AUTH-38: {name!r} is refused with {error}"
    assert identity.state()["provider"] == PROVIDER


# --- the token (AUTH-39, AUTH-40), as Google is presented with it --------------------------------------------------------

def test_AUTH_39_AUTH_44_the_check_presents_google_with_a_token_of_the_form_it_takes(identity):
    """AUTH-39: a JSON Web Token by RS256 that names the signing key, with the issuer, the registered provider as its audience, the entry's own subject, a time of issue 60 s before it was signed, and an
    end 1 h after. AUTH-44: with it the check has Google give an access token for the entry's service account, and says that it did, showing nothing of a token."""
    account = identity.entry("vms")
    identity.enter()
    state = identity.registered()
    identity.google.grant(account, "vms")
    at = time.time()
    said = identity.check("vms")
    assert said.get("ok") is True, f"AUTH-44: {said}; Google: {identity.google.exchanges}"
    [one] = identity.google.exchanges[-1:]
    assert header(one["token"]) == {**header(one["token"]), "alg": "RS256", "kid": public(state)[0][0]}
    got = claims(one["token"])
    assert (got["iss"], got["sub"], got["aud"]) == (state["issuer"], "vms", f"https://iam.googleapis.com/{PROVIDER}"), f"AUTH-39: {got}"
    assert -3 <= at - 60 - got["iat"] <= 3, f"AUTH-39: issued {at - got['iat']:.0f} s before it was signed, not 60"
    assert 3537 <= got["exp"] - at <= 3603, f"AUTH-39: it ends {got['exp'] - at:.0f} s after it was signed"
    assert [(a["account"], a["by"].rpartition("/")[2]) for a in identity.google.access] == [(account, "vms")], f"AUTH-44: {identity.google.access}"
    assert "eyJ" not in json.dumps(said) and "ya29." not in json.dumps(said) and "federated." not in json.dumps(said), f"AUTH-44: it shows something of a token: {said}"


def test_AUTH_40_each_entrys_token_is_of_its_own_subject_and_worth_nothing_for_anothers_account(identity):
    """AUTH-40: the subject is the entry's name and that of no other: where Google let `one` alone act as the account of one, the entry `two`, which names the same account, is not given its token, and the
    check says so at the service account's step, with Google's HTTP status and its words."""
    account = identity.entry("one")
    identity.entry("two", account)
    identity.enter()
    identity.registered()
    identity.google.grant(account, "one")
    assert identity.check("one").get("ok") is True
    said = identity.check("two")
    assert said.get("ok") is False and said.get("step") == "service account" and said.get("status") == 403, f"AUTH-44: {said}"
    assert "Permission 'iam.serviceAccounts.getAccessToken' denied on resource (or it may not exist)." in said["said"] and "PERMISSION_DENIED" in said["said"], f"AUTH-44: not Google's words: {said}"
    assert set(identity.google.subjects()) == {"one", "two"}


def test_AUTH_40_for_an_entry_whose_name_can_be_no_subject_nothing_is_signed(identity):
    """AUTH-40: a name of 127 characters is a subject; of one of 128 there is none: the state says so, Google is presented with nothing, and the check says that the entry needs another name or a
    credential file of its own."""
    good, bad = "a" * 127, "b" * 128
    for name in (good, bad):
        identity.entry(name, "sa@p.iam.gserviceaccount.com")
    identity.enter()
    identity.registered()
    identity.google.grant("sa@p.iam.gserviceaccount.com", good)
    assert identity.state()["subjects"] == {good: good, bad: None}, "AUTH-40"
    assert identity.check(good).get("ok") is True
    said, before = entered.google(identity.home, check=bad), len(identity.google.exchanges)
    assert "ok" not in said or said["ok"].get("ok") is False, f"AUTH-40: {said}"
    assert "name" in json.dumps(said) and "file" in json.dumps(said), f"AUTH-40: it does not say what the entry needs: {said}"
    assert len(identity.google.exchanges) == before and bad not in identity.google.subjects(), "AUTH-40: a token was signed for it"


# --- an uploaded credential (AUTH-43) -------------------------------------------------------------------------------------

@pytest.mark.parametrize("what", OF_THE_HOST)
def test_AUTH_43_a_credential_that_rests_on_the_host_is_refused_naming_what_and_the_one_before_stays(identity, what):
    """AUTH-43: a credential whose token comes from a file, a certificate, a program or an address of the host's loopback, or that is of a type that is none of the three, is refused as it is uploaded, naming
    that, and saying that the sandbox's own identity needs no file; the file there was stays."""
    before = identity.google.key_file("filed@p.iam.gserviceaccount.com")
    identity.entry("filed", credential=before)
    identity.enter()
    credential, named = OF_THE_HOST[what]
    error = entered.error(entered.authentications(identity.home, file=["filed", "credentialFile"], data=base64.b64encode(json.dumps(credential).encode()).decode()), "AUTH-43")
    assert named in error["message"], f"AUTH-43: {what}: what it rests on is not named: {error}"
    assert "own identity" in error["message"], f"AUTH-43: it does not say that the sandbox's own identity needs no file: {error}"
    kept = entered.store(identity.home, "credentials").ask("blob.get", {"collection": "authentication-files", "key": ["filed", "credentialFile"]}) \
        or entered.store(identity.home, "credentials").ask("blob.get", {"collection": "authentication-files", "key": ["filed", "credential"]})
    assert json.loads(kept) == before, "AUTH-43: what was there is not kept"


@pytest.mark.parametrize("text", [b"-----BEGIN PRIVATE KEY-----\nk\n", b"[1, 2]", b"\xff\xfe"], ids=["a PEM", "a list", "no text"])
def test_AUTH_43_what_is_no_json_object_is_refused(identity, text):
    """AUTH-43: a credentialFile is a JSON object."""
    identity.entry("filed")
    identity.enter()
    error = entered.error(entered.authentications(identity.home, file=["filed", "credentialFile"], data=base64.b64encode(text).decode()), "AUTH-43")
    assert "own identity" in error["message"], f"AUTH-43: {error}"


@pytest.mark.parametrize("kind", ["service_account", "authorized_user", "external_account"])
def test_AUTH_43_a_credential_that_needs_nothing_of_the_host_is_taken_and_told_by_its_kind(identity, kind):
    """AUTH-43: a service account's key, a login file, and a federated credential that gets its token from a web address are taken; AUTH-20: the file is there from then on, in the place of the one before."""
    made = {"service_account": lambda: identity.google.key_file("filed@p.iam.gserviceaccount.com"), "authorized_user": identity.google.login_file,
            "external_account": lambda: external({"url": "https://tokens.example.com/subject", "headers": {"Metadata": "True"}})}[kind]()
    identity.entry("filed", credential=identity.google.key_file("before@p.iam.gserviceaccount.com"))
    identity.enter()
    entered.ok(entered.authentications(identity.home, file=["filed", "credentialFile"], data=base64.b64encode(json.dumps(made).encode()).decode()), "AUTH-43")
    there = entered.ok(entered.authentications(identity.home, read="auth"), "USR-19")["files"]["filed"]["credentialFile"]
    assert there["size"] == len(json.dumps(made)) and there["kind"], f"AUTH-20: {there}"
    identity.registered()
    assert "filed" not in identity.state()["subjects"], "AUTH-38: an entry with a file of its own is on the sandbox's identity"


# --- the check (AUTH-44) ---------------------------------------------------------------------------------------------------------

def test_AUTH_44_the_check_says_at_which_step_google_refused_with_its_status_and_words(identity):
    """AUTH-44: the exchange of the signed token refused (a provider that Google has not; the key set there another's; another issuer) is shown as that step, with the HTTP status and the error and its description word for word."""
    account = identity.entry("e")
    identity.enter()
    state, google = identity.registered(), identity.google
    google.grant(account, "e")
    for spoil, words in ((lambda: google.providers.clear(), ("invalid_target", "because the pool or provider is disabled or deleted or because it doesn't exist")),
                         (lambda: google.register("https://another.claude-sandbox.invalid", state["key_sets"][0]), ("invalid_grant", "does not match the expected ones: https://another.claude-sandbox.invalid")),
                         (lambda: google.register(state["issuer"], {"keys": [{**state["key_sets"][0]["keys"][0], "kid": "another"}]}), ("invalid_grant", "is not in the provider's key set"))):
        spoil()
        said = identity.check("e")
        assert said.get("ok") is False and said.get("step") == "exchange" and said.get("status") == 400, f"AUTH-44: {said}"
        assert all(w in said["said"] for w in words), f"AUTH-44: not Google's words {words}: {said}"


def test_AUTH_44_an_uploaded_credentials_own_refusal_is_a_step_of_its_own(identity):
    """AUTH-44: the credential that a run would have, an uploaded one: a key of the account itself works, with no exchange of a signed token and no one acting as anybody; a login that Google refuses ends the check
    at the credential's own token; a login that may not act as the service account, at the service account's."""
    google = identity.google
    identity.entry("key", "key@p.iam.gserviceaccount.com", google.key_file("key@p.iam.gserviceaccount.com"))
    identity.entry("ended", credential={**google.login_file(), "refresh_token": "1//ended"})
    identity.entry("stranger", credential=google.login_file())
    identity.enter()
    assert identity.check("key").get("ok") is True, "AUTH-44: with nothing registered an uploaded key works"
    assert not google.exchanges and [(a["account"], a["by"]) for a in google.access] == [("key@p.iam.gserviceaccount.com",) * 2]
    said = identity.check("ended")
    assert (said.get("ok"), said.get("step"), said.get("status")) == (False, "credential", 400) and "Token has been expired or revoked." in said["said"], f"AUTH-44: {said}"
    said = identity.check("stranger")
    assert (said.get("ok"), said.get("step"), said.get("status")) == (False, "service account", 403) and "iam.serviceAccounts.getAccessToken" in said["said"], f"AUTH-44: {said}"


@pytest.mark.parametrize("host, step", [(STS, "exchange"), (IAM, "service account")])
def test_AUTH_44_a_google_that_does_not_answer_is_said_within_60_s(identity, host, step):
    """AUTH-44: Google does not answer: said within 60 s, with the step and why; there is no HTTP status."""
    account = identity.entry("e")
    identity.enter()
    identity.registered()
    identity.google.grant(account, "e")
    identity.google.away.add(host)
    began = time.monotonic()
    said = entered.google(identity.home, check="e")
    assert time.monotonic() - began < 62, f"AUTH-44: answered after {time.monotonic() - began:.0f} s"
    said = entered.ok(said, "AUTH-44")
    assert said.get("ok") is False and said.get("step") == step and said.get("status") is None and said.get("said", "").strip(), f"AUTH-44: {said}"


def test_AUTH_44_the_check_of_what_there_is_not_is_refused(identity):
    """AUTH-44: an entry there is not, and one of another type, have no check; with no provider registered an entry without a file has nothing to be checked with, which is said."""
    identity.entry("e")
    identity.enter()
    for name in ("nobody", "tok"):
        error = entered.error(entered.google(identity.home, check=name), "AUTH-44")
        assert name in error["message"], error
    said = entered.google(identity.home, check="e")
    assert said.get("ok", {}).get("ok") is not True and "regist" in json.dumps(said).lower(), f"AUTH-44, USR-14: {said}"
    assert not identity.google.exchanges


# --- another key (AUTH-45, AUTH-46) --------------------------------------------------------------------------------------------

def test_AUTH_45_a_second_key_is_shown_beside_the_first_which_signs_on(identity):
    """AUTH-45: a new signing key: from then on two key sets are shown, the one with both public halves, then the one with the new half alone; it signs with the first still, also after a restart; asked again, another
    second key takes the place of the second."""
    account = identity.entry("e")
    identity.enter()
    first = public(identity.registered())[0][0]
    identity.google.grant(account, "e")
    two = public(identity.new_key())
    assert len(two) == 2 and len(two[0]) == 2 and first in two[0] and two[1] == [k for k in two[0] if k != first], f"AUTH-45: {two}"
    identity.services.restart()
    assert public(identity.state()) == two, "AUTH-45: after a restart"
    assert identity.check("e").get("ok") is True and header(identity.google.exchanges[-1]["token"])["kid"] == first, "AUTH-45: it does not sign with the first"
    again = public(identity.new_key())
    assert first in again[0] and len(again[0]) == 2 and again[1] != two[1], f"AUTH-45: asked again {again}, before {two}"


def test_AUTH_46_the_second_key_takes_over_once_google_took_a_token_of_it(identity):
    """AUTH-46: with both halves at Google: the check is made with a token signed with the second key; Google gives an access token: the first key is gone, one key set is left, with the new half alone, and what
    is signed from then on is signed with it, after a restart too."""
    account = identity.entry("e")
    identity.enter()
    state = identity.registered()
    identity.google.grant(account, "e")
    both, new = identity.new_key()["key_sets"]
    identity.google.register(state["issuer"], both)
    [second] = [k["kid"] for k in new["keys"]]
    assert identity.go_over("e").get("ok") is True
    assert header(identity.google.exchanges[-1]["token"])["kid"] == second, "AUTH-46: the check was not made with the second key"
    assert identity.state()["key_sets"] == [new], f"AUTH-46: {public(identity.state())}"
    identity.google.register(state["issuer"], new)
    identity.services.restart()
    assert identity.state()["key_sets"] == [new] and identity.check("e").get("ok") is True and header(identity.google.exchanges[-1]["token"])["kid"] == second


def test_AUTH_46_where_google_does_not_take_the_second_key_nothing_changes(identity):
    """AUTH-46: Google has the first key alone, or the second but no right for the entry: both keys stay, the first signs on, and what Google said is shown. AUTH-45: with the new half alone at Google, what the first
    signs is taken no more, and going over puts it right."""
    account = identity.entry("e")
    identity.enter()
    state = identity.registered()
    identity.google.grant(account, "e")
    both, new = identity.new_key()["key_sets"]
    first = public(state)[0][0]
    said = identity.go_over("e")
    assert (said.get("ok"), said.get("step"), said.get("status")) == (False, "exchange", 400) and "is not in the provider's key set" in said["said"], f"AUTH-46: {said}"
    identity.google.register(state["issuer"], both)
    identity.google.granted.clear()
    said = identity.go_over("e")
    assert (said.get("ok"), said.get("step"), said.get("status")) == (False, "service account", 403), f"AUTH-46: {said}"
    assert identity.state()["key_sets"] == [both, new], "AUTH-46: the keys are not both kept"
    identity.google.grant(account, "e")
    assert identity.check("e").get("ok") is True and header(identity.google.exchanges[-1]["token"])["kid"] == first, "AUTH-46: the first does not sign on"
    identity.google.register(state["issuer"], new)
    assert identity.check("e").get("ok") is False, "the check itself: Google still takes the first key"
    assert identity.go_over("e").get("ok") is True and identity.check("e").get("ok") is True


def test_AUTH_46_without_a_second_key_or_with_an_entry_that_has_a_file_there_is_nothing_to_go_over_with(identity):
    """AUTH-46: it is the change to a second key, by an entry on the sandbox's own identity."""
    identity.entry("own")
    identity.entry("filed", credential=identity.google.key_file("filed@p.iam.gserviceaccount.com"))
    identity.enter()
    before = identity.registered()["key_sets"]
    entered.error(entered.google(identity.home, go_over="own"), "AUTH-46")
    assert identity.state()["key_sets"] == before
    identity.new_key()
    error = entered.error(entered.google(identity.home, go_over="filed"), "AUTH-46")
    assert "filed" in error["message"], error


# --- who gets what (SEC-140, SEC-141) ---------------------------------------------------------------------------------------------

def private_words(home) -> list:
    """What of the private halves that are kept a leak would show: each long text of the record `signing` but the public halves and the issuer."""
    record = entered.store(home, "credentials").ask("record.list", {"collection": "signing"})
    assert record, "AUTH-37: the storage port's collection `signing` of the credentials service is empty"
    found, looking = [], [r["value"] for r in record]
    while looking:
        one = looking.pop()
        looking += one.values() if isinstance(one, dict) else one if isinstance(one, list) else []
        if isinstance(one, str) and "PRIVATE KEY" in one:
            found += [line for line in one.splitlines() if len(line) == 64][2:]  # past what the public half has too
        elif isinstance(one, dict) and "d" in one:
            found += [one[part] for part in ("d", "p", "q") if part in one]
    assert found, "the check itself: no private half found in the record `signing`: neither PEM nor a JSON Web Key"
    return found


def test_SEC_140_the_private_half_leaves_the_credentials_service_nowhere(identity):
    """SEC-140: no answer of the service holds a private half (the state, the second key made, the authentications), nor does what the services and the stack's executor say on their diagnostics, nor any file of
    the home but those of the credentials service, with a run that mints open meanwhile."""
    account = identity.entry("e")
    identity.enter()
    identity.registered()
    identity.google.grant(account, "e")
    proc = identity.run(popen=True, auth="e")
    try:
        identity.until(lambda one: one["credentials"].get("e"), 60, "USR-12: the run has no credential")
        said = json.dumps([identity.new_key(), identity.state(), identity.check("e"), entered.authentications(identity.home, read="auth")])
        words = private_words(identity.home)
        said += "".join(p.said() for p in identity.services.processes) + json.dumps(identity.looked())
        assert not [w for w in words if holds(said, w)], "SEC-140: a private half is answered, logged or in the plan"
        mine = identity.home / STATE / "credentials"
        leaks = [str(f) for f in identity.home.rglob("*") if f.is_file() and not f.is_relative_to(mine) and any(w.encode() in f.read_bytes() for w in words)]
        assert not leaks, f"SEC-140: a private half lies in {leaks}"
    finally:
        identity.let_go(proc)


def test_SEC_140_SEC_141_SEC_147_the_signing_is_the_stacks_executors_alone_to_ask_for_and_by_an_entrys_name_alone(identity):
    """SEC-141, SEC-147: whoever else asks the credentials service with any op of its that is not theirs is refused, and the driver, which may ask for much, is answered with no signed token. SEC-140: no op takes a
    subject, an audience, a time or a text to sign."""
    identity.entry("e")
    identity.enter()
    identity.registered()
    with greeted(address_of(identity.home, "credentials"), token(identity.home, "driver")) as w:
        ops = w.call("hello")["ok"]["ops"]
    assert {"google", "settings"} <= set(ops), f"AUTH-37, USR-19: the credentials service has the ops {sorted(ops)}"
    assert ops["google"]["callers"] == ["driver"] and ops["settings"]["callers"] == ["driver"], f"SEC-141: {ops['google']}, {ops['settings']}"
    named = {(op, arg) for op, of in ops.items() for arg in of["args"] if re.search(r"^(sub|subject|aud|audience|iat|exp|claims?|payload|text)$", arg)}
    assert not named, f"SEC-140: what is signed is the caller's to say: {named}"
    said = [ask(identity.home, op, args, None, "credentials") for op, args in (("google", {}), ("google", {"check": "e"}), ("settings", {"read": "auth"}))]
    assert "eyJ" not in json.dumps(said), "SEC-126: a driver is answered with a signed token"


# What hands out what the user has entered, or a token signed for it: the stack's executor's, but for the first two, which are the driver's. {a service, as services.py names it: [(an op, its args)]}
HANDS_OUT = {"credentials": [("google", {"check": "own"}), ("settings", {"read": "auth"}), ("entered", {}), ("changes", {"names": ["auth:others"]}), *(("authentication", {"name": name, "mint": mint}) for name in ("own", "others") for mint in (False, True))],
             "sessions": [("settings", {"read": "project:project"}), ("entered", {}), ("changes", {"names": ["project:project"]})]}
EVERYBODYS = {"hello", "ping"}  # SVC-15: any caller's
THE_DRIVERS = {"google", "settings"}  # which answer with no secret (SEC-126)


@contextlib.contextmanager
def an_open_run(identity):
    """A run that mints with the entry `own`, one of two on the sandbox's own identity, open: its id on the services."""
    for name in ("own", "others"):
        identity.google.grant(identity.entry(name), name)
    identity.enter()
    identity.registered()
    proc = identity.run(popen=True, auth="own")
    try:
        identity.until(lambda one: one["credentials"].get("own"), 60, "USR-12: the run has no credential")
        run = service_run(identity.sb.env["RUN_ID"])
        for service in HANDS_OUT:
            said = ask(identity.home, "job", {"id": "none"}, f"executor@{run}", service)  # what an executor of a run that is open may ask; else SVC-31 refuses it, whatever it asks
            assert said.get("error", {}).get("kind") != "refused", f"the check itself: the run {run} is not open on {service}: {said}"
        yield run
    finally:
        identity.let_go(proc)


def test_SEC_141_SEC_147_USR_03_SVC_33_no_caller_of_an_open_run_is_handed_what_the_user_has_entered(identity):
    """SEC-141, SEC-147, USR-03, SVC-33: each op that hands out what the user has entered declares the stack's executor alone its caller, and the driver is refused it too. While a run is open: its executor, whose token the host code of its plugins and agent can read, its plugin, its agent, its container, one beside it and a session's holder, and a plugin's and an agent's code without a run, ask for what the services keep of the settings and
    the authentications, for what changed of it, and for an entry with a token signed for it, one that the run names and one that it does not: each is refused, naming the caller. The stack's executor is answered."""
    with an_open_run(identity) as run:
        wrong = []
        for service, asks in HANDS_OUT.items():
            with greeted(address_of(identity.home, service), token(identity.home, "driver")) as w:
                ops = w.call("hello")["ok"]["ops"]
            for op, args in ((op, args) for op, args in asks if op not in THE_DRIVERS):
                if ops[op]["callers"] != ["stack-executor"]:
                    wrong.append(f"{op} of {service} declares {ops[op]['callers']}")
                if (said := ask(identity.home, op, args, "driver", service)).get("error", {}).get("kind") != "refused":
                    wrong.append(f"the driver is answered on {op} {args} of {service}: {str(said)[:160]}")
        for who in (f"executor@{run}", f"plugin:minter@{run}", f"agent:an-agent@{run}", f"container@{run}", f"sibling@{run}", "plugin:minter", "agent:an-agent", "holder@0a1b2c3d"):
            for service, asks in HANDS_OUT.items():
                for op, args in asks:
                    said = ask(identity.home, op, args, who, service)
                    if said.get("error", {}).get("kind") != "refused" or who not in said["error"]["message"]:
                        wrong.append(f"{who} is answered on {op} {args} of {service}: {str(said)[:160]}")
        assert not wrong, "SEC-141: " + "\n".join(wrong)
        got = ask(identity.home, "authentication", {"name": "own", "mint": True}, "executor", "credentials")
        assert "eyJ" in json.dumps(got), f"the check itself: the stack's executor is not handed a signed token: {str(got)[:500]}"


def test_SEC_147_SVC_33_a_runs_executor_has_no_op_of_any_service_but_those_of_its_jobs(identity):
    """SEC-147, SVC-33, SVC-27: every op that a service lists, the ones above and any there will be, asked with the token of an open run's executor: it is refused each but `jobs` and `job`, by which it has its work."""
    sample = {"string": "own", "integer": 1, "number": 1, "boolean": True, "object": {}, "array": ["auth:others"], "null": None}
    with an_open_run(identity) as run:
        wrong, asked = [], 0
        for daemon in identity.services.daemons:
            with greeted(daemon.address, token(identity.home, "driver")) as w:
                ops = w.call("hello")["ok"]["ops"]
            for op, of in ops.items():
                if op in EVERYBODYS | {"jobs", "job"}:
                    continue
                args = {name: run if name == "run" else sample[a["type"]] for name, a in of["args"].items() if a["required"]}
                said, asked = ask(identity.home, op, args, f"executor@{run}", daemon.name), asked + 1
                if said.get("error", {}).get("kind") != "refused":
                    wrong.append(f"{op} of {daemon.name}: {str(said)[:160]}")
        assert asked > 50, f"the check itself: {asked} ops were asked for"
        assert not wrong, "SVC-33: the executor of a run is answered on " + "\n".join(wrong)


# --- signed anew (AUTH-39) ------------------------------------------------------------------------------------------------------------

def test_AUTH_39_a_token_that_is_watched_is_signed_anew_every_30_minutes_and_one_that_nobody_watches_is_not(identity, faketime):
    """AUTH-39, USR-13: while a run whose plan names the entry is open, another token is signed for it once 30 min have passed by the service's clock, and not at 25 min; the run has it. For an entry that no open run
    mints with nothing is signed meanwhile."""
    identity.services.extra.update(faketime.env)
    identity.services.restart()
    identity.entry("watched")
    identity.entry("not")
    identity.enter()
    identity.registered()
    proc = identity.run(popen=True, auth="watched")
    try:
        first = identity.until(lambda one: one["credentials"].get("watched", {}).get("token"), 60, "USR-12: the run has no signed token")["credentials"]["watched"]["token"]
        faketime.set("+25m")
        time.sleep(15)
        assert identity.looked()[-1]["credentials"]["watched"]["token"] == first, "AUTH-39: signed anew before 30 min"
        faketime.set("+31m")
        second = identity.until(lambda one: one["credentials"]["watched"]["token"] != first, 40, "AUTH-39: not signed anew after 30 min")["credentials"]["watched"]["token"]
        assert 1700 <= claims(second)["iat"] - claims(first)["iat"] <= 2000, f"AUTH-39: {claims(first)}, {claims(second)}"
        assert claims(second)["sub"] == "watched"
    finally:
        identity.let_go(proc)


def test_AUTH_39_USR_05_USR_13_a_token_that_a_request_had_signed_anew_reaches_the_open_run_too(identity, faketime):
    """AUTH-39, USR-05, USR-13: the token of an entry that an open run mints with is due, and somebody asks for the entry at that very moment (the stack's executor, again and again, as for a busy route's requests), so that it is signed anew for them and not by
    the service of itself: the run has another token within 12 s all the same, each time."""
    account = identity.entry("e")
    identity.services.extra.update(faketime.env)
    identity.services.restart()
    identity.enter()
    identity.registered()
    identity.google.grant(account, "e")
    proc = identity.run(popen=True, auth="e")
    try:
        had = identity.until(lambda one: one["credentials"].get("e", {}).get("token"), 60, "USR-12: the run has no signed token")["credentials"]["e"]["token"]
        for ahead in ("+31m", "+62m", "+93m"):
            faketime.set(ahead)
            end = time.monotonic() + 3
            while time.monotonic() < end:
                try:
                    said = ask(identity.home, "authentication", {"name": "e", "mint": True}, "executor", "credentials")
                except OSError:  # the service's clock moved on by half an hour as the two shook hands, which it takes for one that never came to an end
                    continue
                assert "ok" in said, f"USR-04: the stack's executor asks for the entry: {said}"
            had = identity.until(lambda one: one["credentials"]["e"]["token"] not in (None, had), 15, f"USR-13: at {ahead} the run has still the token of before")["credentials"]["e"]["token"]
    finally:
        identity.let_go(proc)


def test_AUTH_46_USR_13_after_the_change_of_the_key_what_is_watched_is_signed_anew_at_once(identity):
    """AUTH-46, USR-13: as the second key takes over, the open run's token is another within 12 s, signed with that key."""
    account = identity.entry("e")
    identity.enter()
    state = identity.registered()
    identity.google.grant(account, "e")
    proc = identity.run(popen=True, auth="e")
    try:
        first = identity.until(lambda one: one["credentials"].get("e", {}).get("token"), 60, "USR-12: the run has no signed token")["credentials"]["e"]["token"]
        both, new = identity.new_key()["key_sets"]
        identity.google.register(state["issuer"], both)
        assert identity.go_over("e").get("ok") is True
        second = identity.until(lambda one: one["credentials"]["e"]["token"] != first, 13, "USR-13: the run has the token of the first key 12 s after")["credentials"]["e"]["token"]
        assert header(second)["kid"] == new["keys"][0]["kid"] != header(first)["kid"]
    finally:
        identity.let_go(proc)


def test_AUTH_39_no_sign_in_is_asked_of_google_for_an_entry_on_the_sandboxs_identity(identity):
    """AUTH-39: there is no Google sign-in and nothing of the user's: an entry on the sandbox's own identity goes by the exchange alone."""
    account = identity.entry("e")
    identity.enter()
    identity.registered()
    identity.google.grant(account, "e")
    assert identity.check("e").get("ok") is True and until(lambda: identity.google.requests(STS), 5)
    assert not identity.google.requests(OAUTH)
