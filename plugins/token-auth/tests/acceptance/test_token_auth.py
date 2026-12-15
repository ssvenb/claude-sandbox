"""Acceptance tests of REQUIREMENTS.md's Plugins › token-auth and SECURITY.md's Plugins › token-auth:
a run end to end (the driver interface's run, as a session starts it) against a stand-in docker,
token-auth's own github-app minter talking to a stand-in GitHub over TLS, and a probe plugin asking
the token interface what any consumer would (conftest.py)."""
import json
import os
import subprocess

import pytest
from support.harness import REPO

GH = {"kind": "github-app", "auth": "coder"}
ACCESS = {  # what each access level asks for (TOK-36), metadata always (TOK-37)
    "write": {"contents": "write", "pull_requests": "write", "issues": "write", "actions": "write", "workflows": "write",
              "checks": "read", "statuses": "read"},
    "merge": {"contents": "write", "pull_requests": "write", "issues": "read", "actions": "read", "checks": "read",
              "statuses": "read"},
    "review": {"contents": "read", "pull_requests": "write", "issues": "read", "actions": "read", "checks": "read",
               "statuses": "read"},
    "read": {"contents": "read", "pull_requests": "read", "issues": "read", "actions": "read", "checks": "read",
             "statuses": "read"},
}
READ_ALL = {"contents": "read", "pull_requests": "read", "issues": "read", "actions": "read", "checks": "read",
            "statuses": "read", "metadata": "read"}


def asked_for(api, path_part=""):
    """The permissions each access-token POST asked for (with the repositories it named, if any)."""
    return [(r["body"]["permissions"], r["body"].get("repositories")) for r in api.minted() if path_part in r["path"]]


def stopped_early(done):
    """Stopped with an error message, before any host stage (the probe's never ran) or image build."""
    assert done.returncode != 0, done.stdout
    assert done.staged == [] and done.build is None and done.create is None, (done.staged, done.calls)


# --- TOK-01, TOK-06: when token-auth runs ------------------------------------------------------------

def test_TOK_01_token_auth_runs_in_a_run_whose_role_has_a_token_entry_for_its_group(run):
    """TOK-01: a run whose role's `tokens` for the run's project group has an entry."""
    done = run.ok(run(config=run.tokens(GH)))
    assert "token-auth" in done.build_args["ENABLED_PLUGINS"].split()
    assert done.build_args.get("TOKEN_AUTH_KINDS") == "github-app"


@pytest.mark.parametrize("agent", ["copilot", "deepseek"])
def test_TOK_01_token_auth_is_available_for_any_agent(run, sb, agent):
    """TOK-01: whichever agent the run's group runs, token-auth runs with a token entry."""
    auth = json.loads((sb.tmp / "auth.json").read_text())
    tokens = {"copilot": {"type": "copilot-token", "token": "gho"}, "deepseek": {"type": "api-key", "key": "sk"}}
    (sb.tmp / "auth.json").write_text(json.dumps({**auth, "agent-key": tokens[agent]}))
    done = run(config={**run.tokens(GH), "agent": agent, "agents": {agent: {"auth": "agent-key", "homeMount": False}}}, AGENT=agent)
    assert "token-auth" in (done.build_args.get("ENABLED_PLUGINS") or "").split(), done.stderr
    assert run.answer(done, "repo") == {"kind": "github-app", "which": "repo", "token": "ghs_7_1"}


def test_TOK_01_token_auth_runs_in_a_projects_configuration_without_a_role_whose_group_has_host_tokens(run):
    """TOK-01, TOK-54: the project's view (its configuration without a role) of a group whose
    `hostTokens` has an entry; without one it does not run there."""
    said, _ = run.view(run.tokens(**{"token-auth": {"hostTokens": [GH]}}))
    assert "token-auth" in said["plugins"]
    said, _ = run.view(run.tokens())
    assert "token-auth" not in said["plugins"]


@pytest.mark.parametrize("plugins", [
    {},                                                         # nothing of token-auth's
    {"token-auth": {"tokens": []}},                             # an empty list of entries
    {"token-auth": {"hostTokens": [GH]}},                       # the group's tokens without a role: never a run's
], ids=["none", "empty-list", "host-tokens-only"])
def test_TOK_06_without_a_token_entry_token_auth_does_not_run_builds_nothing_and_mints_nothing(run, github_api, plugins):
    done = run.ok(run(config=run.tokens(**plugins)))
    assert "token-auth" not in done.build_args["ENABLED_PLUGINS"].split()
    assert "TOKEN_AUTH_KINDS" not in done.build_args and "TOKEN_AUTH_KINDS" not in done.env
    assert github_api.requests == [] and run.answer(done, "repo")["token"] is None
    assert not any(b.endswith(":/run/credentials:ro") for b in done.binds)


def test_TOK_06_a_role_with_tokens_for_another_group_only_has_none_in_this_one(run, sb, github_api):
    """TOK-04, TOK-06: the role's entries for another project group are not the run's."""
    def elsewhere():
        roles = sb.tmp / "roles.json"
        roles.write_text(json.dumps({"test": {"groupSettings": {"other": {"plugins": {"token-auth": {"tokens": [GH]}}}}}}))
        system = sb.tmp / "settings.json"
        system.write_text(json.dumps({**json.loads(system.read_text()), "groups": ["other", "test"]}))
    done = run.ok(run(config=run.tokens(), edit=elsewhere))
    assert "token-auth" not in done.build_args["ENABLED_PLUGINS"].split()
    assert github_api.requests == [] and run.answer(done, "repo")["token"] is None


# --- TOK-02, TOK-59: minted on the host, nothing of the authentication enters the container --------

def test_TOK_02_tokens_are_minted_on_the_host_from_the_authentication_whose_key_never_enters_the_container(run, github_api):
    done = run.ok(run(config=run.tokens(GH, github=True)))
    # The minter signed with the App's key here, on the host: the stand-in GitHub verified the JWT as App 7's.
    assert github_api.minted() and all(r["app"] == "7" for r in github_api.minted())
    key = github_api.key("coder")
    secret = key.read_text()
    container = json.dumps(done.create)
    assert str(key) not in container and "PRIVATE KEY" not in container and str(key.parent) not in container
    assert done.seen["files"] and all(secret.strip() not in f["text"] and "PRIVATE KEY" not in f["text"]
                                      for f in done.seen["files"].values())


# --- TOK-03, TOK-66: one entry per kind, each naming an authentication of its kind ----------------

@pytest.mark.parametrize("entries, named", [
    ([GH, {"kind": "github-app", "auth": "reviewer"}], ["reviewer", "tokens[1]"]),
    ([{"kind": "gitlab-token", "auth": "coder"}], ["gitlab-token"]),
    ([{"kind": "github-app", "auth": "ghost"}], ["ghost"]),
    ([{"kind": "gcp-service-account", "auth": "coder"}], ["coder"]),
], ids=["second-of-a-kind", "unknown-kind", "no-such-authentication", "authentication-of-another-kind"])
def test_TOK_66_a_wrong_list_of_token_entries_stops_the_run_naming_it_before_any_host_stage(run, entries, named):
    """TOK-03, TOK-66."""
    done = run(config=run.tokens(*entries, github=True))
    stopped_early(done)
    assert any(n in done.stderr for n in named), done.stderr


def test_TOK_03_one_entry_of_each_kind_is_taken(run, sb, github_api):
    """TOK-03: a github-app entry and a gcp-service-account entry, each naming one of the user's
    authentications of that kind by `auth`."""
    root = run.copy_plugin("token-auth")
    (root / "gcp-service-account/mint.py").write_text('#!/bin/sh\necho "ya29.for-$GCP_SERVICE_ACCOUNT"\n')
    auth = json.loads((sb.tmp / "auth.json").read_text())
    auth["data"] = {"type": "gcp-service-account", "serviceAccount": "sa@proj.iam.gserviceaccount.com"}
    (sb.tmp / "auth.json").write_text(json.dumps(auth))
    done = run.ok(run(config=run.tokens(GH, {"kind": "gcp-service-account", "auth": "data"}),
                      PROBE_ASK="github-app:repo gcp-service-account:repo"))
    assert run.answer(done, "repo")["token"] == "ghs_7_1"
    assert run.answer(done, "repo", "gcp-service-account")["token"] == "ya29.for-sa@proj.iam.gserviceaccount.com"


# --- TOK-04: the run's tokens are its role's for its group -----------------------------------------

def test_TOK_04_a_run_takes_its_roles_tokens_for_its_project_group(run, sb, github_api):
    run.ok(run(config=run.tokens(GH), PROBE_ASK="github-app:repo"))
    assert {r["app"] for r in github_api.minted()} == {"7"}  # coder's App, as the role's entry for "test" names
    roles = json.loads((sb.tmp / "roles.json").read_text())
    assert roles["test"]["groupSettings"]["test"]["plugins"]["token-auth"]["tokens"] == [GH]


# --- TOK-05, TOK-27: only the kinds' tools ------------------------------------------------------------

def install(sb, kinds):
    """token-auth's install.sh, as the image build runs it with TOKEN_AUTH_KINDS: what it ran of each
    kind's own install.sh (`sh` stood in for), and what it fetched or installed."""
    log = sb.tmp / "installed"
    for tool in ("sh", "apt-get", "curl", "gpg"):
        sb.stub(tool, f'echo "{tool} $*" >>"{log}"\n')
    done = subprocess.run(["/bin/sh", str(REPO / "plugins/token-auth/install.sh")], env=sb._env({"TOKEN_AUTH_KINDS": kinds}),
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return log.read_text().splitlines() if log.exists() else []


def test_TOK_05_a_github_app_run_builds_in_no_tool_of_token_auths(run, sb):
    done = run.ok(run(config=run.tokens(GH)))
    assert done.build_args["TOKEN_AUTH_KINDS"] == "github-app"
    assert install(sb, done.build_args["TOKEN_AUTH_KINDS"]) == []


def test_TOK_05_TOK_27_a_gcp_service_account_run_builds_in_the_google_cloud_cli(run, sb):
    root = run.copy_plugin("token-auth")
    (root / "gcp-service-account/mint.py").write_text('#!/bin/sh\necho ya29.x\n')
    auth = json.loads((sb.tmp / "auth.json").read_text())
    auth["data"] = {"type": "gcp-service-account", "serviceAccount": "sa@proj.iam.gserviceaccount.com"}
    (sb.tmp / "auth.json").write_text(json.dumps(auth))
    done = run.ok(run(config=run.tokens({"kind": "gcp-service-account", "auth": "data"}), PROBE_ASK=""))
    assert done.build_args["TOKEN_AUTH_KINDS"] == "gcp-service-account"
    assert install(sb, done.build_args["TOKEN_AUTH_KINDS"]) == [f"sh {REPO / 'plugins/token-auth/gcp-service-account/install.sh'}"]
    script = (REPO / "plugins/token-auth/gcp-service-account/install.sh").read_text()
    assert "apt-get install" in script and "google-cloud-cli" in script


# --- TOK-08: --set <VAR>=<auth> ----------------------------------------------------------------------

@pytest.mark.parametrize("entry, permissions", [
    ({**GH, "access": "read"}, ACCESS["read"]),
    (GH, ACCESS["write"]),  # no access: write
    ({**GH, "access": "review", "permissions": {"issues": "write"}}, {"issues": "write"}),
])
def test_TOK_08_set_gh_auth_mints_the_runs_tokens_from_that_authentication_with_the_entrys_permissions(
        run, github_api, entry, permissions):
    done = run.ok(run("--set", "GH_AUTH=reviewer", config=run.tokens(entry), PROBE_ASK="github-app:repo"))
    assert run.answer(done, "repo")["token"].startswith("ghs_")
    assert {r["app"] for r in github_api.requests} == {"8"}  # reviewer's App, not the entry's coder
    assert asked_for(github_api) == [({**permissions, "metadata": "read"}, ["widgets"])]


def test_TOK_08_set_gh_auth_hands_the_entrys_paths_on(run):
    done = run.ok(run("--set", "GH_AUTH=reviewer", config=run.tokens({**GH, "allowedPaths": ["docs/**"],
                                                                     "deniedPaths": ["docs/x/**"]}), PROBE_ASK=""))
    assert (done.env.get("PUSH_PATHS"), done.env.get("PUSH_DENIED_PATHS")) == ('["docs/**"]', '["docs/x/**"]')


# --- TOK-09, TOK-11, TOK-12, TOK-13: the first mint -----------------------------------------------

def test_TOK_09_every_token_is_first_minted_once_every_host_stage_is_done_before_the_image_is_built(run, github_api):
    """The probe's host stage comes last (priority 90): the github plugin's tokens are minted after it."""
    done = run.ok(run(config=run.tokens(GH, github=True), PROBE_ASK=""))
    minted = [r["time"] for r in github_api.minted()]
    assert len(minted) == 2 and done.staged and done.built  # github-token, github-token-all
    assert done.staged[0] < min(minted) and max(minted) < done.built
    assert set(done.seen["files"]) == {"github-token", "github-token-all", "github-permissions"}


@pytest.mark.parametrize("fail, said", [(401, "HTTP 401"), (404, "HTTP 404")])
def test_TOK_11_a_failed_first_mint_stops_the_run_with_what_the_minter_wrote_before_the_image_is_built(
        run, github_api, fail, said):
    github_api.fail = fail
    done = run(config=run.tokens(GH, github=True), PROBE_ASK="")
    assert done.returncode != 0 and done.build is None and done.create is None
    assert "mint-gh-token:" in done.stderr and said in done.stderr and "Bad credentials" in done.stderr


def test_TOK_11_a_first_mint_that_prints_no_token_stops_the_run_before_the_image_is_built(run, github_api):
    github_api.empty = True
    done = run(config=run.tokens(GH, github=True), PROBE_ASK="")
    assert done.returncode != 0 and done.build is None and done.create is None
    assert "github-token" in done.stderr


def test_TOK_12_TOK_13_a_permission_the_installation_lacks_is_asked_at_its_level_or_left_out_and_named(run, github_api):
    github_api.installations["acme/widgets"]["permissions"] = {
        "contents": "read", "pull_requests": "write", "issues": "write", "actions": "write", "workflows": "write", "metadata": "read"}
    done = run.ok(run(config=run.tokens(GH), PROBE_ASK="github-app:repo"))
    [(permissions, repos)] = asked_for(github_api)
    assert permissions == {"contents": "read", "pull_requests": "write", "issues": "write", "actions": "write",
                           "workflows": "write", "metadata": "read"}  # contents capped, checks and statuses left out
    said = done.stdout + done.stderr
    warning = [line for line in said.splitlines() if "⚠" in line and "checks" in line]
    assert warning, said
    assert all(name in warning[0] for name in ("contents", "checks", "statuses"))
    assert run.answer(done, "repo")["token"] == "ghs_7_1"  # minted all the same


# --- TOK-35, TOK-36, TOK-37, TOK-38: what a github-app token asks for ----------------------------

@pytest.mark.parametrize("permissions", [
    {"issues": "read", "pull_requests": "write"},
    {"contents": "write"},
    {},
], ids=["two", "one", "empty"])
def test_TOK_35_TOK_37_an_entrys_permissions_are_asked_for_exactly_whatever_its_access(run, github_api, permissions):
    run.ok(run(config=run.tokens({**GH, "access": "write", "permissions": permissions}), PROBE_ASK="github-app:repo"))
    assert asked_for(github_api) == [({**permissions, "metadata": "read"}, ["widgets"])]


@pytest.mark.parametrize("access", ["write", "merge", "review", "read", None])
def test_TOK_36_TOK_37_without_permissions_an_entry_asks_for_what_its_access_names(run, github_api, access):
    entry = {**GH, **({"access": access} if access else {})}
    run.ok(run(config=run.tokens(entry), PROBE_ASK="github-app:repo"))
    assert asked_for(github_api) == [({**ACCESS[access or "write"], "metadata": "read"}, ["widgets"])]


@pytest.mark.parametrize("entry, named", [
    ({"access": "admin"}, "admin"),
    ({"permissions": {"contents": "admin"}}, "contents: admin"),
    ({"permissions": {"members": "read"}}, "members"),  # an organization permission, no repository one
    ({"permissions": {"no_such_thing": "read"}}, "no_such_thing"),
    ({"permissions": ["contents"]}, "permissions"),
], ids=["access", "level", "organization-permission", "unknown-permission", "not-a-map"])
def test_TOK_38_a_wrong_access_or_permissions_stops_the_run_naming_what_is_wrong(run, entry, named):
    done = run(config=run.tokens({**GH, **entry}, github=True))
    assert done.returncode != 0 and done.build is None and done.create is None
    assert named in done.stderr, done.stderr


# --- TOK-67: the App's key ---------------------------------------------------------------------------

def test_TOK_67_a_github_app_authentication_without_its_private_key_stops_the_run_naming_it(run, github_api):
    github_api.key("coder").unlink()
    done = run(config=run.tokens(GH))
    assert done.returncode != 0 and done.build is None and "'coder'" in done.stderr, done.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_TOK_67_a_private_key_the_user_cannot_read_stops_the_run_naming_the_authentication(run, github_api):
    github_api.key("coder").chmod(0)
    done = run(config=run.tokens(GH))
    assert done.returncode != 0 and done.build is None and "'coder'" in done.stderr, done.stderr


# --- TOK-21, TOK-33, TOK-60, TOK-69: what the token interface answers a run --------------------

def test_TOK_21_a_runs_github_token_is_minted_on_request_scoped_to_its_repo_with_its_entrys_permissions(run, github_api):
    done = run.ok(run(config=run.tokens({**GH, "access": "review"}), PROBE_ASK="github-app:repo github-app:repo"))
    first, second = [a["token"] for a in done.probe]
    assert first != second  # each request minted anew
    assert asked_for(github_api) == [({**ACCESS["review"], "metadata": "read"}, ["widgets"])] * 2
    assert [r["path"] for r in github_api.minted()] == ["/app/installations/7/access_tokens"] * 2


def test_TOK_21_PLG_36_a_failed_mint_is_answered_as_failed_with_the_minters_first_line(run, github_api):
    github_api.fail = 401
    done = run(config=run.tokens(GH), PROBE_ASK="github-app:repo")
    found = run.answer(done, "repo")
    assert found["failed"].startswith("mint-gh-token:") and "HTTP 401" in found["failed"]
    assert "\n" not in found["failed"]


@pytest.mark.parametrize("access, issues", [("write", "write"), ("review", "write"), ("read", "read")])
def test_TOK_33_github_token_all_covers_every_repo_read_only_plus_issues_where_the_runs_token_writes(
        run, github_api, access, issues):
    done = run.ok(run(config=run.tokens({**GH, "access": access}), PROBE_ASK="github-app:all"))
    assert run.answer(done, "all")["token"].startswith("ghs_7_")
    assert asked_for(github_api) == [({**READ_ALL, "issues": issues}, None)]  # no repositories: every one


def test_TOK_33_with_chosen_permissions_issues_are_written_only_where_one_is_written(run, github_api):
    run.ok(run(config=run.tokens({**GH, "permissions": {"contents": "read"}}), PROBE_ASK="github-app:all"))
    run.ok(run(config=run.tokens({**GH, "permissions": {"pages": "write"}}), PROBE_ASK="github-app:all"))
    assert asked_for(github_api) == [(READ_ALL, None), ({**READ_ALL, "issues": "write"}, None)]


def test_TOK_60_what_the_runs_github_token_is_granted_is_answered_capped_minting_nothing(run, github_api):
    github_api.installations["acme/widgets"]["permissions"] = {"contents": "read", "pull_requests": "write", "metadata": "read"}
    done = run.ok(run(config=run.tokens({**GH, "permissions": {"contents": "write", "pull_requests": "write",
                                                               "checks": "read"}}),
                      PROBE_ASK="github-app:granted"))
    assert json.loads(run.answer(done, "granted")["token"]) == {"contents": "read", "pull_requests": "write", "metadata": "read"}
    assert github_api.minted() == []


def test_TOK_69_a_project_groups_run_mints_its_github_token_from_the_apps_first_installation_for_every_repo(run, github_api):
    github_api.order = [9, 7]
    done = run.ok(run("--group", "test", config=run.tokens({**GH, "access": "write"}, repo=""), PROBE_ASK="github-app:repo"))
    assert run.answer(done, "repo")["token"].startswith("ghs_9_")
    assert asked_for(github_api) == [({**READ_ALL, "issues": "write"}, None)]


# --- TOK-10: the installation that owns the repo -------------------------------------------------------

def test_TOK_10_a_github_app_token_comes_from_the_installation_that_owns_the_repo(run, github_api):
    github_api.order = [9, 7]  # the App's first installation is another's
    done = run.ok(run(config=run.tokens(GH, github=True), PROBE_ASK="github-app:repo"))
    assert run.answer(done, "repo")["token"].startswith("ghs_7_")
    asked = [(r["method"], r["path"]) for r in github_api.requests]
    assert ("GET", "/repos/acme/widgets/installation") in asked and ("GET", "/app/installations") not in asked
    assert {p for m, p in asked if m == "POST"} == {"/app/installations/7/access_tokens"}


# --- TOK-40, TOK-61: the paths a push may and may not change ----------------------------------------

@pytest.mark.parametrize("entry, allowed, denied", [
    ({"allowedPaths": ["docs/**", ""], "deniedPaths": ["docs/x/**"]}, '["docs/**"]', '["docs/x/**"]'),  # write by default
    ({"access": "merge", "allowedPaths": ["a/*"]}, '["a/*"]', None),
    ({"permissions": {"contents": "write"}, "deniedPaths": ["b/**"]}, None, '["b/**"]'),
    ({"access": "review", "allowedPaths": ["a/*"], "deniedPaths": ["b/**"]}, None, None),
    ({"permissions": {"contents": "read"}, "allowedPaths": ["a/*"], "deniedPaths": ["b/**"]}, None, None),
    ({"permissions": {}, "allowedPaths": ["a/*"]}, None, None),
    ({"allowedPaths": [], "deniedPaths": [""]}, None, None),
    ({}, None, None),
], ids=["write", "merge", "chosen-write", "review", "chosen-read", "chosen-none", "empty", "none"])
def test_TOK_40_TOK_61_allowed_and_denied_paths_are_handed_on_only_where_the_token_writes_contents(run, entry, allowed, denied):
    done = run.ok(run(config=run.tokens({**GH, **entry}), PROBE_ASK=""))
    assert (done.env.get("PUSH_PATHS"), done.env.get("PUSH_DENIED_PATHS")) == (allowed, denied)


# --- TOK-54, TOK-55, TOK-56, TOK-58: the configuration without a role ------------------------------

def test_TOK_54_TOK_56_a_projects_view_takes_its_groups_host_tokens_scoped_to_its_repo(run, github_api):
    said, answers = run.view(run.tokens({**GH, "access": "write"}, **{"token-auth": {
        "tokens": [{**GH, "auth": "reviewer"}], "hostTokens": [{**GH, "access": "read"}]}}))
    token = [a for a in answers if a["which"] == "repo"][0]["token"]
    assert (token or "").startswith("ghs_7_"), answers
    assert {r["app"] for r in github_api.minted()} == {"7"}  # the group's hostTokens entry (coder), never the role's
    assert asked_for(github_api, "/app/installations/7/")[0] == ({**ACCESS["read"], "metadata": "read"}, ["widgets"])


@pytest.mark.parametrize("entry, permissions", [
    ({"permissions": {"issues": "read", "checks": "read"}}, {"issues": "read", "checks": "read"}),
    ({}, ACCESS["write"]),
    ({"access": "review"}, ACCESS["review"]),
])
def test_TOK_56_a_views_github_token_asks_for_its_entrys_permissions(run, github_api, entry, permissions):
    run.view(run.tokens(**{"token-auth": {"hostTokens": [{**GH, **entry}]}}), PROBE_ASK="github-app:repo")
    assert asked_for(github_api) == [({**permissions, "metadata": "read"}, ["widgets"])]


def test_TOK_56_PLG_36_a_views_failed_mint_says_why_with_the_minters_first_line(run, github_api):
    github_api.fail = 401
    said, answers = run.view(run.tokens(**{"token-auth": {"hostTokens": [GH]}}), PROBE_ASK="github-app:repo")
    assert answers == [{"kind": "github-app", "which": "repo", "token": None}]
    [note] = [n for n in said["notes"] if "no github-app token" in n]
    assert "mint-gh-token:" in note and "HTTP 401" in note


def _with_group(run, sb, token_auth, **env):
    """The project's view with its group's file's token-auth settings `token_auth`, written there as
    they are (a hand-edited file: a name no plugin declares stays in the group's file)."""
    from support.plugins import view_env, view_of
    run.view(run.tokens(), **env)  # the configuration, the probe in the group
    group = sb.tmp / "groups/test.json"
    data = json.loads(group.read_text())
    data.setdefault("plugins", {})["token-auth"] = {**data.get("plugins", {}).get("token-auth", {}), **token_auth}
    group.write_text(json.dumps(data))
    said = view_of(view_env(sb, env))
    answers = [json.loads(n[n.index("{"):]) for n in said["notes"] if n.endswith("}") and "\"which\"" in n]
    return said, answers


def test_TOK_72_a_groups_pollTokens_gives_the_configuration_without_a_role_no_token(run, sb, github_api):
    """TOK-72: the group's file has a github-app entry under `pollTokens` (the former name) alone:
    token-auth does not run in the project's view, mints nothing and answers no token."""
    said, answers = _with_group(run, sb, {"pollTokens": [GH]}, PROBE_ASK="github-app:repo")
    assert "token-auth" not in said["plugins"], said["plugins"]
    assert github_api.minted() == []
    assert all(a["token"] is None for a in answers), answers


def test_TOK_72_TOK_56_beside_hostTokens_a_pollTokens_entry_is_not_read(run, sb, github_api):
    """TOK-72, TOK-56: `hostTokens` asks for read access, `pollTokens` (the former name) beside it for
    write: the view's token is minted from the hostTokens entry alone, with read's permissions."""
    _with_group(run, sb, {"hostTokens": [{**GH, "access": "read"}], "pollTokens": [{**GH, "access": "write"}]},
                PROBE_ASK="github-app:repo")
    assert asked_for(github_api) == [({**ACCESS["read"], "metadata": "read"}, ["widgets"])], asked_for(github_api)


# --- TOK-18 (SECURITY.md): where a run's tokens are ---------------------------------------------------

def test_TOK_18_each_token_is_a_file_of_its_own_in_a_directory_only_the_user_can_reach_mounted_read_only(run):
    done = run.ok(run(config=run.tokens(GH, github=True), PROBE_ASK=""))
    [bind] = [b for b in done.binds if b.split(":")[1] == "/run/credentials"]
    assert bind.endswith(":/run/credentials:ro")
    assert set(done.seen["files"]) == {"github-token", "github-token-all", "github-permissions"}
    assert done.seen["owner"] == os.getuid()
    assert done.seen["mode"] == oct(0o700), f"the tokens' directory has mode {done.seen['mode']}, not 0700"


# --- TOK-17: where the refresh log is -------------------------------------------------------------------

def test_TOK_17_the_run_shows_its_refresh_logs_path_when_it_first_mints_its_tokens(run):
    done = run.ok(run(config=run.tokens(GH, github=True), PROBE_ASK=""))
    [line] = [line for line in done.stdout.splitlines() if "refresh log:" in line]
    assert "github-token" in line
    assert done.seen["log"] is not None  # the log the line names, beside the tokens
    path = line.split("refresh log:")[1].strip().rstrip(")")
    assert os.path.basename(path) == "refresh.log"


# --- TOK-68: a gcp-service-account authentication ------------------------------------------------------

@pytest.mark.parametrize("data, named", [
    ({"serviceAccount": "me@gmail.com"}, "'data'"),
    ({"serviceAccount": "123-compute@developer.gserviceaccount.com"}, "'data'"),  # no project to tell
], ids=["not-a-service-account", "no-project"])
def test_TOK_68_a_wrong_gcp_service_account_authentication_stops_the_run_naming_it(run, sb, data, named):
    auth = json.loads((sb.tmp / "auth.json").read_text())
    auth["data"] = {"type": "gcp-service-account", **data}
    (sb.tmp / "auth.json").write_text(json.dumps(auth))
    done = run(config=run.tokens({"kind": "gcp-service-account", "auth": "data"}), PROBE_ASK="")
    assert done.returncode != 0 and done.build is None and named in done.stderr, done.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_TOK_68_a_credential_file_that_cannot_be_read_stops_the_run_naming_the_authentication(run, sb):
    auth = json.loads((sb.tmp / "auth.json").read_text())
    auth["data"] = {"type": "gcp-service-account", "serviceAccount": "sa@proj.iam.gserviceaccount.com"}
    (sb.tmp / "auth.json").write_text(json.dumps(auth))
    credential = sb.tmp / "auth-files/data/credential"  # its uploaded credentialFile
    credential.parent.mkdir(parents=True)
    credential.write_text("{}")
    credential.chmod(0)
    done = run(config=run.tokens({"kind": "gcp-service-account", "auth": "data"}), PROBE_ASK="")
    assert done.returncode != 0 and done.build is None and "'data'" in done.stderr, done.stderr


def test_TOK_68_a_compute_default_service_account_with_its_project_is_taken(run, sb):
    root = run.copy_plugin("token-auth")
    (root / "gcp-service-account/mint.py").write_text('#!/bin/sh\necho ya29.x\n')
    auth = json.loads((sb.tmp / "auth.json").read_text())
    auth["data"] = {"type": "gcp-service-account", "serviceAccount": "123-compute@developer.gserviceaccount.com",
                    "project": "proj"}
    (sb.tmp / "auth.json").write_text(json.dumps(auth))
    done = run.ok(run(config=run.tokens({"kind": "gcp-service-account", "auth": "data"}), PROBE_ASK=""))
    assert done.env["GCP_PROJECT"] == "proj"


# --- TOK-55 (SECURITY.md) is unchanged; TOK-59: the token alone -----------------------------------

def test_TOK_59_the_token_interface_hands_a_token_alone_never_the_authentication(run, github_api):
    done = run.ok(run(config=run.tokens(GH)))
    secret = github_api.key("coder").read_text().strip()
    for a in done.probe:
        assert a.get("token") and "\n" not in a["token"] and secret not in a["token"]
        assert str(github_api.key("coder")) not in a["token"]


def test_SEC_35_the_host_its_github_app_tokens_are_for_is_a_host_name_alone(run, github_api):
    """SEC-35: answered with the authentication's host, never a token."""
    done = run.ok(run(config=run.tokens(GH), PROBE_ASK="github-app:host"))
    assert run.answer(done, "host")["token"] == github_api.host and github_api.requests == []


def test_SEC_35_the_host_defaults_to_github_com(run, sb):
    auth = json.loads((sb.tmp / "auth.json").read_text())
    del auth["coder"]["host"]
    (sb.tmp / "auth.json").write_text(json.dumps(auth))
    done = run.ok(run(config=run.tokens(GH), PROBE_ASK="github-app:host"))
    assert run.answer(done, "host")["token"] == "github.com"
