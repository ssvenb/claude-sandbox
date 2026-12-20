"""ASM-07 sender: starts a child marked by its argv (a stand-in for a run), and writes
{"pid": <child pid>, "marker": ...} as JSON, as open_run hands a run's pid.   sender.py OUT_JSON"""
import json, os, subprocess, sys, time
marker = f"lab007-run-{os.getpid()}-{time.time_ns()}"
child = subprocess.Popen(["python3", "-c", "import time; time.sleep(600)", marker])
json.dump({"pid": child.pid, "marker": marker}, open(sys.argv[1], "w"))
print(f"sender: run pid={child.pid} marker={marker} (in the sender's PID namespace)", flush=True)
child.wait()
