import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
from lab import Host, release, say, verdict

lab.log_to(Path(__file__).with_name("results") / "run.log")
ok = []
say("=== 1. published by `docker compose publish -y` of Compose 5.8.1, no terminal, by `ci`, who has the registry's one login (release.py)")
digest = release("fetch")
curl = ["curl", "-sS", "--cacert", str(lab.Path(lab.os.environ.get("LAB_WORK", "/tmp/cs-level2")) / "ca.crt")] if hasattr(lab, "os") else ["curl", "-sSk"]
its = json.loads(subprocess.run([*curl, "-H", "Accept: application/vnd.oci.image.manifest.v1+json", "https://localhost:5444/v2/ssvenb/claude-sandbox-stack/manifests/fetch"], capture_output=True, text=True, check=True).stdout)
say(f"    {digest}\n    artifact type {its.get('artifactType')}, layers {[(x['mediaType'], x['size']) for x in its['layers']]}")
h = Host("045")
h.level2("fetch")
status, said = h.run("mkdir /x && cd /x && printf 'services: {a: {image: busybox}}\\n' >compose.yml && docker compose publish -y push.lab/ssvenb/other:x </dev/null")
ok.append(verdict(status != 0, f"without the login nobody publishes: {said.strip().splitlines()[-1][:160]}"))

say("\n=== 2. root on another machine, without a login and without a terminal")
say("    root's docker login:", h.run("cat /root/.docker/config.json")[1].strip())
t, status, said = h.update("--wait")
asked = [x for x in said.splitlines() if "?" in x or "proceed" in x]
ok.append(verdict(status == 0 and not asked, f"exit {status} after {t:.0f} s, nothing asked: {asked}"))

say("\n=== 3. ghcr.io itself, without a login: Compose reads a manifest of our public package there, and says only that it is no compose file")
status, said = h.run("docker compose -f oci://ghcr.io/ssvenb/claude-sandbox-services:main config </dev/null")
say(f"    exit {status}: {said.strip()[-300:]}")
ok.append(verdict(status != 0 and not any(x in said.lower() for x in ("unauthorized", "denied", "authentication")), "no login is asked for"))

say("\n=== 4. the guard: a release that needs a newer host part (HOST_PART_2)")
release("fetch", edit=("CLAUDE_SANDBOX_HOST_PART_1:?=CLAUDE_SANDBOX_HOST_PART_2:?",))
before = h.ids()
t, status, said = h.update()
say(f"    exit {status}: {said.strip().splitlines()[-1][:250]}")
ok.append(verdict(status != 0 and "install-host.sh" in said and h.ids() == before, "it says so, and nothing is touched"))
say(f"\nVERDICT {'what could be run here holds' if all(ok) else 'NOT as assumed'}; UNTESTED: a workflow's GITHUB_TOKEN publishing to ghcr.io")
h.close()
