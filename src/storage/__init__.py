"""Layer 1, the storage port's backends, on YOUR machine: what keeps the services' state (ARCHITECTURE.md ›
The storage port). The port alone uses them (src/orchestration/host/storage.py), in the process that asks.

    files.py    plain files under $HOME/.local/state/claude-sandbox, the one backend

A backend is a module with a class `Backend(service, collections, env)`, `collections` as {name: (shape,
parts)}, and the operations below; the port has checked what it hands it. A key is a list of texts, data
bytes; `expect` is handed only where the caller gave one (a version, or None: that there is none).

    record_get(collection, key)                 (data, version), or None
    record_put(collection, key, data, *expect)  the new version
    record_remove(collection, key, *expect)     whether there was one
    record_list(collection, under)              [(key, (data, version) | Broken | OSError), …], in any order
    log_append(collection, key, data, limit)    the position after it; `limit` None for none
    log_read(collection, key, start, most)      (start, data, end), or None; `most` None for all
    log_put(collection, key, data)              the position after it
    log_list(collection, under)                 [key, …], in any order
    log_remove(collection, key)                 whether there was one
    blob_put(collection, key, data), blob_get(collection, key), blob_remove(collection, key)

What it cannot do it raises: one of the errors here, or an OSError. None says anything of an item's content.
A new backend is held to the contract test (src/orchestration/tests/acceptance/test_storage_contract.py).
"""


class Conflict(Exception):
    """The record's version is not the one `expect` names."""


class TooLarge(Exception):
    """The log would hold more than `limit`."""


class Broken(Exception):
    """What is kept cannot be reached or is not what it should be, and why."""
