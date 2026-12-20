"""ASM-07 receiver: reads the JSON pid and checks /proc/<pid> as server/__init__.py does (stat, cmdline).
    receiver.py IN_JSON LABEL"""
import json, os, sys
m = json.load(open(sys.argv[1])); pid = m["pid"]
try:
    cmd = open(f"/proc/{pid}/cmdline", "rb").read().split(b"\0")
    stat = open(f"/proc/{pid}/stat").read().split(")")[0] + ")"
    same = m["marker"].encode() in cmd
    print(f"  [{sys.argv[2]}] /proc/{pid}: {stat} -> {'SAME process (marker found)' if same else 'a DIFFERENT process: ' + repr(b' '.join(cmd)[:60])}")
except FileNotFoundError:
    print(f"  [{sys.argv[2]}] /proc/{pid}: no such process")
