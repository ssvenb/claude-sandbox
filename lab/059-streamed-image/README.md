---
tests: [ASM-89]
verdict: inconclusive
---

# 059: an image streamed through the plugin's process arrives unchanged, fast enough, and boots with the broker's seed

## Assumption

> A 2 GiB image that a client in the agent's container downloads and streams through the plugin's process into the volume of a registered container arrives unchanged at 100 MB/s or more on the host's own networks, and a Debian 13 cloud image sent so boots with a `CIDATA` seed that sets the user, its key and the VM's host key, and takes an SSH login with strict host key checking within 120 s after the last byte, also with a user-data file of the agent's beside it.

Source: [ASM-89](../../research/assumptions.md), page [research/kvm-broker/findings/04-image-choice.md](../../research/kvm-broker/findings/04-image-choice.md).

## Hypothesis

(a) 2 GiB pass from a web server through the agent's container and the plugin's process into a volume of the VM's container at 100 MB/s or more, the SHA-256 the same. (b) Debian 13's cloud image sent so takes an SSH login with strict host key checking within 120 s of its last byte, by the broker's vendor-data, with a user-data of the agent's beside it.

## Criteria

- **Confirmed:** (a) three of three streams at 100 MB/s or more, unchanged; (b) the login within 120 s on a machine with KVM, the agent's user-data applied too.
- **Refuted:** a stream is changed or slower, or there is no login in time.
- **Inconclusive:** what was run could not decide a part of it.

Part (a) had run before this head was written; its bar is the assumption's own.

## Timebox

2 hours.

## Results

Not written yet: the runs are under way.
