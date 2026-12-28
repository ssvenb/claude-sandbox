# The runtime port and the storage port

What the services ask of the machine, in words that name neither Docker nor a file system, so that either can be replaced without a change of a service.

- **The runtime port** (`host/runtime.py`): containers, networks, volumes, secrets and images. It has one adapter, Docker's (`host/docker.py`, `host/volumes.py`; the installers' part of it, `host/docker_stack.py`). Where root's Docker
  broker is set up the adapter goes through that, and else through this user's own Docker. The operations and their fields are at the head of `host/runtime.py`.
- **The storage port** (`host/storage.py`): records, logs and blobs, each service in a namespace of its own. Its backend is plain files (`src/storage`).
- **The images** (`host/image.py`, `host/stack.py`): the tag of a session's image, whether it has to be built, and the images that the stack runs from. The sandbox's own three have one recipe,
  `host/images.Dockerfile`; what each holds of the code is worked out by `host/contents.py` from the programs that `host/image-contents.json` names. A program or a module more is in an image by itself; a Python package goes
  into the image's group in `pyproject.toml`. `tests/unit/test_images.py` says what is missing or too much.
  `host/configure-build-cache.sh`, which `install-host.sh` calls, gives Docker a build cache that is large enough for them.

`container/` is what a session's container starts with: its entry point and the step from root to the agent's user.

A request that the port does not know, or a field that is wrong, is refused before any backend sees it. Every failure is one of the kinds in `host/__init__.py`, whatever the backend said.
