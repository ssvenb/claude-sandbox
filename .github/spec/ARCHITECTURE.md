# Architecture of `.github`

How the repository's CI/CD is built. What it must do is in [REQUIREMENTS.md](REQUIREMENTS.md) and [SECURITY.md](SECURITY.md). What holds of more than one component is in
[the root's architecture](../../spec/ARCHITECTURE.md). `.github` is built on every other component, which it tests and builds, and nothing is built on it (CMP-22).

## What runs when

**Which tests run when** (CI-03, CI-05, CI-10, CI-52 to CI-55, CI-57, CI-60):

| Event | Runs |
|---|---|
| a push to the default branch | no test and none of the checks beside the tests: only the images that have changed are built, looked into and pushed, then a release is made where one is due |
| a push to another branch than the default one | the unit tests of the changed components; the checks of the architecture |
| a pull request that is a draft | nothing more |
| ready: a plugin, an agent, `web` or `drivers/cli` alone | its own unit, integration and acceptance tests |
| ready: `drivers/web`; `drivers/orchestrator` | its own and `web`'s; its own and the orchestrator plugin's |
| ready: a service, behind its shared part | that service's own |
| ready: a lower layer, an interface, `src/common`, a service's shared part | its own, those of all that is built on it, and the tests across components with the real plugins and agents |
| ready: `.github/` alone; `examples/` alone | its own unit, integration and acceptance tests |
| ready: a file of the root's that is no document | the tests across components |

So what two plugins break between them, or a plugin and the image, is found with the next change of the core or the root: the user decided so, for the time it saves. The auto-merge rests on a component's own tests (CI-26).

**`web` merges by itself too**, and what lies in the `spec/` of a component that does is no exception: the user decided that CI merges it on approval. So a plugin's or the pages' security requirements can change with no person having looked, but for the reviewer app, whose briefing names it (ORC-304). [SECURITY.md](SECURITY.md#tests-in-ci) says so.

**How the checks find their files**: by the tree, never by a list. The trace check (CI-23) reads the requirements documents of the root and of each component; the Mermaid check the models' READMEs of each; what is built on what
CI reads from the rules in `tests/unit/test_architecture.py` (CI-53).

## The images and the releases

CI builds and pushes [the sandbox's images](../../spec/ARCHITECTURE.md#the-sandboxs-images) and the web server's (CI-32, CI-46), and looks into each before it pushes it (CI-43).

| | |
|---|---|
| **A release** | one for each version (CI-49), which CI works out from the last release, the files changed since and the line in `VERSION` (CI-62, CI-63), once all four images are done; where one that is due was not pushed there is none (CI-56). Its order is the four tags `X.Y.Z`, the GitHub release with the archive, then the four tags `X.Y`: cut short before the GitHub release nothing counts and the number is taken again, cut short after it the images differ from `X.Y` and the next run makes a bugfix (CI-50) |
| **The tag `main`** | CI's own memory of each image's last build (CI-41); no machine goes by it |
| **An ARM machine** | CI pushes `linux/amd64` alone |
| **The packages on GitHub** | the owner makes the four public by hand, once; CI-50 fails until they are |
