# What the stand-in services, clients and sidecars run in. Not part of what is tested.
FROM python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f
RUN apt-get update -q && apt-get install -qy --no-install-recommends iproute2 tcpdump curl openssl sudo procps postgresql-client openssh-client openssh-server git socat >/dev/null \
 && rm -rf /var/lib/apt/lists/* && mkdir -p /run/sshd \
 && useradd -m -u 1000 nina && echo 'nina ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/nina
RUN pip install -q --no-cache-dir --root-user-action=ignore aiohttp==3.14.5 scapy==2.8.0
