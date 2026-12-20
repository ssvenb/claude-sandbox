"""ASM-24, the install.sh side (on the host): writes a marker file in each root and records its
(st_dev, st_ino) in a manifest.   write_marker.py MANIFEST ROOT..."""
import json, os, sys
out = {}
for root in sys.argv[2:]:
    m = os.path.join(root, ".claude-sandbox-marker")
    with open(m, "w") as f:
        f.write("written on the host by install.sh\n")
    st = os.stat(m)
    out[root] = [st.st_dev, st.st_ino]
json.dump(out, open(sys.argv[1], "w"))
print("host markers:", out)
