---
tests: [ASM-71]
verdict: inconclusive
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

60 minutes.

## State

**Not finished.** Written on 2026-12-30, before a restart of the sandbox; no result yet. How to run: [run.sh](run.sh), in [the machine](../openshell-vm/README.md).
