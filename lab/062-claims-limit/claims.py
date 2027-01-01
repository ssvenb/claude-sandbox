#!/usr/bin/env python3
"""ASM-88: 10 processes with the tokens of 10 runs ask for a VM 100 times each, held 0.1 s, at a limit of 2, over the real plugin data service.

    claims.py HOW [ASKS]     HOW: count (the page's way), rank (a control: the claims ranked by name, which the page calls wrong), kill (what becomes of a killed holder's claim)

`moments` below is the independent witness: each process writes when it began and ended to hold (CLOCK_MONOTONIC, one for the machine), and the most at once is worked out from that."""
import json
import multiprocessing as mp
import os
import random
import signal
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kvm-host"))
from cs import Wire, token  # noqa: E402

KEY = Path(os.environ["LAB_KEY"]).read_bytes()
LIMIT, HELD, RUNS = 2, 0.1, 10
clock = time.monotonic


def opened(run):
    """The run open on the service and held, as a run's process holds it: closed by the service once this connection is gone."""
    w = Wire("plugin-data", token("driver", KEY))
    w.call("open_run", run=run, env={"RUN_ID": run[:6]})
    w.call("hold_run", run=run)
    return w


def claim(data, run, n, how):
    """The page's step 1 to 4 (step 1 is worker()'s): whether there is a VM for this one."""
    mine = f"vms/{run}/{n}"
    data.call("put", scope="plugin", key=mine, data="{}")
    keys, runs = data.call("list", scope="plugin", prefix="vms/"), data.call("runs")
    live = sorted(k for k in keys if runs.get(k.split("/")[1]))
    if (mine in live[:LIMIT]) if how == "rank" else len(live) <= LIMIT:
        return mine
    data.call("remove", scope="plugin", key=mine)
    return None


def up(data, run, n, how, within=60):
    """`vm up --wait`: a refused claim is tried twice more after a random pause; then it is asked again. (the claim, seconds, refusals)"""
    began, refused = clock(), 0
    while clock() - began < within:
        for _ in range(3):
            if mine := claim(data, run, n, how):
                return mine, clock() - began, refused
            time.sleep(random.uniform(0.01, 0.15))
        refused += 1
        time.sleep(random.uniform(0.05, 0.5))
    return None, clock() - began, refused


def worker(i, how, asks, go, out):
    random.seed(os.urandom(8))
    run = f"{i:06x}-{how}{os.getppid():x}"  # of this race alone: a run closes some seconds after its connection went
    held = opened(run)  # noqa: F841
    data = Wire("plugin-data", token(f"plugin:virtualization@{run}", KEY))
    data.call("put", scope="run", key="vms", data="1")  # 1. runs() tells only of runs with an entry
    go.wait()
    spans, waits, refusals = [], [], 0
    for n in range(asks):
        mine, waited, refused = up(data, run, n, how)
        waits.append(waited)
        refusals += refused
        if mine is None:
            continue
        a = clock()
        time.sleep(HELD)
        spans.append((a, clock()))
        data.call("remove", scope="plugin", key=mine)
    out.put((i, spans, waits, refusals))


def moments(spans):
    most = now = 0
    over = 0
    for _, d in sorted([(a, 1) for a, _ in spans] + [(b, -1) for _, b in spans]):
        now += d
        most = max(most, now)
        over += d > 0 and now > LIMIT
    return most, over


def race(how, asks):
    go, out = mp.Event(), mp.Queue()
    ps = [mp.Process(target=worker, args=(i, how, asks, go, out)) for i in range(RUNS)]
    [p.start() for p in ps]
    time.sleep(2)
    t = clock()
    go.set()
    got = [out.get(timeout=1500) for _ in ps]
    [p.join() for p in ps]
    spans, waits = [s for g in got for s in g[1]], sorted(w for g in got for w in g[2])
    most, over = moments(spans)
    print(f"{how}: {len(spans)} of {RUNS * asks} asked got a VM in {clock() - t:.0f} s; held at once at most {most} (limit {LIMIT}; {over} moments over it); waited: median {waits[len(waits) // 2]:.2f} s, "
          f"99 % {waits[int(len(waits) * .99)]:.2f} s, longest {waits[-1]:.2f} s; refusals to a caller before its VM: {sum(g[3] for g in got)}", flush=True)
    return most, len(spans) == RUNS * asks


def holder(run, ready):
    held = opened(run)  # noqa: F841
    data = Wire("plugin-data", token(f"plugin:virtualization@{run}", KEY))
    data.call("put", scope="run", key="vms", data="1")
    assert claim(data, run, 0, "count")
    ready.set()
    time.sleep(600)


def kill():
    """Two holders fill the limit and are killed with SIGKILL, their claims left: how long until a third run's claim is let through."""
    took = []
    for turn in range(3):
        runs, ps = [f"{0xaaa000 + 16 * turn + i:06x}-lab{i:05x}" for i in range(2)], []
        for run in runs:
            ready = mp.Event()
            ps.append(mp.Process(target=holder, args=(run, ready)))
            ps[-1].start()
            assert ready.wait(30)
        third = f"{0xbbb000 + turn:06x}-lab00000"
        held = opened(third)
        data = Wire("plugin-data", token(f"plugin:virtualization@{third}", KEY))
        data.call("put", scope="run", key="vms", data="1")
        assert claim(data, third, 0, "count") is None, "the limit did not hold before"
        [os.kill(p.pid, signal.SIGKILL) for p in ps]
        t = clock()
        while not (mine := claim(data, third, 0, "count")):
            assert clock() - t < 90, "a killed run's claims count after 90 s"
            time.sleep(0.1)
        took.append(clock() - t)
        left = data.call("list", scope="plugin", prefix="vms/")
        print(f"kill {turn + 1}: two holders killed; a third run's VM is let through {took[-1]:.1f} s later; entries still there: {len(left)}, of runs {json.dumps({r: data.call('runs').get(r) for r in runs})}", flush=True)
        for key in left:
            data.call("remove", scope="plugin", key=key)
        held.close()
        [p.join() for p in ps]
    return max(took)


if __name__ == "__main__":
    how, asks = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 100
    if how == "kill":
        ok = kill() < 60
    else:
        most, all_ = race(how, asks)
        ok = most <= LIMIT and all_ if how == "count" else most > LIMIT  # of the control: that the witness sees too many
    print(f"{how}: {'as expected' if ok else 'NOT AS EXPECTED'}")
    sys.exit(not ok)
