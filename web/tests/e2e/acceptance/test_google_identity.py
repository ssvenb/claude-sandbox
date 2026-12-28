"""Acceptance: the sandbox's own identity with Google in the menu General (REQUIREMENTS.md: AUTH-38, AUTH-40 to AUTH-46, WEB-62; SECURITY.md: SEC-126, SEC-140, SEC-142), in a real browser, on the web UI's server and its services
(conftest.py's `settings`), whose Google is a stand-in (acceptance/google_stub.py) that takes what is registered there and nothing else.

What these tests take of the page where the requirements leave it open:

    a section of the General sheet of its own for the registration, `[data-nav='google']` and `[data-card='google']`, as each section has them; in it the field `input[name='google.provider']`, saved with the sheet; a button or link
    **Download** (its name begins so) for each key set shown; the buttons **New signing key** and **Go over to the new key**, the latter beside `select[name='google.entry']`, the entry it is tried with
    beside an entry (its item in the section Authentications): the button **Check** (its name begins so), and what comes of it in the item's text; its subject and its command in the item's text too
    a refusal is shown with role `alert`, or in the place where it was asked for"""
import json
import re
import time

import pytest

from acceptance.google_stub import NUMBER, OF_THE_HOST, PROVIDER, STS, Google, principal

ACCOUNT, OTHER = "deploy@p.iam.gserviceaccount.com", "reader@p.iam.gserviceaccount.com"
ENTRIES = {"cloud": {"type": "gcp-service-account", "serviceAccount": ACCOUNT}, "other": {"type": "gcp-service-account", "serviceAccount": OTHER}, "key": {"type": "a-key", "key": "ak-5ecret"}}
CLOUDS = {"name": "clouds", "title": "Clouds", "description": "Takes a Google account.", "scope": "project", "priority": 53,
          "authTypes": {"gcp-service-account": {"required": ["serviceAccount"], "optional": ["project", "credentialFile"], "secrets": []}, "a-key": {"required": ["key"], "optional": [], "secrets": ["key"]}},
          "settings": [{"key": "auth", "env": "CLOUDS_AUTH", "type": "auth", "auth": "gcp-service-account", "label": "Account"}]}
CARD, AUTH = "dialog[open] [data-card='google']", "dialog[open] [data-card='auth']"
ISSUER = re.compile(r"https://[0-9a-f]{32}\.claude-sandbox\.invalid")
PUBLIC = {"kty", "n", "e", "alg", "use", "kid"}
SERVICES = ("iam.googleapis.com", "cloudresourcemanager.googleapis.com", "iamcredentials.googleapis.com", "sts.googleapis.com")
# What a section shows: its text, what is folded away in it opened, and what its fields hold.
SHOWN = """c => { c.querySelectorAll('details').forEach(d => d.open = true); return [c.innerText, ...[...c.querySelectorAll('input, textarea')].map(i => i.value)].join('\\n'); }"""


@pytest.fixture
def google(tmp_path):
    made = Google(tmp_path / "google")
    yield made
    made.close()


@pytest.fixture
def cloud(tmp_path, browser, ui_dist, google):
    """The page (settings_page.py), its services' Google the stand-in, with the entries ENTRIES; `.answers`, what the server answered it so far."""
    from support.harness import load

    from acceptance.checkout import stood_in
    settings_page = load("web/tests/e2e/acceptance/settings_page.py")
    copy = stood_in(tmp_path / "checkout").with_the_pages_driver()
    (copy.root / settings_page.PAGES).mkdir()
    (copy.root / settings_page.PAGES / "dist").symlink_to(ui_dist)
    copy.plugin(CLOUDS["name"], CLOUDS)
    with settings_page.opened(tmp_path, browser, copy.root, {"proj": {}}, google.env) as page:
        (page.kept / "auth.json").write_text(json.dumps(ENTRIES))
        page.answers = []
        page.on("response", lambda r: page.answers.append(r) if "/api/" in r.url and "json" in (r.headers.get("content-type") or "") else None)
        yield page


# --- the sheet --------------------------------------------------------------------------------------------

def general(page):
    """The General sheet, open anew."""
    if page.query_selector("dialog[open]"):
        page.click("dialog[open] button:text-is('Cancel')")
        page.wait_for_selector("dialog[open]", state="detached")
    page.click("button[aria-label='General settings']")
    page.wait_for_selector("dialog[open] form h2:text-is('General')")


def registration(page):
    """The section of the sandbox's registration with Google, open: its card."""
    general(page)
    page.wait_for_selector("dialog[open] [data-nav='auth']")
    assert page.query_selector("dialog[open] [data-nav='google']"), \
        f"WEB-62, AUTH-41: the General sheet has no section of the sandbox's registration with Google: {page.eval_on_selector_all('dialog[open] [data-nav]', 'bs => bs.map(b => b.dataset.nav)')}"
    page.click("dialog[open] [data-nav='google']")
    return page.locator(CARD)


def shown(card) -> str:
    return card.evaluate(SHOWN)


def shows(page, card, pattern, what: str, within: float = 30) -> re.Match:
    """The match of `pattern` in what the section shows, once it is there."""
    end = time.monotonic() + within
    while True:
        text = shown(card)
        if found := re.search(pattern, text, re.S):
            return found
        assert time.monotonic() < end, f"{what}: the section shows no {pattern}: {text[:2500]}"
        page.wait_for_timeout(200)


def words(text: str) -> str:
    """A command's words, however it is laid out: its lines joined, no quotes."""
    return " ".join(re.sub(r"\\\s*\n", " ", text).replace("'", "").replace('"', "").replace("=", " ").split())


def commands(text: str, begins: str) -> list[str]:
    """Each command of the text that begins so, its words up to the next `gcloud`."""
    return [m[0].strip() for m in re.finditer(re.escape(begins) + r"(?:(?!gcloud ).)*", words(text))]


def only(text: str, begins: str, what: str = "AUTH-41") -> str:
    found = commands(text, begins)
    assert len(found) == 1, f"{what}: `{begins} …` is there {len(found)} times: {text[:3000]}"
    return found[0]


def refusal(page, what: str) -> str:
    for _ in range(150):
        said = " ".join(e.inner_text() for e in page.query_selector_all("dialog[open] [role='alert']") if e.inner_text().strip())
        if said:
            return said
        page.wait_for_timeout(100)
    raise AssertionError(f"{what}: no refusal is shown: {page.inner_text('dialog[open]')[:1500]}")


def provider(page, name: str) -> None:
    """The provider's name typed in and the sheet saved."""
    registration(page)
    field = page.locator(f"{CARD} input[name='google.provider']")
    assert field.count() == 1, f"AUTH-38: no field for the provider's name: {page.inner_text(CARD)[:1500]}"
    field.fill(name)
    page.click("dialog button[type=submit]")


def key_sets(page, card) -> list[dict]:
    """The key sets that the section has to download, in their order; none holds a private half."""
    links = card.get_by_role("button", name=re.compile("^Download")).or_(card.get_by_role("link", name=re.compile("^Download")))
    for _ in range(150):
        if links.count():
            break
        page.wait_for_timeout(200)
    assert links.count(), f"AUTH-41: no key set to download: {card.inner_text()[:1500]}"
    found = []
    for n in range(links.count()):
        with page.expect_download() as got:
            links.nth(n).click()
        jwks = json.loads(open(got.value.path()).read())
        assert set(jwks) == {"keys"} and jwks["keys"], f"AUTH-41: what is downloaded is no JSON Web Key Set: {sorted(jwks)}"
        for key in jwks["keys"]:
            assert set(key) <= PUBLIC and {"kty", "n", "e", "kid"} <= set(key) and key["kty"] == "RSA", f"SEC-140, AUTH-41: a key of the set has {sorted(key)}"
        found.append(jwks)
    return found


def registered(page, google, *grants) -> str:
    """The user's part at Google done, with what the section shows, and the provider's name saved; `grants`: (account, entry) each. The issuer."""
    card = registration(page)
    issuer = shows(page, card, ISSUER.pattern, "AUTH-41, AUTH-37")[0]
    [jwks] = key_sets(page, card)
    google.register(issuer, jwks)
    for account, entry in grants:
        google.grant(account, entry)
    provider(page, PROVIDER)
    page.wait_for_selector("dialog[open]", state="detached")
    return issuer


def item(page, name: str):
    """The entry `name` in the section Authentications, unfolded."""
    general(page)
    page.click("dialog[open] [data-nav='auth']")
    one = page.locator(f"{AUTH} .item", has=page.locator(".head", has_text=re.compile(rf"\b{name}\b")))
    one.first.wait_for(timeout=30000)
    if one.first.locator("input[name$='.name']").count() == 0 or not one.first.locator("input[name$='.name']").first.is_visible():
        one.first.locator(".head .toggle").click()
    return one.first


def checked(page, name: str, pattern: str, within: float = 60) -> str:
    """The check of the entry `name` started: what its item shows of it, once `pattern` is in it."""
    one = item(page, name)
    button = one.get_by_role("button", name=re.compile("^Check"))
    assert button.count() == 1, f"AUTH-44: nothing beside {name} starts its check: {one.inner_text()[:1500]}"
    before = set(shown(one).splitlines())
    button.click()
    end = time.monotonic() + within
    while not re.search(pattern, text := "\n".join(line for line in shown(one).splitlines() if line not in before), re.S | re.I):
        assert time.monotonic() < end, f"AUTH-44: the check of {name} does not show {pattern} within {within:g} s: {shown(one)[:2500]}"
        page.wait_for_timeout(200)
    return text


def nothing_secret(page, google) -> None:
    """SEC-126, SEC-140: no answer that the page had, nor the page, holds a private half of a key, a signed token or a token of Google's."""
    held = [page.content(), *(body for r in page.answers if (body := read(r)))]
    assert len(held) > 1, "the check itself: no answer of the server's was looked at"
    for text in held:
        for why, pattern in (("a private half of a key", r'"(d|p|q|dp|dq|qi)"\s*:\s*"[\w-]{20,}"|PRIVATE KEY'), ("a signed token", r"\beyJ[\w-]+\.eyJ[\w-]+\.[\w-]+"), ("a token of Google's", r"ya29\.|federated\.\d")):
            assert not re.search(pattern, text), f"SEC-126, SEC-140, AUTH-44: the web UI is answered {why}"


def read(response) -> str:
    try:
        return response.text()
    except Exception:  # noqa: BLE001 - one that was cut off, as its page went
        return ""


# --- what is to be registered (AUTH-41, SEC-142) -------------------------------------------------------------

def test_WEB_62_AUTH_41_the_general_sheet_shows_all_that_is_to_be_registered_with_google(cloud, google):
    """WEB-62, AUTH-41, AUTH-37, SEC-140: beside the authentications the General sheet has the registration with Google: the issuer; the key set, one RSA key's public half alone, to download as a file; and the gcloud commands, filled in:
    the four services switched on, a pool, in it one provider with that issuer, that key set and the mapping, its name printed, and a changed key set put in place of the one there."""
    card = registration(cloud)
    issuer = shows(cloud, card, ISSUER.pattern, "AUTH-41, AUTH-37")[0]
    [jwks] = key_sets(cloud, card)
    assert len(jwks["keys"]) == 1, f"AUTH-41: a new sandbox has {len(jwks['keys'])} keys"
    text = shown(card)
    assert jwks["keys"][0]["n"] in text, "AUTH-41: the key set is not there as text to copy"
    on = only(text, "gcloud services enable")
    assert all(s in on.split() for s in SERVICES) and "--project" in on, f"AUTH-41: {on}"
    pool = only(text, "gcloud iam workload-identity-pools create")
    assert "--location global" in pool and "--project" in pool, f"AUTH-41: {pool}"
    name = pool.split()[4]
    made = only(text, "gcloud iam workload-identity-pools providers create-oidc")
    for part in (f"--workload-identity-pool {name}", "--location global", f"--issuer-uri {issuer}", "--attribute-mapping google.subject assertion.sub", "--jwk-json-path"):
        assert part in made, f"AUTH-41: the command that makes the provider has no {part}: {made}"
    its = made.split()[5]
    printed = only(text, "gcloud iam workload-identity-pools providers describe")
    assert printed.split()[5] == its and f"--workload-identity-pool {name}" in printed and "value(name)" in printed, f"AUTH-41, AUTH-38: {printed}"
    replaced = only(text, "gcloud iam workload-identity-pools providers update-oidc")
    assert replaced.split()[5] == its and f"--workload-identity-pool {name}" in replaced and "--jwk-json-path" in replaced, f"AUTH-41: {replaced}"
    nothing_secret(cloud, google)


def test_AUTH_37_AUTH_41_the_issuer_and_the_key_are_the_same_whenever_they_are_shown(cloud):
    """AUTH-37: the sheet closed, the page loaded anew: the same issuer and the same key set."""
    card = registration(cloud)
    first = shows(cloud, card, ISSUER.pattern, "AUTH-37")[0], key_sets(cloud, card)
    cloud.reload()
    card = registration(cloud)
    assert (shows(cloud, card, ISSUER.pattern, "AUTH-37")[0], key_sets(cloud, card)) == first


def test_SEC_142_the_registration_says_who_can_act_as_the_service_accounts(cloud):
    """SEC-142: beside the registration the menu General says who can act as the service accounts: whoever has read the credentials service's part of the stack's volume has the signing key, until the key set at Google is replaced, which neither
    stopping nor removing the sandbox does; whoever has a run's signed tokens, until each one's end; plugin code without a run, as every entry; and that who forbids keys of service accounts in an organisation is to be asked before."""
    text = " ".join(shown(registration(cloud)).split()).lower()
    for what, pattern in (("the volume has the key", r"volume.*signing key|signing key.*volume"), ("until the key set is replaced", r"key set.{0,120}replac|replac.{0,120}key set"),
                          ("stopping and removing do not", r"stopp?ing.{0,60}remov|remov.{0,60}stopp?ing"), ("a run's signed tokens", r"signed token.{0,400}\brun|\brun.{0,400}signed token"),
                          ("plugin code without a run", r"plugin.{0,200}without a run|without a run.{0,200}plugin"), ("the organisation's rule", r"organi[sz]ation.{0,300}before|before.{0,300}organi[sz]ation")):
        assert re.search(pattern, text), f"SEC-142: the registration does not say: {what}: {text[:3000]}"


# --- the provider's name (AUTH-38) -------------------------------------------------------------------------------

def test_AUTH_38_the_providers_name_is_saved_and_shown_again(cloud):
    """AUTH-38: the name typed in and saved is there when the sheet is opened again."""
    provider(cloud, PROVIDER)
    cloud.wait_for_selector("dialog[open]", state="detached")
    cloud.reload()
    registration(cloud)
    assert cloud.input_value(f"{CARD} input[name='google.provider']") == PROVIDER, "AUTH-38: the provider's name was not kept"


@pytest.mark.parametrize("wrong, part", [(PROVIDER.replace(NUMBER, "my-project"), "my-project"), (PROVIDER.replace("/global/", "/europe-west1/"), "europe-west1"), (PROVIDER.partition("/providers/")[0], "providers")],
                         ids=["the-projects-id", "another-location", "a-pool"])
def test_AUTH_38_a_name_that_is_no_providers_is_refused_naming_what_is_wrong_and_the_one_before_stays(cloud, wrong, part):
    """AUTH-38: the project's ID in place of its number, another location, a pool's name: the sheet shows a refusal that names the part, and what was kept stays."""
    provider(cloud, PROVIDER)
    cloud.wait_for_selector("dialog[open]", state="detached")
    provider(cloud, wrong)
    said = refusal(cloud, "AUTH-38")
    assert part in said, f"AUTH-38: the refusal does not name {part}: {said}"
    registration(cloud)
    assert cloud.input_value(f"{CARD} input[name='google.provider']") == PROVIDER, "AUTH-38: what was kept is another after a refusal"


# --- beside an entry (AUTH-40, AUTH-42, AUTH-43, AUTH-20) ------------------------------------------------------------

def test_AUTH_42_an_entry_on_the_own_identity_shows_its_subject_and_the_command_that_lets_it_act(cloud, google):
    """AUTH-42, AUTH-40: a provider registered: beside cloud its subject, its own name, and the command that gives that subject alone the role on its own service account; that another name or account needs the command anew, and that what was
    given stays at Google until it is taken away there. Each entry its own; an authentication of another type has none."""
    registered(cloud, google)
    for name, account in (("cloud", ACCOUNT), ("other", OTHER)):
        text = shown(item(cloud, name))
        given = only(text, "gcloud iam service-accounts add-iam-policy-binding", f"AUTH-42: beside {name}")
        assert given.split()[4] == account and "--role roles/iam.workloadIdentityUser" in given and f"--member {principal(name)}" in given, f"AUTH-42: {given}"
        flat = " ".join(text.split()).lower()
        assert re.search(r"another name|other name|renam", flat) and re.search(r"anew|again", flat) and re.search(r"taken away|take (it|that) away|remove", flat), f"AUTH-42: {flat[:2000]}"
    assert "principal://" not in shown(item(cloud, "key"))
    nothing_secret(cloud, google)


def test_AUTH_40_an_entry_whose_name_can_be_no_subject_says_so(cloud, google):
    """AUTH-40: an entry named `my cloud` (a space): beside it that it needs another name or a credential file of its own, and no command."""
    registered(cloud, google)
    (cloud.kept / "auth.json").write_text(json.dumps({"my cloud": ENTRIES["cloud"]}))
    text = " ".join(shown(item(cloud, "my cloud")).split())
    assert "principal://" not in text, f"AUTH-40: {text[:1500]}"
    assert re.search(r"another name|other name", text, re.I) and re.search(r"credential file|file of its own", text, re.I), f"AUTH-40: {text[:1500]}"


def test_AUTH_43_AUTH_20_an_upload_that_rests_on_the_host_is_refused_beside_the_entry_and_a_key_is_taken(cloud, google, tmp_path):
    """AUTH-43: a federated credential that takes its token from a file of the host's is dropped in: beside the entry a refusal that names the file. AUTH-20, AUTH-38: a service account's key is taken, and the entry, which has a credential of
    its own now, shows no subject and no command."""
    registered(cloud, google)
    credential, named = OF_THE_HOST["a file"]
    (tmp_path / "federated.json").write_text(json.dumps(credential))
    (tmp_path / "key.json").write_text(json.dumps(google.key_file(ACCOUNT)))
    one = item(cloud, "cloud")
    upload = one.locator("input[type=file]")
    upload.set_input_files(str(tmp_path / "federated.json"))
    assert named in refusal(cloud, "AUTH-43"), f"AUTH-43: the refusal does not name {named}"
    upload.set_input_files(str(tmp_path / "key.json"))
    one.locator("[aria-label*='Service-account key']").wait_for(timeout=30000)
    text = shown(item(cloud, "cloud"))
    assert "principal://" not in text, f"AUTH-42, AUTH-38: an entry with a credential of its own is not on the sandbox's own identity: {text[:1500]}"
    assert "principal://" in shown(item(cloud, "other"))
    nothing_secret(cloud, google)


# --- the check (AUTH-44) ------------------------------------------------------------------------------------------------

def test_AUTH_44_the_check_says_that_google_gave_a_token_and_shows_none(cloud, google):
    """AUTH-44: registered at Google as the section says, and cloud's subject let in: its check shows that Google gave a token for its service account; nothing of a token is shown or answered."""
    registered(cloud, google, (ACCOUNT, "cloud"))
    checked(cloud, "cloud", r"\bgave\b|\bgives\b|\bworks\b|\bpassed\b")
    assert [(a["account"], a["by"]) for a in google.access] == [(ACCOUNT, principal("cloud"))], f"AUTH-44: {google.access}"
    nothing_secret(cloud, google)


def test_AUTH_44_the_check_shows_at_which_step_google_refused_and_its_words(cloud, google):
    """AUTH-44: cloud's subject was let in by nobody: the check shows that it ended at the service account's token, 403, with Google's words; another issuer is registered at Google: at the exchange, 400, with its error and its description."""
    issuer = registered(cloud, google)
    said = checked(cloud, "cloud", r"iam\.serviceAccounts\.getAccessToken")
    assert "403" in said and re.search(r"service account", said, re.I) and "Permission 'iam.serviceAccounts.getAccessToken' denied" in said, f"AUTH-44: {said[:1500]}"
    google.providers[PROVIDER] = ("https://somebody.else.example", google.providers[PROVIDER][1])
    said = checked(cloud, "cloud", "does not match the expected")
    assert "400" in said and "invalid_grant" in said and f"The issuer in ID Token {issuer} does not match the expected ones" in " ".join(said.split()) and re.search("exchange", said, re.I), f"AUTH-44: {said[:1500]}"
    nothing_secret(cloud, google)


def test_AUTH_44_the_check_of_an_uploaded_credential_shows_when_google_takes_it_no_more(cloud, google, tmp_path):
    """AUTH-44: an uploaded login file that Google knows no more: the check, with nothing registered, shows that it ended at the uploaded credential's own token, with Google's words."""
    (tmp_path / "login.json").write_text(json.dumps(google.login_file()))
    google.logins.clear()
    one = item(cloud, "cloud")
    one.locator("input[type=file]").set_input_files(str(tmp_path / "login.json"))
    one.locator("[aria-label*='User credentials']").wait_for(timeout=30000)
    said = checked(cloud, "cloud", "expired or revoked")
    assert "400" in said and "invalid_grant" in said and re.search("credential", said, re.I), f"AUTH-44: {said[:1500]}"
    assert not google.requests(STS), "AUTH-44: the check did not go by the credential that a run would have"


# --- another key (AUTH-45, AUTH-46) ---------------------------------------------------------------------------------------

def pressed(card, name: str, what: str) -> None:
    button = card.get_by_role("button", name=name)
    assert button.count() == 1, f"{what}: no button {name!r}: {card.inner_text()[:2000]}"
    button.click()


def test_AUTH_45_AUTH_46_another_signing_key_in_two_uploads(cloud, google):
    """AUTH-45: New signing key: the section shows two key sets, each with its command: that with both public halves, for a change without a break, and that with the new half alone, for a key that somebody may have read. AUTH-46: gone over
    before Google has the new key: Google's words are shown and both sets stay; once Google has both: the check passes, and the section says that the key set at Google is now to be replaced by the one with the new half alone, the only one shown."""
    issuer = registered(cloud, google, (ACCOUNT, "cloud"))
    card = registration(cloud)
    [first] = key_sets(cloud, card)
    pressed(card, "New signing key", "AUTH-45")
    end = time.monotonic() + 30
    while len(sets := key_sets(cloud, card)) != 2:
        assert time.monotonic() < end, f"AUTH-45: {len(sets)} key sets are shown"
        cloud.wait_for_timeout(200)
    both, alone = sets
    old, new = first["keys"][0], alone["keys"][0]
    assert len(alone["keys"]) == 1 and new["n"] != old["n"] and new["kid"] != old["kid"] and {k["kid"] for k in both["keys"]} == {old["kid"], new["kid"]}, "AUTH-45: which halves the two sets have"
    assert len(commands(shown(card), "gcloud iam workload-identity-pools providers update-oidc")) >= 2, "AUTH-45: not a command for each key set"

    def over():
        card = registration(cloud)
        cloud.select_option(f"{CARD} select[name='google.entry']", "cloud")
        pressed(card, "Go over to the new key", "AUTH-46")
        return card
    card = over()
    shows(cloud, card, "invalid_grant", "AUTH-46: Google does not take the new key", 60)
    assert key_sets(cloud, registration(cloud)) == [both, alone], "AUTH-46: the keys are others though Google refused"
    google.register(issuer, both)
    card = over()
    shows(cloud, card, r"(?i)replac\w*.{0,200}(new (key|half)|alone)", "AUTH-46", 60)
    assert key_sets(cloud, registration(cloud)) == [alone], "AUTH-46: the first key is still in a key set"
    google.register(issuer, alone)
    checked(cloud, "cloud", r"\bgave\b|\bgives\b|\bworks\b|\bpassed\b")
    assert google.exchanges[-1]["header"]["kid"] == new["kid"]
    nothing_secret(cloud, google)
