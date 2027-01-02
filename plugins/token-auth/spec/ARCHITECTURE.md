# Architecture of `plugins/token-auth`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../../spec/ARCHITECTURE.md#layers).

## Kinds of token

One folder each, `<kind>/`: `mint.py` on the host side, the rest for the container.

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  entry["authentication:<br/>key or credential"] --> app["github-app/mint.py"]
  entry --> gcp["gcp-service-account/mint.py"]
  app -- "provide_token" --> ask["whoever asks the token interface"]
  gcp -- "provide_token" --> ask
  gcp -- "timed credential gcp-token" --> run["/run/credentials"]
  run --> meta["bin/metadata.py,<br/>in the container"]
```
