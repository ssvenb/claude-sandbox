"""token-auth's host side: its credentials library (host/credentials.sh), the tokens list run.sh
resolves into one variable per kind (src/orchestrator/config.py), and the migration of the retired
github-auth and gcp-auth sections. Its kinds' host stages are in test_token_auth.py, beside this."""
import json
import os
import re
import time

import pytest
from support.harness import REPO, orchestrator

from orchestrator import auth, config, plugins

CREDS = ". plugins/token-auth/host/credentials.sh\n"


# --- host/credentials.sh: minting, refreshing, the /run/credentials mount --------------------

@pytest.mark.parametrize("args, message", [
    ("Bad_Name 60 mint", "must be lowercase letters"),
    (".hidden 60 mint", "must be lowercase letters"),
    ("tok 59 mint", "at least 60 seconds"),
    ("tok soon mint", "at least 60 seconds"),
    ("tok 60 not_a_function", "is not a shell function"),
])
def test_register_credential_validates(sb, args, message):
    sb.bash(CREDS + f"mint() {{ echo t; }}\nPLUGIN_NAME=demo\nregister_credential {args}").dies(message)


def test_minting_replaces_the_file_and_a_failure_keeps_the_old_one(sb):
    d = sb.tmp / "creds"
    d.mkdir()
    run = sb.bash(CREDS + f'CREDENTIALS_DIR="{d}"\n'
                  'good() { echo fresh; }\nbad() { echo partial; return 1; }\nempty() { :; }\n'
                  'credential_mint tok good\n'
                  'credential_mint tok bad && echo "bad succeeded"\n'
                  'credential_mint tok empty && echo "empty succeeded"\n'
                  'cat "$CREDENTIALS_DIR/tok"; ls -A "$CREDENTIALS_DIR"').ok()
    assert run.out == "fresh\ntok\n"


def test_no_credentials_means_no_mount(sb):
    assert sb.bash(CREDS + "credentials_start").ok().spec == []


def test_credentials_are_minted_and_mounted_read_only(sb):
    run = sb.bash(CREDS + 'mint() { echo "token-1"; }\nregister_credential tok 3600 mint\ncredentials_start\n'
                  'stat -c "%a" "$CREDENTIALS_ROOT" "$CREDENTIALS_DIR" "$CREDENTIALS_DIR/tok"\n'
                  'echo "root=$CREDENTIALS_ROOT"').ok()
    root = run.out.split("root=")[1].strip()
    [mount] = run.mounts
    assert mount == f"{root}/credentials:/run/credentials:ro"
    assert "700\n755\n644\n" in run.out
    assert "🔑 Credentials: tok" in run.out
    assert not os.path.exists(root), "the credentials dir outlived run.sh"


def test_a_credential_that_cannot_be_minted_fails_the_run(sb):
    sb.bash(CREDS + 'mint() { echo "no key here" >&2; return 1; }\nregister_credential tok 60 mint\n'
            'credentials_start').dies("Could not mint credential 'tok':\nno key here")


def test_refresher_follows_the_wall_clock(sb):
    """sleep is stubbed to return at once and the clock to jump 61s per reading — a run that keeps
    getting suspended — so each round of the refresher finds the credential due."""
    clock = sb.tmp / "clock"
    clock.write_text(str(int(time.time())))
    sb.stub("sleep", "/bin/sleep 0.05\n")
    sb.stub("date", f'if [ "$1" = +%s ]; then n=$(( $(cat {clock}) + 61 )); echo $n >{clock}; echo $n; '
                    'else exec /bin/date "$@"; fi\n')
    counter = sb.tmp / "count"
    counter.write_text("0")
    run = sb.bash(CREDS + f'mint() {{ n=$(( $(cat {counter}) + 1 )); echo $n >{counter}; '
                  '[ "$n" -ne 3 ] || return 1; [ "$n" -le 5 ] || n=5; echo "token-$n"; }\n'
                  'register_credential tok 60 mint\ncredentials_start\n'
                  'for _ in $(seq 100); do [ "$(cat "$CREDENTIALS_DIR/tok")" = token-5 ] && break; /bin/sleep 0.05; done\n'
                  'cat "$CREDENTIALS_DIR/tok"; cat "$CREDENTIALS_LOG"').ok()
    lines = run.out.splitlines()
    assert "token-5" in lines
    log = "\n".join(lines)
    assert "refreshed tok" in log
    assert "could not refresh tok; retrying in a minute" in log



def test_the_refresher_stops_with_the_stages_shell_even_if_it_was_killed(sb):
    """kill -9 leaves no exit hook to run: the refresher notices its shell is gone."""
    sb.stub("sleep", "/bin/sleep 0.05\n")
    pid = sb.tmp / "pid"
    sb.bash(CREDS + f'mint() {{ echo t; }}\nregister_credential tok 60 mint\ncredentials_start\n'
            f'echo "$CREDENTIALS_PID" >{pid}\nkill -9 $$')
    status = f"/proc/{pid.read_text().strip()}/status"
    for _ in range(100):
        if not os.path.exists(status) or "\nState:\tZ" in open(status).read():
            break
        time.sleep(0.05)
    else:
        raise AssertionError("the refresher outlived its shell")


# --- the tokens list: one variable per kind ---------------------------------------------------------

def tokens(sb, value, **env):
    """The variables the project's tokens set, or the refusal's message."""
    sb.config({"plugins": {"token-auth": {"tokens": value}}})
    env = sb._env(env)
    try:
        config.apply_settings(env, config.load_project(env))
    except orchestrator.Die as e:
        return f"❌ {e}"
    return {k: env[k] for k in ("GH_AUTH", "GCP_AUTH") if k in env}


def test_each_token_names_the_authentication_of_its_kind(sb):
    assert tokens(sb, []) == {}
    assert tokens(sb, [{"kind": "github-app", "auth": "coder"}]) == {"GH_AUTH": "coder"}
    assert tokens(sb, [{"kind": "gcp-service-account", "auth": "data"}, {"kind": "github-app", "auth": "coder"}]) \
        == {"GH_AUTH": "coder", "GCP_AUTH": "data"}


def test_set_still_swaps_a_kinds_authentication(sb):
    """pr-review's review runs with --set GH_AUTH=reviewer: the variable is a setting's."""
    sb.config({"plugins": {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]}}})
    env = sb._env({})
    config.apply_settings(env, config.load_project(env), {"GH_AUTH": "reviewer"})
    assert env["GH_AUTH"] == "reviewer"


@pytest.mark.parametrize("value, message", [
    ({"kind": "github-app"}, "tokens must be a list"),
    (["coder"], r"tokens\[0\] must be an object"),
    ([{"kind": "gitlab", "auth": "x"}], r"tokens\[0\]\.kind must be one of: github-app, gcp-service-account"),
    ([{"kind": "github-app"}], r"tokens\[0\]\.auth must name one of your github-app authentications"),
    ([{"kind": "github-app", "auth": "a"}, {"kind": "github-app", "auth": "b"}],
     r"tokens\[1\]: a second github-app entry; there is one of each kind at most"),
])
def test_a_malformed_tokens_list_is_refused(sb, value, message):
    assert re.search(message, tokens(sb, value)), tokens(sb, value)


def test_a_tokens_authentication_must_be_of_its_kind(sb):
    """The entry fills the kind's variables (GH_APP_ID, …) only if it is one: else the run stops."""
    file = sb.home / ".config/claude-sandbox/auth.json"
    file.parent.mkdir(parents=True)
    file.write_text(json.dumps({"data": {"type": "gcp-service-account", "serviceAccount": "sa@p.iam.gserviceaccount.com"}}))
    file.chmod(0o600)
    found = {p.name: p for p in plugins.discover(REPO / "plugins")}
    env = {"HOME": str(sb.home), "GH_AUTH": "data"}
    with pytest.raises(orchestrator.Die, match="token-auth: GH_AUTH=data: Authentication 'data' in .* is a gcp-service-account, not a github-app"):
        auth.apply_auth(env, [("token-auth", found["token-auth"].settings)])
    env = {"HOME": str(sb.home), "GCP_AUTH": "data"}
    assert auth.apply_auth(env, [("token-auth", found["token-auth"].settings)]) == ["data"]
    assert env["GCP_SERVICE_ACCOUNT"] == "sa@p.iam.gserviceaccount.com"


# --- migrating the retired github-auth and gcp-auth sections ----------------------------------------

@pytest.mark.parametrize("old, new, notes", [
    ({"github-auth": {"auth": "coder"}}, {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]}},
     ['.plugins["github-auth"] → .plugins["token-auth"].tokens: {"kind": "github-app", "auth": "coder"}']),
    # gcp-auth was off by default: its auth alone named nothing that ran.
    ({"github-auth": {"auth": "coder"}, "gcp-auth": {"auth": "data"}, "git-workspace": {"branchPrefix": "x"}},
     {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]}, "git-workspace": {"branchPrefix": "x"}},
     ['.plugins["github-auth"] → .plugins["token-auth"].tokens: {"kind": "github-app", "auth": "coder"}',
      '.plugins["gcp-auth"] dropped: it was off']),
    ({"github-auth": {"enabled": False, "auth": "coder"}, "gcp-auth": {"enabled": True, "auth": "data"},
      "token-auth": {"enabled": True}},
     {"token-auth": {"enabled": True, "tokens": [{"kind": "gcp-service-account", "auth": "data"}]}},
     ['.plugins["github-auth"] dropped: it was off',
      '.plugins["gcp-auth"] → .plugins["token-auth"].tokens: {"kind": "gcp-service-account", "auth": "data"}']),
    ({"github-auth": {}}, {}, ['.plugins["github-auth"] dropped: it named no authentication']),
    ({"git-workspace": {}}, {"git-workspace": {}}, []),
])
def test_retired_sections_become_tokens(old, new, notes):
    project = {"repo": "r", "plugins": old}
    assert config.migrate(project) == notes
    assert project == {"repo": "r", "plugins": new}


@pytest.mark.parametrize("old, message", [
    ({"github-auth": {"auth": "c"}, "token-auth": {"tokens": []}},
     r'\.plugins\["github-auth"\]: retired \(token-auth replaced it\), and \.plugins\["token-auth"\]\.tokens is set too'),
    ({"gcp-auth": "on"}, r'\.plugins\["gcp-auth"\] must be an object'),
])
def test_a_file_in_both_shapes_is_refused(old, message):
    with pytest.raises(ValueError, match=message):
        config.migrate({"plugins": old})


def test_run_sh_reads_an_old_file_in_the_new_shape(sb):
    sb.config({"plugins": {"github-auth": {"auth": "coder"}}})
    env = sb._env({})
    project = config.load_project(env)
    assert project.config["plugins"] == {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]}}
    assert project.migrated and config.apply_settings(env, project) == ["plugins.token-auth.tokens"]
    assert env["GH_AUTH"] == "coder"
    sb.config({"plugins": {"github-auth": {"auth": "c"}, "token-auth": {"tokens": []}}})
    sb.staged("").dies("retired (token-auth replaced it)")
