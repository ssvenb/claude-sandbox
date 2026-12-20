# ASM-16: a "user-built" image with a setuid-root binary in it (the worst a user could put there).
FROM gcc@sha256:88d9a01a358648badc61610626de8e576d67aaa619f013159442fdb304cac595 AS build
COPY whoami_caps.c /src/
RUN gcc -static -O2 -o /src/whoami_caps /src/whoami_caps.c
FROM python@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
COPY --from=build /src/whoami_caps /usr/local/bin/whoami_caps
RUN chown root:root /usr/local/bin/whoami_caps && chmod 4755 /usr/local/bin/whoami_caps \
 && ls -l /usr/local/bin/whoami_caps
