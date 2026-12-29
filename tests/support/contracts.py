"""Each service holds its ops to its shared part (SVC-89): what its hello answers beside what its host/contract.py says."""
from importlib import import_module

# What the service interface gives every service: it is no service's own to say (SVC-15, SVC-35, SVC-36).
EVERY = {"hello", "ping", "open_run", "hold_run", "close_run", "forget_run"}


def of_the_service(folder: str) -> tuple[dict, dict]:
    """(the ops that the service in src/services/<folder> has, those its contract says), each {op: {argument: (its JSON type, whether it must be there)}}."""
    service, contract = (import_module(f"services.{folder}.host.{part}") for part in ("daemon", "contract"))
    own = next(c for c in vars(service).values() if isinstance(c, type) and c.__module__ == service.__name__ and hasattr(c, "hello"))
    has = {op: {name: (its["type"], its["required"]) for name, its in declared["args"].items()} for op, declared in own().hello()["ops"].items() if op not in EVERY}
    return has, {op: {name: (kind, True) if isinstance(kind, str) else kind for name, kind in contract.declared(op).items()} for op in contract.OPS}
