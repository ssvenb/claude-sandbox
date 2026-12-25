"""Layer 3, the sandbox service, host side: what a run has of the runtime port (layer 2) beside its containers, which the
service names, makes and removes: its mirror of /workspace, its plugins' volumes, the secrets of the files its hooks passed, and
a network for each of its containers that has a way out.

    own = Own(service)                 the daemon (daemon.py): its `_ask` is the port's, in the service's HOME
    own.hand(run, who, volume)         `volume` is one the caller `who` was handed; own.holds(run, caller, volume)
    own.mounts(run, caller, source, readonly)  whether it may mount that in a container it starts (SBX-42, SBX-50); own.answered(…)
    own.mirror(run, who, said)         the run's mirror, made or emptied for the first that asks (MIR-01, MIR-03, MIR-08)
    own.sweep(run, over, said)         the mirrors of runs that are over, removed (MIR-11)
    own.plugin_volume(run, plugin, name)       (SBX-37), and own.forget(run_id) once the run is deleted for good
    own.files(run, files)              the secret that holds them (PLG-70)
    own.network(run, container)        an outbound network for that container alone (NET-04)
    own.clear(run, said)               the run is over: its plan's files, its files, its mirror (MIR-04) and its networks (NET-07) gone
    own.sweep_networks(is_open)        as the service starts: those of runs that are not open (NET-07)

`said(which, text)` tells the run's user (SBX-20). What a run's record keeps of it is its state's: `volumes`, `answered`, `mirror`, `files`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading

from common.host import warning
from orchestration.host.runtime import DATE, REPO
from services.interface.wire import Error
from services.sandbox.host import planned
from services.sandbox.host.reach import Sockets
from services.sandbox.host.spec import workload

RUN_ID = re.compile(r"[0-9a-f]{6}")
RUN, HOME = "claude-sandbox.run", "claude-sandbox.home"  # a network's labels: whose it is, of which HOME's service
TIED = "claude-sandbox.tied"  # a container's: the run to whose session the service started it tied (SBX-13)
KEEPS = ("job", "mirror", "files", "plan")  # what a closing run's record keeps of its state: what is still to end, and to remove


def run_id_of(run) -> str:
    """The run's RUN_ID: its environment's, else the first part of its id on the services."""
    found = (run.args.get("env") or {}).get("RUN_ID") or run.id.split("-", 1)[0]
    if not RUN_ID.fullmatch(found):
        raise Error("bad_request", f"run {run.id} has no RUN_ID (6 hex chars) to name its volumes after")
    return found


def repo_name(env: dict) -> str:
    """MIR-01: the last part of the project's repo URL without .git, `repo` where it has none."""
    name = (env.get("REPO_URL") or "repo").rstrip("/").rsplit("/", 1)[-1] or "repo"
    if name.endswith(".git") and name != ".git":
        name = name[:-len(".git")]
    return name.rsplit(":", 1)[-1]


class Own:
    def __init__(self, service):
        self.service = service
        self.mirrors = threading.Lock()  # over which mirrors there are: a run's is not swept as it is made

    def ask(self, op: str, args: dict):
        return self.service._ask(op, args)

    # --- whose a volume is (PLG-71) ----------------------------------------------------------------------

    def hand(self, run, who: str, volume: str) -> None:
        """Called with the run's lock held, which the caller then keeps the run with."""
        holders = run.state.setdefault("volumes", {}).setdefault(volume, [])
        if who not in holders:
            holders.append(who)

    def holds(self, run, caller, volume: str) -> bool:
        """Whether a service handed the caller that volume: this one, or the agent service the agent its home copy."""
        if caller.identity in (run.state.get("volumes") or {}).get(volume, ()):
            return True
        if caller.kind != "agent" or volume != f"home/{caller.name}/{run_id_of(run)}":
            return False
        try:
            self.ask("volume.path", {"name": volume})
            return True
        except Error:
            return False

    def answered(self, run, caller, entries: list) -> None:
        """What plugin_spec answers the caller, whose mounts it may then make in a container of its own, writable only where
        they are writable there (SBX-42). Called with the run's lock held."""
        mine = run.state.setdefault("answered", {}).setdefault(caller.identity, {})
        for mount in workload(entries)["mounts"]:
            source = json.dumps(mount["source"], sort_keys=True)
            mine[source] = mine.get(source, False) or not mount["readonly"]

    def mounts(self, run, caller, source: dict, readonly: bool) -> bool:
        """SBX-42, SBX-50: whether the caller may mount `source` in a container it starts: by what was handed it, and nothing asked of the
        runtime. A path of the host is one of the run's sockets' directories; elsewhere, one that plugin_spec answered it: a run's of
        before stage 4's part 4.3b1."""
        if "host_path" in source and (leads := self.sockets(run, source["host_path"])) is not None:
            return leads
        volume = source.get("volume")
        if volume is not None and (volume == f"home/{run.args.get('agent')}/{run_id_of(run)}"
                                   or caller.identity in (run.state.get("volumes") or {}).get(volume, ())):
            return True
        writable = (run.state.get("answered") or {}).get(caller.identity, {}).get(json.dumps(source, sort_keys=True))
        return writable is not None and (readonly or writable)

    def sockets(self, run, path: str) -> bool | None:
        """Whether a path of the host leads to a directory of the run's sockets (reach.py)."""
        return Sockets(self.service.dir.parent, run).has(path)

    # --- the mirror ------------------------------------------------------------------------------------------

    def mirror(self, run, who: str, said) -> tuple[str, bool]:
        """The run's mirror, and whether this made it; Error where it cannot be made, or not emptied (MIR-10). Called with the
        run's lock held."""
        volume = f"workspace/{run_id_of(run)}"
        made = run.state.get("mirror") != volume
        if made:
            with self.mirrors:
                env = run.args.get("env") or {}
                labels = {REPO: repo_name(env), **({DATE: env["RUN_DATE"]} if env.get("RUN_DATE") else {})}
                there = next((v for v in self.ask("volume.list", {}) if v["name"] == volume), None)
                if there is not None and os.listdir(path := self.ask("volume.path", {"name": volume})):
                    # A clone refuses a target that is not empty: all that is lost is what the container before never pushed.
                    said("err", warning("workspace mirror", f"clearing {path} so the run can populate /workspace from scratch"))
                    try:
                        self.ask("volume.remove", {"name": volume})
                    except Error as e:
                        raise Error(e.kind, f"{path} has to be empty for the run to start: {e.message}") from None
                if there is not None:
                    labels = there["labels"]  # the folder it was in (MIR-03)
                self.ask("volume.create", {"name": volume, "labels": labels})
                run.state["mirror"] = volume
            said("out", f"📂 /workspace is mirrored to {self.ask('volume.path', {'name': volume})} on this machine")
        self.hand(run, who, volume)
        return volume, made

    def sweep(self, run, over, said) -> None:
        """Every mirror of a run whose RUN_ID is `over()`, asked again as each is removed."""
        for volume in [v["name"] for v in self.ask("volume.list", {}) if v["name"].startswith("workspace/")]:
            with self.mirrors:
                if over(volume.partition("/")[2]):
                    self._remove(run, volume, said, ", the mirror of a run that is over")

    def _remove(self, run, volume: str, said, why: str = "") -> None:
        try:
            path = self.ask("volume.path", {"name": volume})
        except Error:
            return  # gone already
        said("out", f"🧹 Removing {path}{why}")
        try:
            self.ask("volume.remove", {"name": volume})
        except Error as e:  # MIR-05: it names the directory, and how to remove it
            said("err", warning("sandbox", e.message))
            self.service.log.warning(f"run {run.id}: {e.message}")

    # --- the plugins' volumes ------------------------------------------------------------------------------------

    def plugin_volume(self, run, caller, name: str) -> str:
        """Called with the run's lock held."""
        volume = f"plugin/{caller.name}/{run_id_of(run)}/{name}"
        self.ask("volume.create", {"name": volume})
        self.hand(run, caller.identity, volume)
        return volume

    def forget(self, run_id: str) -> None:
        """Every volume of the run's plugins gone (SBX-37), and what the agent service left of its home copy, whoever wrote it (SBX-47); Error, once each
        was tried, where one is left."""
        plain, left = run_id.split("-", 1)[0], []
        for volume in [v["name"] for v in self.ask("volume.list", {})]:
            if volume.startswith(("plugin/", "home/")) and volume.split("/")[2] == plain:
                try:
                    self.ask("volume.remove", {"name": volume})
                except Error as e:
                    left.append(e.message)
        if left:
            raise Error("failed", "; ".join(left))

    # --- files -------------------------------------------------------------------------------------------------------

    def files(self, run, files: dict) -> str:
        """Called with the run's lock held."""
        secret = f"sandbox/{run.id}-{secrets.token_hex(4)}"
        run.state.setdefault("files", []).append(secret)
        self.service.save(run)  # before it is there: whatever becomes of this daemon meanwhile, it is removed with the run
        for name, data in files.items():
            self.ask("secret.put", {"name": secret, "key": name, "data": data})
        return secret

    # --- networks ------------------------------------------------------------------------------------------------------

    def home(self) -> str:
        return hashlib.sha256(os.path.realpath(self.service.home).encode()).hexdigest()[:16]

    def network(self, run, container: str) -> str:
        """The outbound network of the run's container `container`, made where it is not there."""
        name = f"{run.id}-{hashlib.sha256(container.encode()).hexdigest()[:8]}-out"
        self.ask("network.create", {"name": name, "outbound": True, "labels": {
            RUN: run.id, HOME: self.home(), "claude-sandbox.container": container}})
        return name

    def drop_network(self, run, container: str) -> None:
        self.ask("network.remove", {"name": f"{run.id}-{hashlib.sha256(container.encode()).hexdigest()[:8]}-out"})

    def sweep_networks(self, is_open) -> None:
        """Every network of this HOME's whose run is not `is_open(run)`, which is asked as each is removed, that run held."""
        for network in self.ask("network.list", {"labels": {HOME: self.home()}}):
            run_id = network["labels"].get(RUN, "")
            with self.service.turn_of(run_id):
                if not is_open(run_id):
                    self.ask("network.remove", {"name": network["name"]})

    # --- the run is over -------------------------------------------------------------------------------------------

    def clear(self, run, said) -> None:
        """Each tried, whatever becomes of the others."""
        if run.state.get("plan"):
            self._tried(run, "the files of its plan", lambda: planned.drop(self.service.run_dir(run.id)))
        for secret in run.state.get("files") or []:
            self._tried(run, "the files its hooks passed", lambda: self.ask("secret.remove", {"name": secret}))
        if run.state.get("mirror"):
            with self.mirrors:
                self._remove(run, f"workspace/{run_id_of(run)}", said)
        self._tried(run, "its networks", lambda: [self.ask("network.remove", {"name": n["name"]}) for n in self.ask(
            "network.list", {"labels": {HOME: self.home(), RUN: run.id}})])

    def _tried(self, run, what: str, fn) -> None:
        try:
            fn()
        except Error as e:
            self.service.log.warning(f"run {run.id}: {what} could not be removed: {e.message}; a network is looked for again when the service starts")
