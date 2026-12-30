**Feasibility:** open

# What makes a release a minor: the interfaces between host and containers

The user's rule ([decided](../decisions.md)): "minor: changes to interface directories (we might have to extract them for some components)". This page lists from the code what that has to cover, where it lies, and what an extraction would be. Code at `3fe72bbc`.

## In short

- **Two things make a minor:** what `install-host.sh` puts on the host, and what programs of different versions say to each other.
- **Both have places of their own already, but for one worth moving**: the table of the jobs' kinds, about 25 lines in `executor.py`. So **the rule can be a list of nine entries, and no large extraction is needed**.
- **`src/interfaces/` is not that list**, in spite of its name: most of it is code that runs inside the containers.
- **What no list covers:** the form of answers and of chat events, which is written down nowhere. By hand there, through `VERSION`.
- **No further guard (recommended).** An image that needs something new from the host needs a changed file that gives it, and those files are the list.

<a id="list"></a>
## The list

| Paths (without `tests/`, `spec/`, `README.md`) | What it is | Why host and containers must change together |
|---|---|---|
| `install-host.sh` | root's installer: units, directories, the file | works only when it is run |
| `src/broker/**` | `compose.yml`, the template: mounts, environment, networks, commands, ports; `broker.py`, `sandbox_api.py`, `mounts.py`, `stack.py`, which are copied to `/usr/local/lib`; `network_range.py` | is on the host as `install-host.sh` left it. The sandbox service speaks the API of `sandbox_api.py` to it |
| `src/common/__init__.py`, `src/common/host/__init__.py` | the broker's log and errors | copied with it |
| `src/orchestration/host/configure-build-cache.sh` | Docker's build cache | run by `install-host.sh` alone |
| `drivers/*/driver.json` | the drivers' containers, networks, published port (CMP-14) | rendered into the compose file |
| `src/services/*/service.json` | a service's port and command | the port is in the compose file and in `run.sh`'s client |
| `src/services/*/host/contract.py` | each service's ops, their arguments and limits (SVC-89) | `run.sh` asks the sandbox service; an open run's containers, of the older image, ask several |
| `src/services/interface/**` | the wire, the keys, the handshake; `server/` of it is a service's inside | the same |
| **the jobs' kinds, once extracted** | which kinds of job there are, their arguments, who may send them (`OF_A_RUN`, `OF_THE_STACK` in `src/interfaces/driver/host/executor.py`) | a run's executor is of the image the run began with, the services are newer |

**What is on the host but not in the list:** `install.sh`, `run.sh` and what they run (`drivers/cli`, `src/orchestration/host`, `src/interfaces/driver/host`). They come with the archive, so a change of theirs **makes a release, but a bugfix**, and reaches only who fetches the archive. An older `run.sh` goes on working with newer services as long as the contracts are the same.

**A fix inside the broker is a minor by this list**, though it changes no interface: it reaches the host only by `install-host.sh`. That is the user's second part, "a docker compose update is needed", in effect.

## Where the interfaces lie today

| Who speaks to whom | Written down in | A place of its own? | To extract |
|---|---|---|---|
| Root's file and the containers | `src/broker/compose.yml`, the manifests | yes | nothing |
| The sandbox service and the broker | `src/broker/sandbox_api.py`, 1479 lines: ops and checks, and what carries them out | in one file with its inside | nothing: **all of `src/broker` is installed on the host**, so its inside counts too |
| `run.sh`, drivers, runs and the services | seven `host/contract.py`, 350 lines together | a file each. **A unit test of each service fails where its ops are not as the file says (SVC-89)**, so names and arguments cannot change past it | nothing. Directories of their own would touch some 40 files that name them, for the same rule |
| Services and job executors | `OF_A_RUN`, `OF_THE_STACK` in `executor.py` | **no** | **about 25 lines** to a file of their own, read by `executor.py` |
| Words the client takes from a service's inside | `sessions.py` (1284 lines), `proxy.py` (739), `spec.py` (374), and four small ones | no | not needed for the rule: constants and errors that both sides have from their own copy. Counting the files would make most changes of the sandbox service a minor |
| **The form of an op's answer** | **nowhere**: contracts have arguments alone | no | would have to be written, for more than 50 ops of the sandbox service alone. Large, and not proposed |
| **Chat events** between an agent's bridge, the service and the page | nowhere; `chat-wire.mjs`, `sessions.py` and the page's code know them | no | the same |
| The web pages and the web driver | nowhere | no | not needed: both come with the same command |

**`src/interfaces/{agent,driver,plugin,service}`** are the interfaces for whoever writes a plugin, an agent or a driver. `driver/host` is what the jobs and drivers run. Taking all of it as "interface directories" would have made a minor of 5 of the 25 pushes to `main` from 2026-12-20 on (the stack's own left out): 3 of them for code that runs in the containers alone. And it would have missed the broker's change of `fc560300`.

<a id="who"></a>
**In CI** the list stands once, in the program that works out the version. CI-58 lets CI name no plugin, agent or driver; patterns name none.

<a id="risk"></a>
## The risk of a path rule

**What must not happen:** an image that needs something new from the host goes out as a bugfix and meets the older file. The command then ends with 0 and `Started` while services restart ([lab/050](../../../lab/050-main-tag/README.md) (f)).

**Why the list covers that** (inference): whatever the host gives a container, it gives by the compose file, the manifests, the broker or `install-host.sh`. For the image to work anywhere at all, the same release has to change one of them. CI compares with the last release, so the order of commits does not matter. The three cases of lab/050 (f), a mount, a variable, a service, are each a change of `compose.yml`.

**What it does not cover:**

| Hole | What happens | How likely |
|---|---|---|
| An op's **answer** or a chat event changes its form | an older `run.sh`, or a run that was open, fails with an error of its own; the stack is up | the most likely. **By hand:** the author raises `VERSION` |
| A service changes how it keeps its data | nothing at the update; going back may fail | no matter of host or file |
| A new place that `install-host.sh` copies from, outside the list | lab/050 (f) | rare: the list has whole directories |
| A changed option that only `install.sh` hands over | root's `stack.py` checks each by name (SEC-122), so it is changed too | covered |

<a id="guards"></a>
## The least guard

| | Lines | What it gives |
|---|---|---|
| **Nothing but the rule, and `VERSION` by hand (recommended)** | 0 | the list cannot be forgotten, since CI reads the difference itself. Left are the holes above |
| A test that the version was raised, as for the template today | – | **not needed**: nobody raises it. And today's test does not do what it seems to: it asks that the template's version be past a fixed number. `fc560300` changed the broker, the version stayed 11, and nothing noticed |
| A test that all that `install-host.sh` copies is in the list | about 8 | closes the third hole. Worth it if `install-host.sh` changes often |
| A check in the image (lab/050) | about 18 | one right sentence in the journal, while the command still ends with 0. Also makes a small failure a whole one |

`x-claude-sandbox-version`, which people raise by hand (STK-09), is then needed for a clone alone.

<a id="between"></a>
## Four tags that move one by one

`1.4` moves for each image by itself, some seconds apart, and an update can fall in between. It can also stay half moved if CI is cut short, until its next run.

- **By the rule a bugfix changes no contract, no port, no job kind and no mount**, so an image of `1.4.2` and one of `1.4.3` fit together. That is what keeps it safe, and no further logic is needed.
- **Within one host all is fetched before anything is exchanged**: where one of the four cannot be had, nothing is touched (lab/050 (d)).
- **Open runs** are of the older `runs` image until they end, under any scheme. The same rule keeps them working, but for the holes above.
- **The pages and the web driver** (`web-server`, `drivers`) speak without a contract. In the seconds of an update a page may meet the other one; an open browser tab does so today.

## Assumption

| ID | In short |
|---|---|
| ASM-102 | real images of a later push that the rule calls a bugfix run on the older host's part, an open run beside them: `untested` |

It can be tried with what the registry has: `3fe72bbc` on the host's part of `0935e14b`.

**Confidence:** high for the list and where things lie (read, and the rule run over the history); medium that nothing is missing.
