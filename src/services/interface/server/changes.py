"""What a service keeps of what the user has entered, followed by whoever goes by it (USR-05, USR-09):

    changes = Changes(service, versions)
    service.op("changes", args={"names": "array"}, callers=…, stream=True)(changes.stream)
                                                        {names: [name, …]} → {"ok": {name: its version}}, then
                                                        {"event": {"changed": name, "version": …}} each time one of them is another
    changes.saved(name, …)                              after each save and removal, one that holds what it held before among them
    changes.look()                                      what versions() goes by has changed
    changes.followed()                                  the names that somebody follows now

A name is one of what the service keeps (`project:<name>`, `auth:<entry>`). Its version is a JSON value that is another once it was saved again; None where there is
none. `versions(name)` answers what the storage port says of it now, by which a change is seen that was made while the service was away; saved() adds that it was
saved, since what the port says stays the same where the content does."""
from __future__ import annotations

import threading
import time

LOOK = 0.2  # seconds between two looks at whether the client is still there


class Changes:
    def __init__(self, service, versions):
        self.service, self.versions = service, versions
        self.changed = threading.Condition()
        self.count, self.stamps = 0, {}
        self.streams: dict = {}  # each stream that goes on: the names it follows

    def saved(self, *names: str) -> None:
        with self.changed:
            self.count += 1
            self.stamps.update({name: time.time_ns() for name in names})
            self.changed.notify_all()

    def look(self) -> None:
        """What versions() says may be another now."""
        self.saved()

    def followed(self) -> set:
        with self.changed:
            return {name for names in self.streams.values() for name in names}

    def version(self, name: str):
        kept = self.versions(name)
        return None if kept is None else [kept, self.stamps[name]] if name in self.stamps else kept

    def stream(self, call, names):
        me, names = object(), {name for name in names if isinstance(name, str)}
        with self.changed:
            self.streams[me] = names
        try:
            yield from self._told(call, names)
        finally:
            with self.changed:
                del self.streams[me]

    def _told(self, call, names: set):
        seen = self.count
        told = {name: self.version(name) for name in names}
        yield dict(told)
        while not (call.closed.is_set() or self.service.stopping.is_set()):
            with self.changed:
                self.changed.wait_for(lambda: self.count != seen, LOOK)
                if seen == self.count:
                    continue
                seen = self.count
            for name in names:
                if (now := self.version(name)) != told[name]:
                    told[name] = now
                    yield {"changed": name, "version": now}
