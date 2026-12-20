"""ASM-24, the supervisor's start-up check (in the container): each root's marker must exist and have the
(st_dev, st_ino) the host recorded.   check_marker.py MANIFEST   (exit 1 where any root fails)"""
import json, os, sys
bad = 0
for root, (dev, ino) in json.load(open(sys.argv[1])).items():
    m = os.path.join(root, ".claude-sandbox-marker")
    try:
        st = os.stat(m)
    except FileNotFoundError:
        print(f"    {root}: MISSING (not mounted at its host path)"); bad += 1; continue
    ok = (st.st_dev, st.st_ino) == (dev, ino)
    print(f"    {root}: {'SAME' if ok else 'DIFFERENT'} (host dev={dev} ino={ino}; here dev={st.st_dev} ino={st.st_ino})")
    bad += not ok
print(f"    -> {'pass' if not bad else 'FAIL'}")
sys.exit(1 if bad else 0)
