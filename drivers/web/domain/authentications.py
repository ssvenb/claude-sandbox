"""Your authentications (~/.config/claude-sandbox/auth.json), every secret masked, and their files, each at its fixed place: the driver interface's
settings, which the user's executor reads and saves (USR-19)."""
import os

from interfaces.driver.host import auth, settings


def read_auth():
    """Your authentications with every secret masked, and what each type holds. Keys and tokens are
    only ever saved from here, never read back: no secret reaches this server (SEC-126)."""
    return {"file": str(auth.auth_file(os.environ)), **settings.read("auth"),
            "types": {t: {part: list(v) for part, v in held.items()} for t, held in auth.types(os.environ).items()}}


def write_auth(entries):
    settings.save("auth", entries)


fits = settings.fits  # refuses the size of a file that is too large to be saved


def put_auth_file(name, field, data):
    """Stores an uploaded file at its place for the entry `name`, readable by you alone; `data`
    None deletes it. Whether it is there now (never where: that is no business of the page)."""
    if data is None:
        try:
            settings.remove(f"file:{name}/{field}")
        except settings.NotFound:
            pass
        return {"exists": False, "file": None}
    settings.save_file(name, field, data)
    there = settings.read("auth")["files"].get(name, {}).get(field)
    return {"exists": there is not None, "file": there}
