#!/usr/bin/python3 -I
"""What level 2 changes in the product, made in a stand-in host's copy of the checkout, never in the repository: patch_product.py CHECKOUT

    install-host.sh            writes neither claude-sandbox-stack.service nor the rendered compose file
    src/broker/sandbox_api.py  a run's home copy lies in state/homes of the volume (ASM-65)
    src/broker/broker.py       the runs' image is the one that the stack's executor runs, since nothing gives an image its bare name any more;
                               and the loop for a late address (STK-31) starts the container that is there (ASM-56)"""
import sys
from pathlib import Path

root = Path(sys.argv[1])


def change(file, *pairs):
    path = root / file
    text = path.read_text()
    for old, new in pairs:
        assert text.count(old) == 1, (file, text.count(old), old[:80])
        text = text.replace(old, new)
    path.write_text(text)


text = (root / "install-host.sh").read_text()
start, end = text.index("  # The services' stack (ARCHITECTURE.md, The stack): root's compose file"), text.index('  rm -f "$unfinished"\n')
text = text[:start] + "  COMPOSE_CHANGED=0\n" + text[end:]
assert "stack.service" not in text[text.index('step "Docker broker"'):]
(root / "install-host.sh").write_text(text)

change("src/broker/sandbox_api.py", ('KEPT = {".local/state/claude-sandbox": "state",', 'KEPT = {".local/state/claude-sandbox/agent/homes": "state/homes", ".local/state/claude-sandbox": "state",'))
change("src/broker/broker.py",
       ("            return json.loads(self.run([*api.INSPECT_IMAGES, api.RUNS_IMAGE]))[0][\"Id\"]\n",
        "            return json.loads(self.run([\"inspect\", \"--type\", \"container\", f\"{api.PROJECT}-jobs-1\"]))[0][\"Image\"]\n"),
       ("            found = json.loads(self.run([*api.INSPECT_IMAGES, image]))[0]\n",
        "            found = json.loads(self.run([*api.INSPECT_IMAGES, (self.runs_image() or image) if image == api.RUNS_IMAGE else image]))[0]\n"),
       ("                    self.stack(uid).follow()\n", "                    start_late(self.docker)\n"),
       ("class Broker:\n", '''def start_late(docker):
    """ASM-56: the containers of the stack that Docker could not start since the address they are published at was not there, once it is. One that somebody stopped has no such error."""
    def run(*argv):
        return subprocess.run([docker, *argv], stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
    ids = run("ps", "--all", "--quiet", "--no-trunc", "--filter", f"label={api.OF_PROJECT}={api.PROJECT}", "--filter", "status=exited", "--filter", "status=created").stdout.split()
    for c in json.loads(run("inspect", "--type", "container", *ids).stdout or "[]") if ids else ():
        at = {b["HostIp"] for its in (c["HostConfig"]["PortBindings"] or {}).values() for b in its if b["HostIp"]}
        if "failed to bind host port" in c["State"]["Error"] and all(map(stack.is_there, at)):
            done = run("start", c["Id"])
            log.info(f"{c['Name'].lstrip('/')}: its address is there, started: {done.stderr.strip() or 'ok'}")


class Broker:
'''))
text = (root / "src/broker/broker.py").read_text()
assert "\nimport subprocess\n" in text and "\nimport json\n" in text and "import stack" in text
print("patched")
