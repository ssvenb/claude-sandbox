"""Added-latency probe: CLIENTS threads, each RATE req/s for SECS, to URL (Host header H, '-' for none; optional CA for https).
Prints count, median and p95 ms."""
import sys, time, threading, statistics, ssl, urllib.request
url, H, clients, rate, secs = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), float(sys.argv[5])
ctx = None
if url.startswith("https"):
    ctx = ssl._create_unverified_context() if sys.argv[6]=="insecure" else ssl.create_default_context(cafile=sys.argv[6])
lat=[]; lk=threading.Lock()
def worker():
    end=time.time()+secs; gap=1.0/rate; mine=[]
    while time.time()<end:
        t=time.time(); req=urllib.request.Request(url, headers=({"Host":H} if H!="-" else {}))
        try:
            urllib.request.urlopen(req, timeout=5, context=ctx).read()
            mine.append((time.time()-t)*1000)
        except Exception: pass
        s=gap-(time.time()-t); 
        if s>0: time.sleep(s)
    with lk: lat.extend(mine)
ts=[threading.Thread(target=worker) for _ in range(clients)]
[t.start() for t in ts]; [t.join() for t in ts]
lat.sort()
print(f"n={len(lat)} median={statistics.median(lat):.2f}ms p95={lat[int(len(lat)*0.95)]:.2f}ms" if lat else "no samples")
