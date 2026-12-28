"""STK-21, SVC-10: whatever a service keeps by the storage port lies, by its file backend (src/storage/files.py), in a directory that the compose file's template has mounted for it from the stack's
volume: elsewhere in its container nothing can be written, or it would go with that."""
import importlib
import inspect
import posixpath

import pytest
import yaml
from support.harness import REPO

from services.interface.server import Service
from storage import files

HOME = "/home/sandbox"
SERVICES = {name: its for name, its in yaml.safe_load((REPO / "src/broker/compose.yml").read_text())["services"].items() if (REPO / f"src/services/{name.replace('-', '_')}").is_dir()}


def collections(name: str) -> dict:
    """{collection: (its shape, how many parts its keys have)} of the service, as its daemon opens its namespace."""
    module = importlib.import_module(f"services.{name.replace('-', '_')}.host.daemon")
    [service] = [c for _, c in inspect.getmembers(module, inspect.isclass) if issubclass(c, Service) and c.__module__ == module.__name__]
    said = {}
    with pytest.MonkeyPatch.context() as patch:
        if hasattr(module, "Storage"):
            patch.setattr(module, "Storage", lambda of, its, env=None: said.update({of: its}))
        service.namespace(object.__new__(service), {"HOME": HOME})
    return said.get(name, {})


@pytest.mark.parametrize("name", SERVICES)
def test_STK_21_SBX_17_what_a_service_keeps_lies_in_the_volume(name):
    """Regression: what the agents offered last (SBX-17) lay beside the services' directories, where a container keeps nothing."""
    mounted = [v["target"] for v in SERVICES[name]["volumes"] if isinstance(v, dict) and not v.get("read_only")]
    kept = files.Backend(name, collections(name), {"HOME": HOME}).places
    assert bool(kept) == (name != "poll"), f"the check itself: {name} keeps {sorted(kept)}"
    at = {collection: posixpath.join(HOME, files.STATE, *(s.name({n: "key" for n in range(9)}) for s in place)) for collection, place in kept.items()}
    lost = {collection: place for collection, place in at.items() if not any(place.startswith(f"{directory}/") for directory in mounted)}
    assert not lost, f"STK-21: {name} keeps {lost}, and has mounted {mounted}"
