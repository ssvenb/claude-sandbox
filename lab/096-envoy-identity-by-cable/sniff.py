"""Everything that comes to this container, with its payload."""
import logging
logging.getLogger("scapy").setLevel(logging.ERROR)
from scapy.all import Raw, get_if_hwaddr, sniff, TCP, IP
me = get_if_hwaddr("eth0")
sniff(iface="eth0", prn=lambda p: print(p.summary(), bytes(p[TCP].payload)[:200] if p.haslayer(TCP) else "", flush=True) if p.src != me else None, store=False)
