"""netbird's host side. The container gets only a setup key, which can do nothing but enrol a peer
into the groups it was minted for — never the NetBird PAT, which can enumerate and manage every
peer. The authentication NB_AUTH names (auth.json) must be a netbird-pat: the PAT, which stays here
(NB-04), mints a key for this run alone (single-use, ephemeral, expiring after NB_KEY_EXPIRY
seconds, joining .groups: NB-03), handed to the container in a file of its own,
/run/credentials/netbird-setup-key (NB-14), and the exit hook deletes that key and the run's peer
(NB-05). A netbird-setup-key (a key you made) is refused (NB-06): it would enter the container
whole, where the agent could reuse it for as long as it is valid (SEC-09).

A netbird-pat can manage every peer, key and policy of the account, so it never leaves this
process: never in the stage's environment, never on a command line, never passed in. Teardown logs
what fails (and why) rather than failing, and goes on to the peer whatever failed before. As the
PAT's, it runs in the run's process: on the run's end, failure or interrupt (SIGINT, SIGTERM,
SIGHUP), not on a SIGKILL of that process, which leaves the single-use, expiring key and the
ephemeral peer (NB-05; PLG-20's note).
"""
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

CLOUD_URL = "https://api.netbird.io"
TUN = "/dev/net/tun"
TIMEOUT = 30  # seconds a NetBird API call may take
TOKEN = re.compile(r"[A-Za-z0-9_.-]+")  # what a NetBird token is made of
TYPES = ("netbird-pat", "netbird-setup-key")
CREDENTIAL = "netbird-setup-key"  # the run's key, as /run/credentials/<this> (NB-14)


def register(api):
    api.on_start(start)


def start(run):
    # WireGuard needs a tun device and the capability to configure interfaces and routes. Bridge
    # networking is deliberately kept (never --network host), so the peer lives in the container's
    # own netns and cannot see the host's mesh traffic.
    if not os.path.exists(TUN):
        run.die(f"netbird needs {TUN} on the host (load the 'tun' kernel module).")
    run.pass_feature("tun")
    try:
        kind, key, management_url = read_auth(run.env)
    except ValueError as e:
        run.die(str(e))
    # Peer name, as root-init.sh names it: traceable back to this run, and what the teardown deletes.
    if not run.env.get("NB_HOSTNAME") and not run.env.get("RUN_ID"):
        run.die("RUN_ID: parameter null or not set")
    peer = run.env.get("NB_HOSTNAME") or f"sandbox-{run.env['RUN_ID']}"

    if kind != "netbird-pat":
        run.die(f"authentication '{run.env.get('NB_AUTH', '')}' is a netbird-setup-key: a setup key you made would "
                "enter the container, where the agent could reuse it (SEC-09). Use a netbird-pat instead: the "
                "sandbox mints a single-use setup key for each run with it.")
    expiry = run.env.get("NB_KEY_EXPIRY") or "600"
    try:
        api = Api(management_url, key, run.env.get("NB_AUTH", ""))
        key_id, setup_key = mint_setup_key(api, run.config(".groups", []), expiry, peer)
    except ValueError as e:
        run.die(str(e))
    run.on_exit(lambda: teardown(api, key_id, peer))
    print(f"🔑 NetBird: setup key minted for peer {peer} (single-use, ephemeral, {expiry}s)", flush=True)
    # In a file of its own, never a variable (NB-14). It is single-use: the refresh writes the same key again.
    run.register_credential(CREDENTIAL, 86400, lambda: setup_key)
    # Self-hosted management server; unset means NetBird Cloud.
    if management_url:
        run.pass_value("NB_MANAGEMENT_URL", management_url)
    run.pass_value("NB_HOSTNAME", peer)


def warn(text: str) -> None:
    print(f"⚠️  netbird: {text}", file=sys.stderr, flush=True)


# --- the authentication -----------------------------------------------------------------------------

def read_auth(env) -> tuple:
    """The entry NB_AUTH names, from auth.json in SANDBOX_SETTINGS_DIR (AUTH-19, AUTH-24) — this setting fills no variables (it takes
    two types), so the plugin reads the entry itself: (type, key, managementUrl). ValueError naming
    what is wrong (AUTH-05: a file others may read is not used)."""
    name = env.get("NB_AUTH", "")
    if not env.get("SANDBOX_SETTINGS_DIR"):
        raise ValueError(f"NB_AUTH={name}, but SANDBOX_SETTINGS_DIR is not set: there are no authentications to read.")
    file = os.path.join(env["SANDBOX_SETTINGS_DIR"], "auth.json")
    if not os.access(file, os.R_OK):
        raise ValueError(f"NB_AUTH={name}, but there are no authentications at '{file}'.")
    if os.stat(file).st_mode & 0o077:
        raise ValueError(f"authentications '{file}' hold keys and tokens: make the file readable by you alone (chmod 600 {file}).")
    try:
        with open(file) as f:
            entries = json.load(f)
        if not isinstance(entries, dict):
            raise ValueError
    except (ValueError, OSError):
        raise ValueError(f"authentications '{file}' are not valid JSON.") from None
    entry = entries.get(name)
    if entry is None or entry is False:
        raise ValueError(f"no authentication '{name}' in {file}.")
    kind = entry.get("type") if isinstance(entry, dict) else None
    kind = text(kind)
    if kind not in TYPES:
        raise ValueError(f"authentication '{name}' in {file} is a {kind or 'entry without a type'}, "
                         "not a netbird-pat or a netbird-setup-key.")
    key = text(entry.get("key"))
    if not key:
        raise ValueError(f"authentication '{name}' in {file} lacks key.")
    return kind, key, text(entry.get("managementUrl"))


def text(value) -> str:
    """A field as jq's `// "" | tostring` gives it: "" for none (null, false), a string as is,
    anything else as JSON."""
    if value is None or value is False:
        return ""
    return value if isinstance(value, str) else json.dumps(value, separators=(",", ":"))


# --- the NetBird API, with the PAT ------------------------------------------------------------------

class ApiError(Exception):
    """A NetBird API call that failed: refused (an HTTP error), unanswered or not JSON."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The PAT goes to the management server alone: a redirect is a failed call, never followed."""

    def redirect_request(self, *args, **kwargs):
        return None


class Api:
    """The NetBird REST API at the management URL (NetBird Cloud's by default), asked with the PAT."""

    def __init__(self, management_url: str, pat: str, auth: str):
        # The PAT goes into an Authorization header: nothing that could end it, or be no token.
        if not TOKEN.fullmatch(pat):
            raise ValueError(f"the netbird-pat '{auth}' holds characters no NetBird token has.")
        self.base = (management_url or CLOUD_URL).rstrip("/") + "/api"
        self._pat = pat
        self.auth = auth
        self._open = urllib.request.build_opener(_NoRedirect).open

    def __call__(self, method: str, path: str, body=None):
        """The response's JSON (None for an empty body); ApiError where the call failed."""
        headers = {"Authorization": f"Token {self._pat}", "Accept": "application/json"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, separators=(",", ":")).encode()
        # Whatever fails, its reason (as curl said it): an HTTP status, an unreachable host, a bad
        # port, a body that broke off. None of them holds a header, so none the PAT.
        try:
            request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
            with self._open(request, timeout=TIMEOUT) as response:
                answer = response.read()
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
            why = str(e).strip() or type(e).__name__
            if isinstance(e, http.client.HTTPException) and type(e).__name__ not in why:
                why = f"{type(e).__name__}: {why}"  # BadStatusLine's is the line alone
            raise ApiError(f"{method} {path}: {why}") from None
        # RecursionError: an answer nested deeper than the parser goes, a failed call like any (NB-05).
        try:
            return json.loads(answer) if answer.strip() else None
        except (ValueError, RecursionError):
            raise ApiError(f"{method} {path}: its answer is not JSON") from None


def mint_setup_key(api: Api, groups, expiry: str, name: str) -> tuple:
    """This run's key: (its id, the key), single-use, ephemeral, expiring after `expiry` seconds,
    joining `groups` (names or IDs) alone. ValueError naming what is wrong."""
    if not re.fullmatch(r"[0-9]+", expiry) or not 60 <= int(expiry) <= 86400:
        raise ValueError(f"NB_KEY_EXPIRY must be 60 to 86400 seconds, not '{expiry}'.")
    if not isinstance(groups, list) or not groups or not all(isinstance(g, str) and g for g in groups):
        raise ValueError("a netbird-pat needs .plugins[\"netbird\"].groups: the groups (names or IDs) the run's peer may join.")
    # The key takes group IDs; the setting takes either, as the dashboard shows them.
    try:
        found = api("GET", "/groups")
        if not isinstance(found, list) or not all(isinstance(g, dict) for g in found):
            raise ApiError("GET /groups: its answer is not a list of groups")
    except ApiError as e:
        raise ValueError(f"could not list the groups at {api.base} (is the netbird-pat '{api.auth}' valid?): {e}") from None
    have = [g.get(k) for g in found for k in ("id", "name")]
    missing = [g for g in groups if g not in have]
    if missing:
        raise ValueError(f"no group {', '.join(missing)} at {api.base}.")
    no_id = [g["name"] for g in found if g.get("name") in groups and g.get("id") in (None, "")]
    if no_id:
        raise ValueError(f"the group {', '.join(no_id)} at {api.base} has no id.")
    ids = sorted({g["id"] for g in found if g.get("id") in groups or g.get("name") in groups}, key=str)
    body = {"name": name, "type": "one-off", "expires_in": int(expiry), "auto_groups": ids, "usage_limit": 1,
            "ephemeral": True}
    try:
        created = api("POST", "/setup-keys", body)
    except ApiError as e:
        raise ValueError(f"could not create a setup key at {api.base}: {e}") from None
    created = created if isinstance(created, dict) else {}
    key_id, key = text(created.get("id")), text(created.get("key"))
    if not key_id or not key:
        raise ValueError(f"{api.base} created no setup key.")
    return key_id, key


def teardown(api: Api, key_id: str, peer: str) -> None:
    """Once the container is gone, the run's key (spent or not, it enrols nothing more) and the
    run's peer, named `peer`. Never fails, and a failure of one step stops no later one (NB-05): a
    peer it misses is ephemeral anyway."""
    try:
        api("DELETE", f"/setup-keys/{urllib.parse.quote(key_id, safe='')}")
    except ApiError as e:
        warn(f"could not delete setup key {key_id} at {api.base} ({e}); it expires on its own.")
    try:
        peers = api("GET", f"/peers?name={urllib.parse.quote(peer, safe='')}")
        if isinstance(peers, dict):  # out of spec, but the bash took its values as the peers
            peers = list(peers.values())
        if peers is not None and not isinstance(peers, list):
            raise ApiError("GET /peers: its answer is not a list of peers")
    except ApiError as e:
        warn(f"could not list the peers at {api.base} to delete {peer} ({e}); it is ephemeral and goes once offline.")
        return
    ids = [p["id"] for p in peers or [] if isinstance(p, dict) and p.get("name") == peer and "id" in p]
    for found in ids:
        try:
            api("DELETE", f"/peers/{urllib.parse.quote(text(found), safe='')}")
        except ApiError as e:
            warn(f"could not delete peer {peer} ({found}) at {api.base} ({e}); it is ephemeral and goes once offline.")
