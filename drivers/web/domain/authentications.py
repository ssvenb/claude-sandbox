"""Your authentications (~/.config/claude-sandbox/auth.json): every secret masked when read, and
their files, each at its fixed place.
"""
import json
import os
import re

from infra import storage

from interfaces.driver.host import Die, auth

# What GET /api/auth shows for a secret (a type's `secrets`, auth.types) that is set; PUT back, it keeps the saved value.
MASKED = "(saved, not shown)"


def stored_auth():
    """Your authentications as they are in their file ({} without one). Refused, as auth.load
    refuses it, while its group or others have any permission on it (AUTH-05)."""
    path = auth.auth_file(os.environ)
    if path.exists() and path.stat().st_mode & 0o077:
        raise ValueError(f"{path} holds keys and tokens: make it readable by you alone (chmod 600 {path})")
    try:
        entries = json.loads(path.read_text())
    except FileNotFoundError:
        entries = {}
    except (OSError, ValueError) as e:
        raise ValueError(f"{path} is not valid JSON ({e}): fix it by hand first")
    if not isinstance(entries, dict):
        raise ValueError(f"{path} must hold a JSON object: fix it by hand first")
    return entries


def read_auth():
    """Your authentications with every secret masked, and what each type holds. Keys and tokens are
    only ever written here, never read back: whoever reaches the API does not get them."""
    path = auth.auth_file(os.environ)
    known = auth.types(os.environ)
    secrets = auth.secrets(known)  # of every type: an entry of a type no longer declared is masked too
    entries = {name: {k: MASKED if k in secrets and v not in (None, "") else v for k, v in e.items()}
               if isinstance(e, dict) else e for name, e in stored_auth().items()}
    return {"file": str(path), "exists": path.exists(), "config": entries, "files": auth_files(known),
            "types": {t: {part: list(v) for part, v in held.items()} for t, held in known.items()}}


def file_fields(known):
    """Every field of a declared type that is a file."""
    return sorted({f for held in known.values() for f in auth.fields(held) if auth.file_field(f)})


def auth_files(known):
    """Which files are in place, uploaded or put there by hand: entry name → field → what it is
    (describe_file)."""
    found, fields = {}, file_fields(known)
    for d in sorted(auth.files_dir(os.environ).glob("*/")):
        if not auth.NAME.fullmatch(d.name):
            continue
        have = {f: describe_file(p, f) for f in fields if (p := auth.file_path(os.environ, d.name, f)).is_file()}
        if have:
            found[d.name] = have
    return found


PEM = re.compile(rb"-----BEGIN ([A-Z0-9 ]+)-----")


def describe_file(path, field):
    """What a file of an authentication is, told without a byte of it: its kind (the type of a JSON
    credential, else the label of its first PEM block), its size, and when it was put there."""
    st = path.stat()
    with open(path, "rb") as f:
        head = f.read(MAX_AUTH_FILE)
    if field == "credentialFile":
        try:
            got = json.loads(head)
        except ValueError:
            got = None
        kind = "Not JSON" if not isinstance(got, dict) else {
            "service_account": "Service-account key", "authorized_user": "User credentials",
            "external_account": "Workload identity config"}.get(got.get("type"), "JSON credentials")
    elif m := PEM.search(head):
        label = m.group(1).decode()
        words = [{"RSA": "RSA", "EC": "EC", "DSA": "DSA", "OPENSSH": "OpenSSH"}.get(w, w.lower()) for w in label.split()]
        kind = " ".join(words)
        kind = kind[0].upper() + kind[1:]
    else:
        kind = "Not a PEM key"
    return {"kind": kind, "size": st.st_size, "modified": int(st.st_mtime)}


MAX_AUTH_FILE = 1 << 20


def put_auth_file(name, field, data):
    """Stores an uploaded file at its place for the entry `name`, readable by you alone; `data`
    None deletes it. Whether it is there now (never where: that is no business of the page)."""
    fields = file_fields(auth.types(os.environ))
    if field not in fields:
        raise ValueError(f"{field} is not a file of an authentication (those are: {', '.join(fields)})")
    try:
        path = auth.file_path(os.environ, name, field)
    except Die as e:
        raise ValueError(str(e)) from None
    if data is None:
        path.unlink(missing_ok=True)
    else:
        if not data:
            raise ValueError("the file is empty")
        if len(data) > MAX_AUTH_FILE:
            raise ValueError(f"the file is larger than {MAX_AUTH_FILE >> 10} KiB: not a key")
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(path.parent.parent, 0o700)
        os.chmod(path.parent, 0o700)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    there = path.is_file()
    return {"exists": there, "file": describe_file(path, field) if there else None}


def write_auth(entries):
    """Replaces the authentications' file, readable by you alone, once each entry is a complete one of its type."""
    if not isinstance(entries, dict):
        raise ValueError("the authentications must be a JSON object of entries keyed by name")
    stored, known = None, auth.types(os.environ)
    for name, e in entries.items():
        if not isinstance(e, dict) or e.get("type") not in known:
            raise ValueError(f"{name}: .type must be one of {', '.join(known)}")
        for k in [k for k in e if auth.file_field(k)]:  # a file has its own place (auth.file_path), no path
            del e[k]
        if any(map(auth.file_field, auth.fields(known[e["type"]]))) and not auth.NAME.fullmatch(name):
            raise ValueError(f"{name}: a name with a file takes letters, digits, '_', '-' and '.' only")
        for k in known[e["type"]]["secrets"]:  # left as read_auth showed it: the value saved under this name
            if e.get(k) == MASKED:
                stored = stored_auth() if stored is None else stored
                saved = stored.get(name) if isinstance(stored.get(name), dict) else {}
                if saved.get(k) in (None, "", MASKED):
                    raise ValueError(f"{name}: no {k} saved under this name (renamed?): enter it again")
                e[k] = saved[k]
        try:
            auth.entry(os.environ, name, e["type"], entries, known)
        except Die as err:
            raise ValueError(str(err)) from None
    storage.write_json(auth.auth_file(os.environ), entries, 0o600)
