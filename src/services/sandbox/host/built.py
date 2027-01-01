"""Layer 3, the sandbox service, host side: the images it built for the plugins and the agents of runs, and their end (SBX-63..SBX-66). It keeps a record of each, by the image's
ID: a name may lead to another image by tomorrow, and a label is inherited by whatever is built on the image.

    built = Built(service)
    built.made(run, caller, name, ids)     they were built under that name for the caller, a plugin or the agent of the run: the current one of the run's project or project group
    built.used(run, ids)                   the run is to have a container of them: the same, for whomever they were built
    with built.answering(run) as note:     what is answered of the images meanwhile is there still: `note(ids)` those that the run is told of
    built.sweep()                          every unused one removed (SBX-64), but those whose name somebody has the turn over just now

A record: {"names": those asked for, "by": [whose: "plugin:<name>" or "agent:<name>"], "runs": [those that had it built, had a container of it or were answered it],
"current": [[whose, `claude-sandbox-<name>`, "project" or "group", that one's name]]}. It is removed last, so that a service killed in between tries again.
"""
from __future__ import annotations

import contextlib
import secrets
import threading

from services.interface.wire import Error
from services.sandbox.host import reach
from services.sandbox.host.sandbox import owner_of, still_there

COLLECTION = {"built-images": ("record", 1)}


def key_of(image: str) -> str:
    return image.removeprefix("sha256:")


def full(name: str) -> str:
    return name if ":" in name else f"{name}:latest"


class Built:
    def __init__(self, service):
        self.service = service
        # Over the records, and over what there is of the images they are of: none goes while a run is told of it, or is to have a container of it. Whoever needs the turn over an
        # image's name too has that first.
        self.lock = threading.RLock()

    # --- the records ------------------------------------------------------------------------------------------------

    def _kept(self, op: str, **args):
        return self.service.kept(f"record.{op}", collection="built-images", **args)

    def _get(self, key: str) -> dict | None:
        found = self._kept("get", key=[key])
        return found["value"] if found and isinstance(found["value"], dict) else None

    def _all(self) -> dict:
        return {found["key"][0]: found["value"] for found in self._kept("list") if isinstance(found.get("value"), dict)}

    def _put(self, key: str, value: dict) -> None:
        self._kept("put", key=[key], value=value)

    @staticmethod
    def _noted(record: dict, run) -> dict:
        return {**record, "runs": [*(r for r in record["runs"] if r != run.id), run.id]}

    def made(self, run, caller, name: str, ids: list[str]) -> None:
        """Called in the turn over the image's name (SBX-53)."""
        by = f"{caller.kind}:{caller.name}"
        with self.lock:
            for key in map(key_of, ids):
                record = self._get(key) or {"names": [], "by": [], "runs": [], "current": []}
                record = {**record, "names": sorted({*record["names"], full(name)}), "by": sorted({*record["by"], by})}
                self._current(key, self._noted(record, run), run, [[by, full(name).partition(":")[0]]])

    def used(self, run, ids: list[str]) -> None:
        with self.lock:
            for key in map(key_of, ids):
                if (record := self._get(key)) is not None:
                    self._current(key, self._noted(record, run), run, [[by, name.partition(":")[0]] for by in record["by"] for name in record["names"]])

    def _current(self, key: str, record: dict, run, of: list) -> None:
        """The record put, the image the current one of the run's project or group, in the place of the one that was."""
        its = [[*one, *owner_of(run.args["env"])[1:]] for one in of]
        for other, held in self._all().items():
            if other != key and (rest := [c for c in held["current"] if c not in its]) != held["current"]:
                self._put(other, {**held, "current": rest})
        self._put(key, {**record, "current": [*(c for c in record["current"] if c not in its), *(c for n, c in enumerate(its) if c not in its[:n])]})

    @contextlib.contextmanager
    def answering(self, run):
        def note(ids: list[str]) -> None:
            for key in map(key_of, ids):
                if (record := self._get(key)) is not None and run.id not in record["runs"]:
                    self._put(key, self._noted(record, run))
        with self.lock:
            yield note

    # --- their end ----------------------------------------------------------------------------------------------------

    def sweep(self) -> None:
        """Whatever fails is logged, and tried again the next time (SBX-66). Sessions start and end meanwhile: nobody's build is waited for."""
        try:
            with self.lock:
                keys = sorted(self._all())
                there = {key_of(i["id"]): i for i in self.service._images()} if keys else {}
        except Error as e:
            self.service.log.warning(f"the unused images of plugins could not be looked for: {e.message}; they are the next time")
            return
        for key in keys:
            try:
                names = sorted(map(full, there.get(key, {}).get("names", ())))
                with contextlib.ExitStack() as turns:
                    for turn in map(self.service._of_image, names):
                        if not turn.acquire(blocking=False):  # it is being built, or a container of it started: that may last, and this is looked at again the next time
                            break
                        turns.callback(turn.release)
                    else:
                        with self.lock:
                            self._look(key, names)
            except Error as e:
                self.service.log.warning(f"the unused image {key[:12]} ({', '.join(there.get(key, {}).get('names') or ['it has no name'])}) could not be removed: {' | '.join(e.message.split(chr(10)))}; it is tried again the next time")  # one line (SBX-66)

    def _look(self, key: str, turns: list[str]) -> None:
        """The image removed where it is unused, and its record where it is gone. `turns`: the names of which the turn is had: one that has another by now is looked at the next time."""
        record = self._get(key)
        if record is None:
            return
        image = next((i for i in self.service._images() if key_of(i["id"]) == key), None)
        if image is not None:
            goes_on = self.service.going_on()
            runs = [r for r in record["runs"] if r in goes_on]
            names = [full(n) for n in image["names"]]
            current = names and any(still_there(self.service.known, kind, name) for _, _, kind, name in record["current"])
            if runs or current or set(names) - set(turns) or set(names) - set(record["names"]) or any(key_of(c["image"]) == key for c in self.service._ask("workload.list", {})):
                if runs != record["runs"]:
                    self._put(key, {**record, "runs": runs})
                return
            self._remove(image, names)
        self._kept("remove", key=[key])

    def _remove(self, image: dict, names: list[str]) -> None:
        """The port removes no image with a name but one that the sandbox's run built: so each name is given an empty one that counts as such, and that is removed."""
        ask = self.service._ask
        for name in names:
            made = ask("image.build", {"name": name, "recipe": f"FROM scratch\nLABEL in-place-of={secrets.token_hex(8)}\n", "labels": {reach.INPUTS: ""}})
            if made["exit"]:
                raise Error("failed", f"its name {name} could not be taken from it: {made['output'].strip()[-300:]}")
            ask("image.remove", {"ids": [i["id"] for i in self.service._named(name) if i["id"] != image["id"]]})
        said = ask("image.remove", {"ids": [image["id"]]})
        for kept in said["kept"]:  # one in neither list was gone already (RTM-20)
            raise Error("failed", kept["reason"])
