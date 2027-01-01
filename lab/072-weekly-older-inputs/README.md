---
tests: [ASM-98]
verdict: confirmed
---

# 072: the weekly build releases no image of older inputs

## Assumption

> With `images.py` changed so that the weekly job leaves the tag `main` alone only where no package is newer and the inputs' label (CI-40) is the commit's too, and the archive's job run only where all four images' jobs succeeded: after a push that changes one image's inputs and the host's part, and whose job for that image fails, a weekly run of that commit with no newer package pushes that image, and the release it makes has four images whose labels are the commit's. Refuted if a release has an image with another label.

Source: [ASM-98](../../research/assumptions.md), page
[research/compose-update/findings/08-release-numbers.md](../../research/compose-update/findings/08-release-numbers.md).

## Hypothesis

The weekly job's early end does not look at the inputs' label. One condition more does, by the comparison that is there already.

## Criteria

- Confirmed: with the condition the weekly run pushes the image whose push job had failed, and the four images' labels are the commit's; as a control, without it the tag `main` stays on the older image and the job is green.
- Refuted: a release would have an image with another label.

## Timebox

1 hour.

<!-- results -->
## How to run

`./run.sh` (about 10 minutes, nearly all of it CI's own tests). Raw output: [results/run.log](results/run.log). It needs the repository's test environment (`./install.sh --dev`).

[test_lab.py](test_lab.py) runs the real `.github/images.py` of `3fe72bbc` in a copy of the repository, on the stand-ins of `docker` and `gh` that CI's own tests have. Once with today's code, once with the condition of page 08:

```python
if weekly and nothing_newer(registry) and not changed(name):
```

## Results

A push changes the inputs of `services` and the compose file; the build of `services` fails. Then a weekly run, no package newer:

| | Pushed | `main` of older inputs | Every image's job |
|---|---|---|---|
| today's code | nothing | **`services`** | ended well |
| with the condition | `services` | none | ended well |

- So today four green jobs do not mean four images of the commit. With the condition they do.
- The next weekly run pushes nothing; with a newer package it pushes all four, as today.
- CI's own tests of the weekly build and of the images pass with the condition.
- **Beside it:** the job `archive` starts today also where an image's job has failed (`needs.images.result != 'skipped'`; `unpushed` is what stops it then). For releases that has to become "succeeded", as page 08 has it.

## Verdict

Confirmed.

## Limits

- `docker` and `gh` are stand-ins; no image was built and nothing was pushed to ghcr.io.
- The job that makes the release was not run after it: that it runs only where all four succeeded is a line of the workflow, not tried.

## What it needs in the product

One condition more (+1), one in the workflow changed. `unpushed` can go but for `changed` (about −14).
