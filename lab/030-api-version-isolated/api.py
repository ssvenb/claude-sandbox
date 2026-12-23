# Create a network through Docker's Engine API at a given version path, the way the broker speaks
# to Docker (http.client over the unix socket, as src/broker/sandbox_api.py's _UnixHTTP does; not
# imported). Usage: api.py VERSION NAME SUBNET [ipv6:true|false|omit] [mode:isolated|none]. Prints status, answer, and
# what the daemon recorded (Internal, EnableIPv6, Options, IPAM).
import http.client, json, socket, sys
class UnixHTTP(http.client.HTTPConnection):
    def __init__(self): super().__init__("localhost", timeout=30)
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX); self.sock.connect("/var/run/docker.sock")
def call(method, path, body=None):
    c = UnixHTTP(); c.request(method, path, body=json.dumps(body) if body is not None else None,
                             headers={"Content-Type": "application/json"})
    r = c.getresponse(); d = r.read(); c.close(); return r.status, (json.loads(d) if d else {})
ver, name, subnet = sys.argv[1:4]; v6 = sys.argv[4] if len(sys.argv) > 4 else "false"
mode = sys.argv[5] if len(sys.argv) > 5 else "isolated"
body = {"Name": name, "Driver": "bridge", "Internal": True, "CheckDuplicate": True,
        "Options": {"com.docker.network.bridge.gateway_mode_ipv4": "isolated",
                    "com.docker.network.bridge.gateway_mode_ipv6": "isolated"},
        "IPAM": {"Config": [{"Subnet": subnet}]}, "Labels": {"claude-sandbox.owner": "1000"}}
if mode == "none":
    body["Options"] = {}
if v6 != "omit":
    body["EnableIPv6"] = v6 == "true"
st, ans = call("POST", f"/{ver}/networks/create", body)
print(f"POST /{ver}/networks/create -> {st} {json.dumps(ans)}")
if st == 201:
    st, n = call("GET", f"/{ver}/networks/{name}")
    print(f"  recorded at /{ver}: Internal={n.get('Internal')} EnableIPv6={n.get('EnableIPv6')} "
          f"Options={n.get('Options')} IPAM={n.get('IPAM', {}).get('Config')}")
