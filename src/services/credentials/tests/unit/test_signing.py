"""src/services/credentials/host/signing.py: the sandbox as its own identity provider at Google (AUTH-37 to AUTH-40, AUTH-45, AUTH-46), over a record of the test's."""
import jwt
import pytest

from services.credentials.host import signing
from services.interface.wire import Error

PROVIDER = "projects/123/locations/global/workloadIdentityPools/pool/providers/sandbox"


@pytest.fixture
def kept():
    """The storage port's record, `.value` what it holds."""
    class Kept:
        value = None

        def __call__(self, op, **fields):
            if op == "record.put":
                self.value = fields["value"]
            return self.value and {"value": self.value, "version": "1"}
    return Kept()


@pytest.fixture
def now(monkeypatch):
    clock = [1_800_000_000.0]
    monkeypatch.setattr(signing.time, "time", lambda: clock[0])
    return clock


def checked(identity, token: str, which: int = 0) -> dict:
    """The token's claims, its signature checked by the public half it names, of the key set shown `which`."""
    keys = {k["kid"]: k for k in identity.shown([])["key_sets"][which]["keys"]}
    key = jwt.PyJWK(keys[jwt.get_unverified_header(token)["kid"]])
    return jwt.decode(token, key, algorithms=["RS256"], options={"verify_aud": False, "verify_exp": False, "verify_iat": False})


def test_AUTH_37_a_key_and_an_issuer_are_made_once(kept):
    first = signing.Identity(kept).shown([])
    assert first == signing.Identity(kept).shown([]) and first["provider"] is None and len(first["key_sets"]) == 1
    assert "private" not in str(first) and "PRIVATE" in kept.value["keys"][0]["private"]


def test_AUTH_39_a_token_is_of_the_entrys_name_for_the_provider_and_of_an_hour(kept, now):
    identity = signing.Identity(kept)
    assert identity.token("e") == {"why": "the sandbox is not registered with Google"} and identity.number("e") is None
    identity.register(PROVIDER)
    said = identity.token("e")
    assert said["provider"] == PROVIDER and checked(identity, said["token"]) == {
        "iss": identity.shown([])["issuer"], "sub": "e", "aud": f"https://iam.googleapis.com/{PROVIDER}", "iat": 1_800_000_000 - 60, "exp": 1_800_000_000 + 3600}


def test_AUTH_39_the_same_token_is_given_for_30_minutes_and_another_after(kept, now):
    identity = signing.Identity(kept)
    identity.register(PROVIDER)
    first, number = identity.token("e"), identity.number("e")
    now[0] += 1799
    assert identity.token("e") == first and not identity.due("e") and identity.number("e") == number
    now[0] += 1
    assert identity.due("e") and identity.token("e") != first and identity.number("e") != number
    now[0] -= 5000  # a clock that was set back
    assert identity.due("e")


@pytest.mark.parametrize("name, good", [("a.B_c-9", True), ("a" * 127, True), ("a" * 128, False), ("a b", False), ("é", False), ("a/b", False)])
def test_AUTH_40_for_a_name_that_can_be_no_subject_nothing_is_signed(kept, name, good):
    identity = signing.Identity(kept)
    assert identity.shown([name])["subjects"] == {}  # on nobody's identity yet (AUTH-38)
    identity.register(PROVIDER)
    assert identity.shown([name])["subjects"] == {name: name if good else None}
    said = identity.token(name)
    assert "token" in said if good else "another name, or a credential file of its own" in said["why"]


def test_AUTH_45_AUTH_46_the_first_key_signs_until_the_second_has_taken_over(kept):
    identity = signing.Identity(kept)
    identity.register(PROVIDER)
    before, [first] = identity.token("e")["token"], identity.shown([])["key_sets"]
    identity.new_key()
    both, new = identity.shown([])["key_sets"]
    assert both["keys"] == [*first["keys"], *new["keys"]] and identity.token("e")["token"] == before
    assert checked(identity, identity.tried("e")["token"], 1)["sub"] == "e"  # signed with the second
    identity.new_key()
    assert identity.shown([])["key_sets"][1] != new and len(identity.shown([])["key_sets"][0]["keys"]) == 2
    number = identity.number("e")
    identity.went_over()
    [left] = identity.shown([])["key_sets"]
    assert left["keys"] != first["keys"] and not identity.has_second and identity.number("e") != number  # signed anew at once
    assert checked(identity, identity.token("e")["token"])["sub"] == "e" and signing.Identity(kept).shown([])["key_sets"] == [left]


@pytest.mark.parametrize("name, said", [
    (PROVIDER.replace("123", "my-project"), "'my-project' after 'projects', where the project's number belongs (not its ID)"),
    (PROVIDER.replace("global", "eu"), "'eu' where 'global' belongs"), (PROVIDER.rpartition("/providers")[0], "ends before 'providers'"),
    (PROVIDER.replace("/pool/", "//"), "'' after 'workloadIdentityPools', where the pool's name belongs"), (f"{PROVIDER}/more", "'more' after the provider's name"), ("", "'' where 'projects' belongs")])
def test_AUTH_38_what_is_wrong_with_a_providers_name_is_named(kept, name, said):
    identity = signing.Identity(kept)
    identity.register(PROVIDER)
    with pytest.raises(Error) as e:
        identity.register(name)
    assert said in e.value.message and e.value.kind == "bad_request" and identity.shown([])["provider"] == PROVIDER
