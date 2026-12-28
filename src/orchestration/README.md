# The runtime port and the storage port

What the services ask of the machine, in words that name neither Docker nor a file system, so that either can be replaced without a change of a service.

- **The runtime port** (`host/runtime.py`): containers, networks, volumes, secrets and images. It has one adapter, Docker's (`host/docker.py`, `host/volumes.py`). Where root's Docker
  broker is set up the adapter goes through that, and else through this user's own Docker. The operations and their fields are at the head of `host/runtime.py`.
- **The storage port** (`host/storage.py`): records, logs and blobs, each service in a namespace of its own. Its backend is plain files (`src/storage`).
- **The images** (`host/image.py`, `host/stack.py`, the two recipes beside them): the tag of a session's image, whether it has to be built, and the images that the services' stack runs from.
  `host/configure-build-cache.sh`, which `install-host.sh` calls, gives Docker a build cache that is large enough for them.

`container/` is what a session's container starts with: its entry point and the step from root to the agent's user.

A request that the port does not know, or a field that is wrong, is refused before any backend sees it. Every failure is one of the kinds in `host/__init__.py`, whatever the backend said.
