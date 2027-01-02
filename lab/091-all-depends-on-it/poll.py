#!/usr/bin/env python3
"""New calls, each on a connection of its own, 20 a second, until /tmp/stop: when they failed and how long the slowest took. poll.py PATH"""
import http.client, os, sys, time
bad, slow, n = [], 0, 0
while not os.path.exists("/tmp/stop"):
    t = time.time(); n += 1
    try: c = http.client.HTTPConnection("sandbox", 80, timeout=1); c.request("GET", sys.argv[1]); r = c.getresponse(); r.read(); ok = r.status == 200; c.close()
    except OSError: ok = False
    except http.client.HTTPException: ok = False
    if not ok: bad.append(t)
    else: slow = max(slow, time.time() - t)
    time.sleep(max(0, .05 - (time.time() - t)))
print(f"{n} new calls, {len(bad)} failed" + (f", from the first to the last {bad[-1] - bad[0]:.1f} s" if bad else "") + f"; the slowest good one {1000 * slow:.0f} ms")
