"""A runtime that a service in the test's own process asks in place of the port (orchestration/host/runtime.py): workloads and networks in memory, as the port answers of
them, their ends the test's to say; volumes and secrets by the port itself, which keeps them in files of the service's HOME. Nothing is started, and Docker is asked nothing.

    fake = Fake(service)           `service._ask` is the fake's from here on
    fake.workloads, .networks      {name: as workload.inspect answers it, and `asked`, the request}; {name: as network.list does}
    fake.images                    {id: {"names", "labels"}} of image.list; image.build gives its name to one whose ID is made of the recipe, image.remove leaves one that a workload is of
    fake.asked                     every operation and its fields, in their order
    fake.fails[op] = message       that operation answers `failed` from then on (a function of its fields: where it returns a message)
    fake.add(name, **more)         a workload that somebody else started; fake.ends(name, status) one that ends; fake.log[name] what it printed
    fake.signalled                 [(name, signal)] of what was sent over an attachment, at which the workload ends with status 0, unless its name is in fake.deaf
    fake.up.clear()                the runtime does not answer, until fake.up.set()"""
from __future__ import annotations

import hashlib
import itertools
import queue
import threading

from services.interface.wire import Error


class Quiet:
    """What `workload.watch` answers of a stand-in that tells of nothing: the workloads there are, and no more."""

    def __init__(self, there):
        self.there = there

    def __iter__(self):
        yield self.there
        threading.Event().wait()


class Watch:
    def __init__(self, fake):
        self.told: queue.Queue = queue.Queue()
        with fake.lock:
            self.told.put([dict(w) for w in fake.workloads.values()])
            fake.watches.append(self)

    def __iter__(self):
        while (said := self.told.get()) is not None:
            yield said


class Attached:
    def __init__(self, fake, its):
        self.fake, self.its, self.changed, self.closed = fake, its, threading.Condition(), False

    def send(self, what):
        self.fake.signalled.append((self.its["name"], what["signal"]))
        if self.its["name"] not in self.fake.deaf:
            self.fake.ends(self.its["name"], 0)

    def __iter__(self):
        with self.changed:
            while self.its["state"] == "running" and not self.closed:
                self.changed.wait(0.02)
        if not self.closed:
            yield {"exit": self.its["exit"]}

    def close(self):
        with self.changed:
            self.closed = True
            self.changed.notify_all()


class Fake:
    def __init__(self, service):
        self.port, self.lock, self.ids = service._ask, threading.RLock(), itertools.count(1)
        self.workloads, self.networks, self.log, self.fails = {}, {}, {}, {}
        self.asked, self.watches = [], []
        self.signalled, self.deaf, self.images = [], set(), {}
        self.up = threading.Event()
        self.up.set()
        service._ask = self.ask

    def ask(self, op, args, **how):
        if not self.up.is_set() and not op.startswith(("volume.", "secret.")):
            raise Error("failed", "the runtime does not answer")
        self.asked.append((op, args))
        why = self.fails.get(op)
        if why := why(args) if callable(why) else why:
            raise Error("failed", why)
        its = getattr(self, op.replace(".", "_"), None)
        return self.port(op, args, **how) if its is None else its(**args)

    def of(self, op) -> list:
        return [args for one, args in self.asked if one == op]

    def _tell(self, what):
        for watch in self.watches:
            watch.told.put(what)

    # --- the port's operations -------------------------------------------------------------------------------

    def workload_run(self, name, **asked):
        with self.lock:
            if name in self.workloads:
                raise Error("failed", f"the name {name} is taken")
            its = {"id": f"{next(self.ids):064x}", "name": name, "image": f"sha256:{asked['image']}", "state": "running", "exit": None, "started": "now", "mounts": [],
                   "labels": dict(asked.get("labels") or {}), "networks": {n["name"]: "10.0.0.1" for n in asked.get("networks") or []}, "asked": {"name": name, **asked}}
            self.workloads[name] = its
            self._tell({"started": dict(its)})
        return name

    def add(self, name, **more):
        with self.lock:
            self.workload_run(name, image="x")
            self.workloads[name].update(more)
        return self.workloads[name]

    def ends(self, name, status=0):
        with self.lock:
            self.workloads[name].update(state="ended", exit=status)
            self._tell({"ended": dict(self.workloads[name])})

    def _named(self, name):
        with self.lock:
            for its in self.workloads.values():
                if name in (its["name"], its["id"]):
                    return its
        raise Error("not_found", f"no such container: {name}")

    def workload_inspect(self, name):
        return dict(self._named(name))

    def workload_list(self, labels=None):
        with self.lock:
            return [dict(w) for w in self.workloads.values() if (labels or {}).items() <= w["labels"].items()]

    def workload_log(self, name, tail=None):
        return "\n".join(self.log.get(self._named(name)["name"], "").splitlines()[-(tail or 1 << 20):])

    def workload_remove(self, name):
        with self.lock:
            try:
                its = self._named(name)
            except Error:
                return False
            if its["state"] == "running":
                self.ends(its["name"], 137)
            del self.workloads[its["name"]]
            self._tell({"removed": its["name"]})
            return True

    def workload_attach(self, name, start=None):
        return Attached(self, self._named(name))

    def workload_watch(self, labels=None):
        return Watch(self)

    def network_create(self, name, labels=None, outbound=False):
        with self.lock:
            self.networks.setdefault(name, {"name": name, "labels": dict(labels or {}), "outbound": outbound})

    def network_list(self, labels=None):
        with self.lock:
            return [{**n, "members": [w["name"] for w in self.workloads.values() if n["name"] in w["networks"]]} for n in self.networks.values()
                    if (labels or {}).items() <= n["labels"].items()]

    def network_connect(self, network, name, aliases=()):
        its = self._named(name)
        if network not in self.networks or network in its["networks"]:
            raise Error("failed", f"{name} on {network}")
        its["networks"][network] = "10.0.0.2"

    def network_remove(self, name):
        with self.lock:
            return self.networks.pop(name, None) is not None

    def image_list(self, name=None, built=None):
        with self.lock:
            return [{"id": i, "names": list(its["names"]), "labels": dict(its["labels"]), "created": "now"} for i, its in self.images.items()
                    if (name is None or any(n == name or n.startswith(f"{name}:") for n in its["names"])) and (not built or "claude-sandbox.inputs" in its["labels"])]

    def image_build(self, name, recipe, labels=None, **_):
        with self.lock:
            full, its = name if ":" in name else f"{name}:latest", "sha256:" + hashlib.sha256(recipe.encode()).hexdigest()
            for other in self.images.values():
                other["names"] = [n for n in other["names"] if n != full]
            made = self.images.setdefault(its, {"names": [], "labels": dict(labels or {})})
            made["names"].append(full)
            return {"exit": 0, "output": ""}

    def image_remove(self, ids):
        with self.lock:
            used = {w["image"] for w in self.workloads.values()}
            gone = [i for i in ids if i in self.images and i not in used]
            for i in gone:
                del self.images[i]
            return {"removed": gone, "kept": [{"id": i, "reason": f"conflict: a container uses {i}"} for i in ids if i in self.images]}
