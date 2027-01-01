# The stand-in host: systemd as PID 1, Docker Engine 29.10.2 and Compose 5.8.1 under it (as lab/017 and lab/035, and the repository's own stack tests).
FROM docker:29-dind@sha256:2e5afaf0dca61bfd7da2939d4d446772b9fdcd2f9da0d18a4613d4a454dfb30c AS engine
FROM debian:trixie@sha256:a6a49c76a9f57125e5351d1fabd20e68b6ee5a0d4a2346dc95e793f240f081c9
RUN apt-get update && apt-get install -y --no-install-recommends systemd systemd-sysv dbus dbus-user-session libpam-systemd procps iptables iproute2 \
      ca-certificates openssl sudo python3 git jq curl util-linux fuse rsync lsb-release debconf && rm -rf /var/lib/apt/lists/* \
 && systemctl mask getty.target console-getty.service systemd-firstboot.service systemd-networkd-wait-online.service
COPY --from=engine /usr/local/bin/ /usr/local/bin/
COPY --from=engine /usr/local/libexec/docker/ /usr/local/libexec/docker/
RUN rm -f /usr/local/bin/docker-entrypoint.sh /usr/local/bin/dockerd-entrypoint.sh /usr/sbin/policy-rc.d && ln -s /usr/local/bin/runc /usr/local/bin/sysbox-runc \
 && ln -s /usr/local/bin/docker /usr/local/bin/dockerd /usr/bin/ \
 && groupadd -r docker && groupadd -g 1235 nina && useradd -u 1234 -g 1235 -m -s /bin/bash nina && mkdir -p /etc/docker
RUN printf '%s' '{"runtimes": {"sysbox-runc": {"path": "/usr/local/bin/runc"}}, "builder": {"gc": {"enabled": true, "defaultKeepStorage": "40GB"}}, "features": {"containerd-snapshotter": false}, "registry-mirrors": ["https://mirror.gcr.io"]}' >/etc/docker/daemon.json \
 && printf "[Unit]\nDescription=Docker's API\n[Socket]\nListenStream=/run/docker.sock\nSocketMode=0660\nSocketGroup=docker\n[Install]\nWantedBy=sockets.target\n" >/etc/systemd/system/docker.socket \
 && printf '[Unit]\nDescription=Docker Engine\nAfter=docker.socket network.target\nRequires=docker.socket\n[Service]\nType=notify\nExecStart=/usr/local/bin/dockerd -H fd://\nDelegate=yes\nKillMode=process\nLimitNOFILE=infinity\n[Install]\nWantedBy=multi-user.target\n' >/etc/systemd/system/docker.service \
 && systemctl enable docker.service docker.socket
# The lab registry's certificate authority, trusted as a public one is: the command under test is then the very one of the research, with no --insecure-registry.
COPY ca.crt /usr/local/share/ca-certificates/lab-registry.crt
RUN update-ca-certificates
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
