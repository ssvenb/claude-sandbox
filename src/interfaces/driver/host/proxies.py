"""USR-15, USR-25: a proxy on this machine's loopback, which no container reaches. With what every layer has alone: install.sh asks it with the system's Python."""
from __future__ import annotations

from common.host import Die, on_loopback

PROXIES = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY")


def check_proxies(env: dict) -> None:
    for name in (n for proxy in PROXIES for n in (proxy, proxy.lower())):
        url = env.get(name) or ""
        address = url.rpartition("@")[2] if "@" in url else url.partition("://")[2] or url
        if on_loopback(f"http://{address}"):
            raise Die(f"{name} names a proxy at {address.partition('/')[0]}, on this machine's loopback, which the run's containers do not reach: have that proxy "
                      "listen on an address of Docker's bridge too, and name it as host.docker.internal.")
