"""From make_sources.py's lines on stdin: one sandbox.create's args per source (KEY<TAB>JSON), each
source mounted at /m/<key> and listed by the container; then `all`, every source the broker took in
one container.    requests.py IMAGE NAME_PREFIX [ACCEPTED_KEYS_FILE]"""
import json
import sys

image, prefix = sys.argv[1], sys.argv[2]
rows = [line.rstrip("\n").split("\t") for line in sys.stdin if line.strip()]
accepted = set(open(sys.argv[3]).read().split()) if len(sys.argv) > 3 else None


def body(name, chosen):
    mounts = [{"source": s, "target": f"/m/{k}", "readonly": m == "ro"} for k, s, m in chosen]
    return {"name": name, "image": image, "network": "none", "mounts": mounts,
            "command": ["sh", "-c", "for m in /m/*; do echo \"$m: $(ls -A $m | tr '\\n' ' ')\"; done"]}


if accepted is None:
    for n, (k, s, m) in enumerate(rows):
        print(f"{k}\t{json.dumps(body(f'{prefix}-{n}', [(k, s, m)]))}")
else:
    print(f"all\t{json.dumps(body(f'{prefix}-all', [r for r in rows if r[0] in accepted]))}")
