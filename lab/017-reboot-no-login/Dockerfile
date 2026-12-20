# ASM-17 (and ASM-14's unit half): a stand-in "host" that boots systemd as PID 1 and runs Docker
# (docker.io from trixie) under it, with python3 for the real broker.
FROM debian:trixie@sha256:a6a49c76a9f57125e5351d1fabd20e68b6ee5a0d4a2346dc95e793f240f081c9
RUN apt-get update && apt-get install -y --no-install-recommends systemd systemd-sysv dbus libpam-systemd \
      docker.io docker-cli procps python3 iptables ca-certificates uidmap \
 && rm -rf /var/lib/apt/lists/* \
 && systemctl mask getty.target console-getty.service systemd-firstboot.service
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
