# A test layer over a built sandbox image; tests/e2e/test_image.py builds and boots it.
ARG IMAGE
FROM ${IMAGE}

# Stand-ins, ahead of the real binaries on PATH: the agent itself, gh (no real GitHub) and the
# NetBird client (no real mesh).
COPY tests/e2e/bin/ /usr/local/sbin/
# Plays the host half of the credential proxy, which run.sh would start on the host.
COPY tests/e2e/e2e-upstream /opt/plugins/e2e-upstream
# In a checkout's layout: it writes through common.host (LOG-01, LOG-08), found from where it is.
COPY src/common /opt/e2e/src/common
COPY src/services/credproxy/host/proxy.py /opt/e2e/src/services/credproxy/host/proxy.py
COPY tests/e2e/fixtures.sh /tmp/fixtures.sh
RUN chmod 755 /usr/local/sbin/* && sh /tmp/fixtures.sh && rm /tmp/fixtures.sh
