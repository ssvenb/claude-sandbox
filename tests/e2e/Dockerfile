# A test layer over a built sandbox image; tests/e2e/conftest.py builds it, tests/support/image.py says what is in it.
ARG IMAGE
FROM ${IMAGE}

# Stand-ins, ahead of the real binaries on PATH: the agent itself, gh (no real forge), and the plugins' own.
COPY tests/e2e/bin/ plugins/*/tests/image/bin/ /usr/local/sbin/
# What plays, in the container, a service that would be in one of its own.
COPY plugins/*/tests/image/plugins/ /opt/plugins/
COPY src /opt/e2e/src
COPY tests/e2e/fixtures.sh /tmp/fixtures.sh
COPY plugins/*/tests/image/fixtures/ /tmp/fixtures/
RUN chmod 755 /usr/local/sbin/* && sh /tmp/fixtures.sh && rm -r /tmp/fixtures.sh /tmp/fixtures
