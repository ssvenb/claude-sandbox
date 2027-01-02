"""Send 1 GiB through Envoy's raw TCP listener to the svc echo, read it back, report throughput."""
import sys,socket,time
gw,port=sys.argv[1],int(sys.argv[2]); N=1<<30; buf=b"x"*(1<<20)
s=socket.create_connection((gw,port),10); s.settimeout(30)
first=s.recv(64)  # svc sends a greeting line then echoes
t=time.time(); sent=0
import threading
def sender():
    global sent
    for _ in range(N>>20): s.sendall(buf); sent+=len(buf)
    s.shutdown(socket.SHUT_WR)
th=threading.Thread(target=sender); th.start()
got=0
while True:
    d=s.recv(1<<20)
    if not d: break
    got+=len(d)
th.join(); dt=time.time()-t
print(f"raw 1 GiB echo: sent={sent>>20}MiB got={got>>20}MiB in {dt:.2f}s = {(got/dt)/(1<<20):.0f} MiB/s ({'OK' if dt<10 else 'SLOW'})")
