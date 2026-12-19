"""token-auth's host side: every short-lived token the sandbox holds, minted on this machine from what
never enters the container (a GitHub App's private key, your Google login).

A run's tokens are its role's (`tokens`, per project group: TOK-04), the project's view's its
group's (`hostTokens`: TOK-54), never the one for the other (TOK-55): run.sh fills each kind's
variables (GH_AUTH → GH_APP_ID, GH_PRIVATE_KEY_FILE, GH_HOST; GCP_AUTH → GCP_SERVICE_ACCOUNT, …)
from the list of the configuration a hook or a request is made in, and the entry's `access`,
`permissions`, `allowedPaths` and `deniedPaths` are read from that same list.

    on_start            checks each configured kind's authentication, hands the container the
                        kinds it sets up (TOKEN_AUTH_KINDS: gcp-service-account's identity), the
                        paths a push may change (PUSH_PATHS) and those it may not (PUSH_DENIED_PATHS)
    gcp-token           a timed credential (CRED-06): the run's service account's token, minted by
                        the credentials service, where the run has one
    provide_token       github-app (the run's repo's token, every repo's, what the first is granted:
                        for whoever asks, the github plugin among them, TOK-21, TOK-33, TOK-60) and
                        gcp-service-account: the token alone, never the key (TOK-59)

A view's github-app token is answered with a reuse time of 40 minutes (TOK-73): the credentials
service keeps it that long, in its memory alone; this plugin keeps no token (TOK-58).
"""
import json
import os
import re
import subprocess
from pathlib import Path

from common.host import warn

HERE = Path(__file__).resolve().parent
GITHUB = HERE / "github-app"
GCP = HERE / "gcp-service-account"
KNOWN = json.loads((GITHUB / "permissions.json").read_text())
REFRESH = 2400  # seconds: tokens live an hour; 40 minutes leaves room for failed attempts
KEEP = 40 * 60  # seconds a view's github-app token may be reused for (TOK-73)
GCP_TIMEOUT = 90  # seconds the gcp-token's mint has: its minter's MINT_TIMEOUT, and room
MINT_TIMEOUT = 60
SERVICE_ACCOUNT = re.compile(r"[^@\s]+@[^@\s]+\.gserviceaccount\.com")
FLAGS = {"repo": [], "all": ["--all"], "granted": ["--granted"]}


def register(api):
    api.on_start(start)
    api.provide_token("github-app", github_app, gives=lambda request: bool(request.env.get("GH_AUTH")),
                      answers=("repo", "all", "granted", "host"))
    # A service account's token is one alone: "repo" (it is never asked for another).
    api.provide_token("gcp-service-account", gcp_service_account, gives=lambda request: bool(request.env.get("GCP_AUTH")))
    # Tokens live 1h; every token the container's metadata server hands out has at least 20 min left.
    api.credential("gcp-token", REFRESH, gcp_token, timeout=GCP_TIMEOUT)


# --- the run's host stage -----------------------------------------------------------------------

def kinds(env) -> list:
    """The kinds of token the configuration sets up: those whose authentication run.sh resolved."""
    return [kind for kind, var in (("github-app", "GH_AUTH"), ("gcp-service-account", "GCP_AUTH")) if env.get(var)]


def start(run):
    configured = kinds(run.env)
    # What install.sh builds in: only these kinds' tools (TOK-05, TOK-06). The Dockerfile's default is every kind.
    run.pass_build_arg("TOKEN_AUTH_KINDS", " ".join(configured))
    if not configured:
        return
    run.pass_value("TOKEN_AUTH_KINDS", " ".join(configured))
    if "github-app" in configured:
        github_app_start(run)
    if "gcp-service-account" in configured:
        gcp_start(run)


def github_app_start(run):
    """The App's key checked before anything is built (it is minted with once every host stage is
    done, by whoever registered a credential asking for the token); the entry's permissions, and
    the paths a push may change and those it may not where its token writes contents (TOK-40, TOK-61)."""
    key, name = run.env.get("GH_PRIVATE_KEY_FILE") or "", run.env.get("GH_AUTH") or ""
    if not os.path.isfile(key):
        run.die(f"github-app authentication '{name}' has no private key yet: upload it in the sandbox settings.")
    if not os.access(key, os.R_OK):  # read by your own user (run.sh, the refresher), not by root
        run.die(f"the private key of authentication '{name}' is not readable by {_user()}: upload it in the sandbox settings again.")
    try:
        access, permissions = named_entry_permissions(run.config, without_role=False)
    except ValueError as e:
        run.die(str(e))
    contents = (permissions if permissions is not None else KNOWN["access"][access]).get("contents")
    if contents != "write":
        return
    for key, name in (("allowedPaths", "PUSH_PATHS"), ("deniedPaths", "PUSH_DENIED_PATHS")):
        paths = run.config(f'[.tokens[]? | select(.kind == "github-app") | .{key}][0] // [] '
                           '| map(select(type == "string" and . != ""))', [])
        if paths:
            run.pass_value(name, json.dumps(paths, separators=(",", ":")))


def gcp_start(run):
    account, name = run.env.get("GCP_SERVICE_ACCOUNT") or "", run.env.get("GCP_AUTH") or ""
    if not SERVICE_ACCOUNT.fullmatch(account):
        run.die(f"the serviceAccount of authentication '{name}' must be a service account email "
                f"(…@….iam.gserviceaccount.com), got '{account}'.")
    # A user-managed service account's email names its project; anything else needs the entry's project.
    project = run.env.get("GCP_PROJECT") or ""
    if not project and (m := re.search(r"@([a-z0-9-]+)\.iam\.gserviceaccount\.com$", account)):
        project = m[1]
    if not project:
        run.die(f"cannot tell the project from '{account}'; give authentication '{name}' a project.")
    # Workload identity federation: the host's own credential (e.g. an X.509 cert) instead of a login.
    credential = run.env.get("GCP_CREDENTIAL_FILE") or ""
    if credential and not os.access(credential, os.R_OK):
        run.die(f"the credentialFile of authentication '{name}' is not readable: upload it in the sandbox settings again.")
    run.pass_value("GCP_SERVICE_ACCOUNT", account)
    run.pass_value("GCP_PROJECT", project)
    print(f"☁️  token-auth: {account} (project {project})" + (f" via {credential}" if credential else ""), flush=True)


def _user() -> str:
    try:
        import pwd
        return pwd.getpwuid(os.getuid()).pw_name
    except (ImportError, KeyError):
        return f"uid {os.getuid()}"


# --- the github-app kind --------------------------------------------------------------------------

def entry(config, without_role: bool):
    """The configuration's github-app entry: a run's of its role's `tokens`, a view's of its group's
    `hostTokens`, never the one for the other (TOK-55); None without one."""
    key = "hostTokens" if without_role else "tokens"
    return config(f'[.{key}[]? | select(.kind == "github-app")][0]', None)


def named_entry_permissions(config, without_role: bool) -> tuple:
    """entry_permissions of the configuration's github-app entry; its ValueError names the entry
    (`hostTokens[i]`, `tokens[i]`: TOK-63), as does one for an entry without an authentication."""
    key = "hostTokens" if without_role else "tokens"
    index = config(f'[.{key}[]? | type == "object" and .kind == "github-app"] | index(true)', None)
    found = entry(config, without_role)
    try:
        if isinstance(found, dict) and not (isinstance(found.get("auth"), str) and found["auth"]):
            raise ValueError("a github-app token needs one of your github-app authentications (auth).")
        return entry_permissions(found)
    except ValueError as e:
        raise ValueError(f"{key}[{index}]: {e}" if index is not None else str(e)) from None


def entry_permissions(found) -> tuple:
    """An entry's (access, permissions): what its token may do, `permissions` (a map of repository
    permission to read or write, which wins) or else `access` (default write). ValueError naming
    what is wrong (TOK-38)."""
    found = found if isinstance(found, dict) else {}
    access = found.get("access") or "write"
    if access not in KNOWN["access"]:
        raise ValueError(f"a github-app token's access must be write, merge, review or read (got: {access}).")
    permissions = found.get("permissions")
    if permissions is None:
        return access, None
    if not isinstance(permissions, dict):
        raise ValueError("a github-app token's permissions must map repository permissions to read or write "
                         "(wrong: it is not a map of permission to read or write).")
    wrong = [f"{k}: {v}" for k, v in permissions.items() if k not in KNOWN["names"] or v not in ("read", "write")]
    if wrong:
        raise ValueError("a github-app token's permissions must map repository permissions to read or write "
                         f"(wrong: {', '.join(wrong)}).")
    return access, permissions


def github_app(request):
    """A github-app token for the request's configuration: minted by github-app/mint.py with the App's
    key, which never leaves this machine; for the core's REPO_URL, with the permissions its entry
    asks for (TOK-21, TOK-56), every repo's (TOK-33), or what the repo's is granted (TOK-60). None
    where the configuration has no github-app entry."""
    env = request.env
    if request.without_role and request.which != "host":
        named_entry_permissions(request.config, True)  # a malformed entry mints nothing; the view says so (TOK-63)
    if not env.get("GH_AUTH"):
        return None
    if request.which == "host":  # where its tokens are for: the authentication's host, minting nothing
        return env.get("GH_HOST") or "github.com"
    if not env.get("GH_APP_ID") or not env.get("GH_PRIVATE_KEY_FILE"):
        raise RuntimeError(f"token-auth: github-app authentication '{env['GH_AUTH']}' is not complete (its appId, its private key).")
    access, permissions = named_entry_permissions(request.config, request.without_role)
    mint_env = {**_host_env(env), "GH_APP_ID": env["GH_APP_ID"], "GH_PRIVATE_KEY_FILE": env["GH_PRIVATE_KEY_FILE"],
                "GH_HOST": env.get("GH_HOST") or "github.com", "GH_ACCESS": access,
                "GH_PERMISSIONS": json.dumps(permissions) if permissions is not None else "", "REPO_URL": request.repo}
    # A project group's run (its role orchestrates the group: a project's run of such a role is refused,
    # ORC-157) gets its repo token as every repo's, from the installation owning its repo where it has one
    # (TOK-69, ORC-54): it works on every project of its group.
    group_run = not request.without_role and env.get("ORCHESTRATES") == "1"
    which = "all" if group_run and request.which == "repo" else request.which
    argv = [str(GITHUB / "mint.py"), *FLAGS[which], *(["--all"] if group_run and which == "granted" else [])]
    if not request.without_role:
        return _mint(argv, mint_env)
    return {"token": _mint(argv, mint_env), "reuse": KEEP}  # a view's: reused for 40 minutes (TOK-73)


# --- the gcp-service-account kind -----------------------------------------------------------------

def gcp_service_account(request):
    """A 1-hour access token for the configuration's service account (TOK-28), None without one."""
    if not request.env.get("GCP_AUTH"):
        return None
    return mint_gcp(request.env)


def gcp_token(run):
    """The gcp-token credential's mint, for each run (a job of the credentials service's): the run's
    service account's token, None where the run has none (CRED-06)."""
    if not run.env.get("GCP_AUTH"):
        return None
    return mint_gcp(run.env)


def mint_gcp(env) -> str:
    return _mint([str(GCP / "mint.py")], {**_host_env(env), "GCP_SERVICE_ACCOUNT": env.get("GCP_SERVICE_ACCOUNT") or "",
                                          "GCP_CREDENTIAL_FILE": env.get("GCP_CREDENTIAL_FILE") or ""})


# --- minting ----------------------------------------------------------------------------------------

def _host_env(env) -> dict:
    """What a minter runs with of the configuration's environment: this machine's own (PATH, HOME,
    a proxy, GITHUB_API_URL), none of the kinds' variables but those it is handed."""
    skip = {"GH_AUTH", "GH_APP_ID", "GH_PRIVATE_KEY_FILE", "GH_HOST", "GH_ACCESS", "GH_PERMISSIONS",
            "GCP_AUTH", "GCP_SERVICE_ACCOUNT", "GCP_PROJECT", "GCP_CREDENTIAL_FILE", "PROJECT_CONFIG_JSON"}
    return {k: v for k, v in env.items() if k not in skip}


def _mint(argv: list, env: dict) -> str:
    """What a minter prints: the token alone. Failing, what it said is raised; succeeding, what it
    said besides is a warning (TOK-12)."""
    who = f"{Path(argv[0]).parent.name}/mint.py"
    try:
        done = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=MINT_TIMEOUT, check=False)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{who}: timed out after {MINT_TIMEOUT} s") from None
    except OSError as e:
        raise RuntimeError(f"{who}: {e}") from None
    if done.returncode or not done.stdout.strip():
        raise RuntimeError(done.stderr.strip() or f"{who}: failed (exit status {done.returncode})")
    for line in done.stderr.splitlines():  # what it said besides: a warning each line (TOK-12, LOG-02)
        if line.strip():
            warn("token-auth", line.strip().removeprefix("⚠️").strip().removeprefix("token-auth:").strip())
    return done.stdout.strip()
