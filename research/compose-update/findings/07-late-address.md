**Feasibility:** doable

# A published address that comes late: can a loop in the web server's image help?

Asked by the user on 2026-12-30, who wants neither the sysctl line nor the broker's loop ([decisions](../decisions.md)). Assessed from the code at `3fe72bbc`, the recorded results of [lab/046](../../../lab/046-late-address/README.md), and the source of Docker Engine 29.10.2 and Compose 5.8.1. **Since then decided, and shown by [lab/051](../../../lab/051-web-server-last/README.md)**: the web server's container starts last.

## In short

- **No, a loop inside the image cannot help.** Without the address Docker does not start the container, so nothing in it runs.
- **What to do instead (decided):** have Compose start the web server's container **last**. Then an update without the address leaves that one container down and nothing else. Once the address is there, run the command again.
- **Shown** (ASM-80) for a first start, three updates and a boot, with the broker's two units alone in every listing.

## Why a loop in the image cannot help

**Fact.** Docker sets up a container's network, and with it binds the published address on the host, before it creates the container's process (`containerStart`: `initializeNetworking`, then `NewTask` [moby-start]). In lab/046 the start ended there: `failed to set up container networking … failed to bind host port`.
The web server's program was never started. And a port cannot be added to a container later.

Nor can another container loop for it: starting one takes Docker's socket, which no container has (STK-14).

## Why 8 containers were down and not one

**Fact.** The release in lab/046 changed the images `services` and `web-server`, so Compose made 8 containers anew: the seven services and the web server. The four others had not changed and ran on.

**It is not a dependency.** None of the seven depends on the web server, nor it on them (`src/broker/compose.yml`, `drivers/web/driver.json`). So "make it no dependency of the others" is how it is already, and does not help.

**The cause is how Compose starts** ([compose-exec]): it first makes all containers, then starts side by side those that do not wait for each other. **The first error cancels every start still to come.** The sandbox service and the web server were in the same first row. The web server failed at once, the sandbox service's start was
given up, and the six services that wait for it never had their turn. That this is what happened in lab/046 is **inference** from the source and the recorded states (`created`, not `exited`); high confidence.

At a boot Docker starts each container for itself, so there only the web server was down.

## The variants

| Variant | Update without the address | Boot without it | When the address comes | Verdict |
|---|---|---|---|---|
| **A loop in the image** | no help | no help | – | cannot work |
| **Start it last, and run the command again** | the others up, the web server down; the command ends with an error that names the address | the same, without a message | **by hand**: the command, or `sudo docker start claude-sandbox-web-server-1` | **recommended**; about 3 lines |
| Run the command again, nothing else | **8 down** until the address is there | the web server down | by hand | no code, but an update takes the sandbox down |
| Docker's restart policy | no help | no help | **does not try again** | cannot work |
| Publish on every address, the program checks | works | works | by itself | **no**: opens the web UI |
| The web server in the host's network, with a loop | would work | would work | by itself | no: loses its isolation |

- **Restart policy.** It takes effect only once a container has started ([restart-doc]), and Docker leaves out on purpose one whose network could not be set up ([moby-monitor]). lab/046 shows it: `exited`, and never tried again. No other policy changes that. After a failed *update* a reboot does not help either: at a boot Docker
  starts only containers that have run before ([moby-daemon]), and the new one never has (from the code, not tried).
- **Every address.** With `--bind` the web UI has no login: whoever reaches it can start sandboxes as the user (WEB-14). The program cannot do the check. Docker rewrites the destination, so inside the container each connection comes to the container's own address (inference), and the Host header is whatever the caller writes.
  It would open the web UI to the local network, against STK-10.
- **The host's network.** The web server would leave the networks on which alone it reaches the web driver (SEC-127, NET-10), and would have the host's.

## Recommendation

**Start it last, and run the command again.** Decided.

```yaml
  web-server:
    depends_on: [sandbox, agent, credentials, …, web]   # every other container of the stack
```

- **Why it works** (inference from [compose-exec]): Compose starts a container only after those it depends on. So all others have started before the web server's error can cancel anything.
- **What it costs:** about 3 lines where the published container's port is written today (`with_options`), since only there is it known which drivers were left out by `--skip`. No loop, no unit, no sysctl. An update of another container does not make the web server anew: that takes `restart: true` in the dependency.
- **It also softens a dropped check:** a port of the web UI taken by another program fails at the same place, and would leave the other containers up too (inference; decision 4).
- **What is given up:** after a boot at which the VPN comes up later than Docker, **the web UI stays away until somebody runs a command**. STK-31 promises that it comes by itself; that part goes, or the sysctl or a loop comes back. Running sessions, services and `run.sh` are not touched.
- **Where it hurts:** a machine that boots unattended and is reached only over that web UI. Somebody needs another way in, SSH for instance.

**What the PoC showed** ([lab/051](../../../lab/051-web-server-last/README.md)): without the address the web server's container alone was down, the 11 others healthy, and the command ended with 1 and named the address. Once it was there, the same command brought the web UI in 1 to 2 s and touched nothing else. A port taken by another program ends in the same place.

- **It must depend on the others being started, not healthy** (`service_started`). With `service_healthy` a stack that is partly down blocks its own repair ([lab/050](../../../lab/050-main-tag/README.md), part `waits`).
- **After a boot nothing brings the web UI by itself**: 25 s after the address had come it was still down.
- **A driver left out by `--skip`** must not be in the list, or be left out by a profile with `required: false`; else Compose stops.
- About 4 lines, not 3.
- **With a fixed tag for each release every update makes the web server anew**, so each one that is run without the address leaves the web UI down (inference). With `main` that was so only where its image had changed.

## Assumption

| ID | In short |
|---|---|
| ASM-80 | started last, the published container alone stays down without its address, and the command brings it once the address is there: `doable` ([lab/051](../../../lab/051-web-server-last/README.md)) |

**Confidence:** high that a loop in the image and a restart policy cannot help (source and lab/046); high that starting last works, on a stand-in host with the address on its loopback device.
