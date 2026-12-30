**Feasibility:** open

# An image for each service?

**No, not for this goal.** It is independent of the one command, saves little, and draws no new trust boundary. A shared base layer saves more for less.

## What it would buy

Sizes: compressed layers of the tags `main` on ghcr.io, read 2026-12-30.

| Image | Whole | Debian | Own packages | **The sandbox's code** |
|---|---|---|---|---|
| `services` | 52.6 MB | 43.1 MB | 8.4 MB | **1.0 MB** |
| `runs` | 106.4 MB | 43.1 MB | 62.4 MB | **0.9 MB** |
| `drivers` | 58.2 MB | 43.1 MB | 14.2 MB | **0.8 MB** |
| `web-server` | 30.3 MB | — | — | 1.7 MB of pages |

- **Pulls.** A change of a service's code moves about 1 MB. Split by service it would be less, which nobody notices. (**Inference** from the layers: the code is copied last.)
- **Restarts.** Today a change of one service restarts all seven. Runs go on through it, their connections back within 15 s (SVC-38). With an image each, one would restart. But the services share
  `src/common`, the wire and the storage port: of the 8 commits on `main` since 2026-12-20 that touched the services' image, 5 touched shared code, so all would restart anyway. A small sample, with large merges in it.
- **The weekly build** renews Debian's packages, and so every image, however many there are.

## What it would cost

| | Today | An image each |
|---|---|---|
| Images that CI builds, checks and pushes | 4 | 10 |
| Digests in a release | 4 | 10 |
| Package groups and contents to declare and test (STK-41) | 3 | up to 9 |
| Trust boundaries | 3 | **still 3**: every service holds the same service key, so whoever takes one over has them all ([ARCHITECTURE.md of the broker](../../../src/broker/spec/ARCHITECTURE.md#what-the-sandbox-service-can-reach)) |

It would make sense **with a key for each service**, which the user decided against for stage 5. Then it is a security question of its own.

## A cheaper gain: one base

**Fact.** The three images are meant to share Debian's layers ("one recipe, three targets"), but **in the registry they share only the first**, 29.9 MB. The next, 13.1 MB, has another digest in each (`a43ffa1c902e`,
`dcabf20e4d1c`, `9ff0851080d4`), since CI builds each image in a job of its own. So 26 MB more than needed are fetched and kept, anew after each weekly build. Building the base once
and the three on it repairs that (ASM-63). It is independent of the levels too.

## What the goal needs

**Compose makes only those containers anew whose image or definition changed**, whatever the number of images ([E1](../experiments/compose.md#e1), [E2](../experiments/volumes-and-boot.md#e2)). Three images already give that along the lines that matter.

| ID | In short |
|---|---|
| ASM-63 | with one base, the three images share all of Debian's layers |

**Confidence:** high.
