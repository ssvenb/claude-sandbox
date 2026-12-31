---
tests: [ASM-86]
verdict: confirmed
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

## Setup and versions

The [emulated host](../kvm-host/README.md#the-emulated-host), on 2026-12-30, as [056](../056-device-by-group/README.md#setup-and-versions). [probe.py](probe.py) opens a run and, as its plugin, calls `start_process`; the program in that container reads the
token that the product mounted there and calls `register_container` itself. Docker's own list says whether a container is there. An end is `close_run`, as a driver calls it.

## Run it

`./run.sh [ROUND…]` on a host with KVM and the sandbox, or `../kvm-host/emulated.sh run 057-broker-starts-vm`.

## Results (observed, [results/emulated.log](results/emulated.log), [results/emulated-round-5.log](results/emulated-round-5.log))

The call was answered in **5 of 5** rounds; the caller was `plugin:virtualization@<run>`, uid 1000. Each guest was up under KVM before the end.

| Round | The VM's container gone after the session's end |
|---|---|
| 1, 2: the process alive | 3.8 s, 3.6 s |
| 3, 4: the process killed (SIGKILL) before | 3.5 s, 4.7 s |
| 5: the run's connection just goes | 1.7 s (11.0 s after the connection went; the service took 9.3 s to give the run up) |

- Of these, 3.0 s are `close_run` itself, which waits that long at most for the containers to go (SBX-14).
- After the process alone was killed, the VM's container was still there 5 s later: the run was open.
- On an emulated host made anew by `emulated.sh up`, round 5 took 3.4 s after the session's end ([log](results/emulated-rebuilt-round-5.log)).
- **Round 5 failed as first measured**: 11.8 s after the connection went, against a bar of 10 s. The bar was put at the wrong moment. The service gives a run up 8 to 10 s after its connection went (SVC-34), and that is the session's end;
  by its log the container was gone 2.7 s after that. The probe now measures both, and the round was run again.

### With KVM on a real CPU (2026-12-31)

On [the machine with KVM](../kvm-host/README.md#the-machine-with-kvm) ([log](results/kvm-vm.log)): all five rounds passed. The container was gone 0.8, 0.6, 0.3 and 0.3 s after the session's end; in round 5, 0.3 s after it, which came 9.1 s after the connection went.

## Verdict

**Confirmed.** From the moment the session has ended every container was gone within 5 s, on the emulated host, and within 1 s with KVM on a real CPU, in a guest with nested KVM, which does not weaken it: nothing here hangs on the CPU.

## Limits

- The runs were opened by the lab as a driver opens one, without an agent or a terminal. The sandbox service did not die meanwhile (SBX-15 covers that; not tried).
- After a run's process is killed hard, the VM goes on for about 12 s in all.

## Implications (inference)

- The broker can start its VMs itself, with no change to `register_container` but the network ([058](../058-reached-network/README.md)).
- A dead broker leaves its VM running while the run is open. The page's watch in `plugin.py` is needed.
