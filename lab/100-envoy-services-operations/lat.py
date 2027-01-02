import sys,time,statistics,http.client
host,port,path,n=sys.argv[1],int(sys.argv[2]),sys.argv[3],int(sys.argv[4])
c=http.client.HTTPConnection(host,port,timeout=10); lat=[]
for i in range(n):
    t=time.perf_counter(); c.request("GET",path,headers={"Host":"svc","x-caller":"forged-by-client"}); r=c.getresponse(); r.read()
    lat.append((time.perf_counter()-t)*1000)
lat.sort(); print(f"n={len(lat)} median={statistics.median(lat):.3f}ms p95={lat[int(len(lat)*0.95)]:.3f}ms")
