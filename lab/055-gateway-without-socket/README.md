---
tests: [ASM-71]
verdict: confirmed
---

# 055: the gateway without Docker's socket

## Assumption

> OpenShell's gateway in a container without Docker's socket, with the stock `openshell-driver-docker` as an external driver in a second container that alone has it, both with one user ID and a shared volume for the driver's socket, creates a sandbox, runs a command in it, stops, starts and deletes it. Refuted if the gateway refuses the driver or one of these fails.

Source: [ASM-71](../../research/assumptions.md), page [research/existing-projects/findings/06-broker.md](../../research/existing-projects/findings/06-broker.md).

## Hypothesis

The stock driver runs as a program in a second container that alone has Docker's socket, and the gateway takes it as an external driver over a unix socket in a shared volume, both with one user ID. It fails if the gateway refuses the driver or one lifecycle call fails.

## Criteria

- **Confirmed:** create, exec, stop, start and delete all succeed and the gateway's container has no Docker socket.
- **Refuted:** the gateway refuses the driver, or one of the five fails.
- **Inconclusive:** neither could be shown here.

## Timebox

60 minutes. Used: about 15.

## Setup and versions

OpenShell v0.1.15 as in [050](../050-open-internet-proxy/README.md#setup-and-versions), in [the machine](../openshell-vm/README.md) (KVM). Both containers run as 1000:1000, without capabilities and with `no-new-privileges`; the driver's alone has Docker's socket and its group. The driver's socket is in a volume of the two.

## How to run

`./run.sh`.

## Results

Raw: [results/run.log](results/run.log), [results/driver.log](results/driver.log).

- The gateway connects to the driver as an external one (`docker-apart`; a built-in name is not allowed). Its mounts: its settings, its state, the driver's socket.
- Create, exec, stop, start, exec with the file kept, delete: each ends with 0, and no container is left.

## Verdict

**Confirmed.**

## Limits

- `allow_driver_config` was off, so no volume was mounted. OpenShell's documentation says that remote drivers refuse `additional_ca_bundle`. Neither was tried.
- Not tried: a driver that restarts under a running gateway; the upstream proxy's settings with the driver apart.

## Implications

It decides nothing now. If the gateway is to be kept from Docker's socket, it takes one more container and no code.
