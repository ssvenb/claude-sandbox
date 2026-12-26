# A test layer over a built sandbox image; tests/e2e/test_image.py builds and boots it.
ARG IMAGE
FROM ${IMAGE}

# Stand-ins, ahead of the real binaries on PATH: the agent itself, gh (no real GitHub) and the
# NetBird client (no real mesh).
COPY tests/e2e/bin/ /usr/local/sbin/
# Plays the credential proxy, a service in a container of its own, and an upstream behind it.
COPY tests/e2e/e2e-upstream /opt/plugins/e2e-upstream
COPY src /opt/e2e/src
COPY tests/e2e/fixtures.sh /tmp/fixtures.sh
RUN chmod 755 /usr/local/sbin/* && sh /tmp/fixtures.sh && rm /tmp/fixtures.sh
