# ASM-35: a stand-in "host" that boots systemd as PID 1 (as lab/017) and runs Docker Engine 29.10.2
# with the compose plugin under it. The Engine's static binaries and the plugin are copied from the
# pinned docker:29-dind image (Debian trixie's docker.io is 26.1.5, older than the isolated mode).
FROM docker:29-dind@sha256:2e5afaf0dca61bfd7da2939d4d446772b9fdcd2f9da0d18a4613d4a454dfb30c AS engine
FROM debian:trixie@sha256:a6a49c76a9f57125e5351d1fabd20e68b6ee5a0d4a2346dc95e793f240f081c9
RUN apt-get update && apt-get install -y --no-install-recommends systemd systemd-sysv dbus libpam-systemd \
      procps iptables nftables iproute2 ca-certificates python3 \
 && rm -rf /var/lib/apt/lists/* \
 && systemctl mask getty.target console-getty.service systemd-firstboot.service
COPY --from=engine /usr/local/bin/dockerd /usr/local/bin/docker /usr/local/bin/docker-proxy \
     /usr/local/bin/docker-init /usr/local/bin/runc /usr/local/bin/containerd-shim-runc-v2 /usr/local/bin/ctr /usr/local/bin/
COPY --from=engine /usr/local/libexec/docker/cli-plugins/docker-compose /usr/local/libexec/docker/cli-plugins/docker-compose
COPY etc/docker.service etc/docker.socket /etc/systemd/system/
RUN groupadd -r docker && systemctl enable docker.service
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
