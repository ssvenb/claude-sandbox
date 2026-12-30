---
tests: [ASM-86]
verdict: inconclusive
---

# 057: the plugin's process registers the VM's container, and the session's end removes it

## Assumption

> A process that a plugin started with `run.start_process` can itself call `register_container` with its token, and the container it registers is gone within 10 s after the run's session has ended, also when that process was killed before. Refuted if the call is refused or the container is still there.

Source: [ASM-86](../../research/assumptions.md), page [research/kvm-broker/findings/01-device-and-container.md](../../research/kvm-broker/findings/01-device-and-container.md).

## Hypothesis

`register_container`, called from inside the container that `start_process` started, with the token mounted there, is answered; the VM's container is gone within 10 s of the session's end, twice with the process alive, twice with it killed by SIGKILL before, and once where the run's connection just goes.

## Criteria

- **Confirmed:** each call is answered and each container is gone within 10 s of the session's end, by Docker's own list.
- **Refuted:** a call is refused, or a container is there after 10 s.
- **Inconclusive:** what was run could not decide a part of it.

## Timebox

1 hour.

## Results

Not written yet: the runs are under way.
