# Architecture of `.github`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../spec/ARCHITECTURE.md#layers).

## What runs when

CI-03, CI-05, CI-10, CI-52 to CI-55, CI-57, CI-60:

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

## How the checks find their files

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  tree["the repository's tree"] --> trace["trace check (CI-23):<br/>every REQUIREMENTS.md"]
  tree --> mmd["Mermaid check:<br/>every Markdown file"]
  rules["the rules in<br/>tests/unit/test_architecture.py"] --> built["what is built on what (CI-53):<br/>whose tests run"]
```

## The images and the releases

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  push["push to the default branch, or the weekly run"] --> build["build the images whose inputs changed (CI-32, CI-46)"]
  build --> look["look into each (CI-43)"]
  look --> pushed["push it, tag main: CI's memory of the last build (CI-41)"]
  pushed --> due{"all four done and<br/>a release due?<br/>(CI-49, CI-56, CI-62, CI-63)"}
  due -- "no" --> none["nothing more"]
  due -- "yes" --> xyz["four tags X.Y.Z"]
  xyz --> gh["GitHub release with the archive"]
  gh --> xy["four tags X.Y"]
```

| Cut short | Then (CI-50) |
|---|---|
| before the GitHub release | nothing counts, the number is taken again |
| after it | the next run makes a bugfix |

| | |
|---|---|
| Platform | `linux/amd64` alone |
| The four packages on GitHub | made public by hand, once; CI-50 fails until they are |
