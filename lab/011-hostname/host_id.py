"""ASM-11: what the gcp-vm broker's host_id would be here: sha256(gethostname():uid), as
plugins/gcp-vm/host/broker.py computes it (re-implemented, not imported).   host_id.py LABEL"""
import hashlib, os, socket, sys
name = socket.gethostname()
print(f"  [{sys.argv[1]}] gethostname()={name!r} uid={os.getuid()} host_id={hashlib.sha256(f'{name}:{os.getuid()}'.encode()).hexdigest()[:12]}", flush=True)
