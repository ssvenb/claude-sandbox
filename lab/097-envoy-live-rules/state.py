#!/usr/bin/env python3
"""Builds the state JSON for gen.py: RUNS runs of CABLES cables, third octet = run*CABLES_STRIDE + cable.
Args: RUNS CABLES [extra cable names as r.c:octet ...]. All http+raw allowed unless a name is in DENY (env)."""
import json, os, sys
runs, cables = int(sys.argv[1]), int(sys.argv[2])
deny = set(filter(None, os.environ.get("DENY", "").split(",")))
only = os.environ.get("ONLY")  # if set, a comma list of run indices to include (for remove)
st = {"cables": {}}
incl = set(int(x) for x in only.split(",")) if only else set(range(runs))
for r in range(runs):
    if r not in incl: continue
    for c in range(cables):
        name = f"r{r}c{c}"; octet = r * 4 + c
        st["cables"][name] = {"subnet": f"10.97.{octet}.0", "http": name not in deny, "raw": True}
for extra in sys.argv[3:]:
    name, octet = extra.split(":"); st["cables"][name] = {"subnet": f"10.97.{octet}.0", "http": True, "raw": True}
if os.environ.get("BAD"): st["bad"] = "listeners"
json.dump(st, sys.stdout)
