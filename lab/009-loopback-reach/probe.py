"""Probe an HTTP URL once and print the status or the error.   probe.py LABEL URL"""
import sys, urllib.request as u
try:
    print(f"  [{sys.argv[1]}] {sys.argv[2]} -> {u.urlopen(sys.argv[2], timeout=3).status}", flush=True)
except Exception as e:
    print(f"  [{sys.argv[1]}] {sys.argv[2]} -> {type(e).__name__} {e}", flush=True)
