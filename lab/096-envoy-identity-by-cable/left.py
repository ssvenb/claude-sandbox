"""From tcpdump -i any -A of what goes from the gateway's address on y's cable to y: packets with data by interface."""
import collections, re, sys
n, cur = collections.Counter(), None
for l in sys.stdin:
    if m := re.match(r"\S+ (\S+)\s+(Out|In)\s+IP ", l): cur = m[1]
    if "ONLY-Y" in l and cur: n[cur] += 1
print(dict(n))
