import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
from lab import Host, Session, enter, release, say, verdict

lab.log_to(Path(__file__).with_name("results") / "run.log")
OF = {"services": {"sandbox", "agent", "credentials", "plugin-data", "credproxy", "delegation", "poll"}, "drivers": {"sweep", "orchestrator", "web"}, "runs": {"jobs"}, "web-server": {"web-server"}}
release("update")  # a tag of this experiment's, moved to each next release as `main` is
h, ok = Host("044"), []
h.level2("update")
assert h.update("--wait")[1] == 0
enter(h)
r = Session(h, via="orchestrator").up()
r.talk("first", until="answer 1")
changed, asked = [], 1
for image in (None, "services", "drivers", "runs", "web-server"):
    if image:
        changed.append(image)  # each release has the changes of those before it, so that one image alone is another
        release("update", *changed, edit=())
    before, own = h.ids(), r.containers()
    t, status, said = h.update()
    done = h.healthy(120, before)
    after = h.ids()
    anew = {k for k in after if after[k][0] != before[k][0]}
    touched = {k for k in after if after[k] != before[k]}
    asked += 1
    talk = r.talk(f"after {image}", until=f"answer {asked} ", within=30)
    answer = next((x for x in talk.splitlines() if x.startswith("answer")), "none")
    first, last, whole = r.ticks()
    say(f"=== an update in which {'nothing' if not image else 'the image `' + image + '`'} is another: exit {status}, {t:.1f} s, all healthy {done} s later\n    made anew: {sorted(anew) or 'none'}; started again besides: {sorted(touched - anew) or 'none'}\n"
        f"    the run's containers: {'the same, never restarted' if r.containers() == own else 'OTHERS'}; its output: lines {first} to {last}, {'each once' if whole else 'NOT each once'}; it says: {answer}")
    ok.append(verdict(status == 0 and done is not None and anew == touched == OF.get(image, set()) and r.containers() == own and whole and f"answer {asked} to 'after {image}'" in answer and "'first'" in answer, f"{image or 'nothing new'}: only what differs, and the session goes on"))
say("\n=== what is left of the images of before (nothing removes them: STK-13 is install.sh's today)")
say(h.sh("docker system df | head -2; docker images --format '{{.Repository}}@{{.ID}} {{.Size}}' | grep ssvenb; docker images --filter dangling=true -q | wc -l"))
say(f"VERDICT {'confirmed' if all(ok) else 'NOT confirmed'}")
h.close()
