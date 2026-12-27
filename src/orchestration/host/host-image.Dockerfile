# The host image, claude-sandbox-host (ARCHITECTURE.md › The host image): what the services' containers run. Its context is laid
# out by stack.py beside this file, never the checkout itself: checkout/ (the code, less its tests and secrets), environment/
# (pyproject.toml, uv.lock), certificates/ (the host's authorities) and commit. It holds no secret and nothing of the user's home.
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv
FROM debian:trixie-slim@sha256:353279db7fe205451ab3aaf24621c31ce51c344b72fc8a1e9e8003dc03833747

# What the sandbox's own host code runs, and each package a plugin's or an agent's manifest names in `hostPackages`.
ARG HOST_PACKAGES=
RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 jq git curl ca-certificates $HOST_PACKAGES \
    && rm -rf /var/lib/apt/lists/*

# The host's own certificate authorities, beside Debian's (STK-16): what a container of this image checks a server against,
# whatever library asks (Python's requests would take a list of its own).
COPY certificates/ /tmp/certificates/
RUN cat /tmp/certificates/* >>/etc/ssl/certs/ca-certificates.crt && rm -r /tmp/certificates
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt

# The Python environment, of uv.lock alone, on Debian's Python; uv itself is not in the image.
COPY environment/ /opt/environment/
RUN --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv \
    cd /opt/environment \
    && UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON=/usr/bin/python3 UV_PYTHON_DOWNLOADS=never UV_NO_CACHE=1 UV_COMPILE_BYTECODE=1 \
       uv sync --frozen --no-dev --no-install-project \
    && rm -r /opt/environment
# /usr/sbin too: Debian has openconnect there.
ENV PATH=/opt/venv/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin

# The user: ssh starts for no uid without an entry. An account of Debian's of that name or ID gives way to it. The home directory
# and the directories on the way to what the stack mounts are the user's own, empty and theirs alone: a runtime would make a
# missing one as root, and the services refuse a state directory that is not the user's.
ARG USER_NAME
ARG USER_UID
ARG USER_GID
ARG USER_HOME
RUN python3 -I -c 'import os, sys; \
name, uid, gid, home = sys.argv[1:]; \
kept = lambda file, *ids: [e for e in open(file).read().splitlines() if e.split(":")[0] != name and e.split(":")[2] not in ids]; \
users, groups = kept("/etc/passwd", uid), kept("/etc/group", gid); \
open("/etc/passwd", "w").write("\n".join([*users, f"{name}:x:{uid}:{gid}::{home}:/bin/sh", ""])); \
open("/etc/group", "w").write("\n".join([*groups, f"{name}:x:{gid}:", ""])); \
os.makedirs(os.path.dirname(home), exist_ok=True); \
own = [home, *(os.path.join(home, d) for d in (".local", ".local/state", ".local/state/claude-sandbox", ".local/state/claude-sandbox/agent", ".local/share", ".config", ".config/claude-sandbox"))]; \
[(os.makedirs(d, exist_ok=True), os.chmod(d, 0o700), os.chown(d, int(uid), int(gid))) for d in own]' \
    "$USER_NAME" "$USER_UID" "$USER_GID" "$USER_HOME"

# The code, as the checkout has it: the files' modes are part of what an agent's image is built from. It is the user's to read,
# as in the checkout, and nobody's to write: a container's root file system is read-only.
COPY --chown=$USER_UID:$USER_GID checkout/ /opt/claude-sandbox/
RUN python3 -m compileall -q /opt/claude-sandbox/src /opt/claude-sandbox/drivers
COPY commit /opt/claude-sandbox.commit
WORKDIR /
