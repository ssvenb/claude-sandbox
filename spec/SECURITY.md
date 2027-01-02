# Security requirements of claude-sandbox

What the sandbox must do to keep the host and its credentials safe from the agent, in the same form and with the same stable IDs as
[REQUIREMENTS.md](REQUIREMENTS.md). How it is built to meet them: [ARCHITECTURE.md](ARCHITECTURE.md).

## Security model

- **SEC-01** The sandbox shall place its security boundary around the agent's container; there shall be no boundary inside it.
- **SEC-02** The sandbox shall let the agent be root in its container, by `sudo` for every command, and take whatever enters the container as the agent's.
- **SEC-03** The sandbox shall take whatever checks the agent inside its container (its managed settings, a git hook, a role's allowed files) as a guardrail for a well-meaning agent, never as a defence.
- **SEC-08** The sandbox shall take everything that comes out of an untrusted container as hostile input: it stores, shows or checks it, and never runs it or follows it as configuration outside an untrusted container.
- **SEC-09** No long-lived secret (a private key, an API key, an agent's login, a password, a personal access token) shall enter a run's agent container or a sidecar that has the workspace.
- **SEC-10** A credential that the agent's container gets shall be a token that stops working by itself within 24 hours, in a file of its own in `/run/credentials`, which the container cannot write to.
- **SEC-160** The sandbox shall rely on what a token may do, and on the forge's own branch protection, to limit what the agent does with it.
- **SEC-28** The sandbox shall take the plugins' and agents' code of its own images as trusted as itself, and run no such code from elsewhere.
- **SEC-81** A plugin's or an agent's code shall run outside the agent's container only as a job of the job executor or in a sidecar, never in a service or a driver.
- **SEC-161** The sandbox shall hand no secret to a sidecar that has the run's workspace, but a token that the agent's container has too.
- **SEC-17** The sandbox shall work for a NAME who is not in the `docker` group and say in its README that being in it is being root on the host.
- **SEC-148** The README shall say that whoever can write to the registry of the sandbox's images gets, at the next update, all that the sandbox keeps, and how to hold a machine to an image by its digest.

## Who may reach what

Identity by network **rests on an experiment that is still to be made** ([ARCHITECTURE.md](ARCHITECTURE.md#the-gateway)). If it is refuted, each container on a cable gets a key of its own, and SEC-162 alone changes.

- **SEC-162** The gateway shall take as the caller of a connection the container whose cable it came in on, whatever the caller says of itself, also where that container has every network capability and has given itself other addresses.
- **SEC-163** If the policy does not name a connection's caller, target and, for a service, operation together, then the gateway shall refuse it.
- **SEC-103** A service shall take as the caller of a request the one that the gateway names in it, and take a request that names none as a trusted container's.
- **SEC-164** The gateway shall put the caller's name into each request that it hands a service, in place of one that the caller wrote there itself.
- **SEC-165** No process of the host and no container but the gateway shall be able to open a connection to a cable, and none but its members to the trusted network or a static one, but for the host's own root.
- **SEC-113** The README shall say that other users of the machine can open connections to what an agent's container listens on, at its address on its outbound network.

## Containers

- **SEC-110** Every container of the sandbox but those of SEC-166 and SEC-167 shall run as NAME, without a capability and without a way to gain one, on a root file system that it cannot write to but for `/tmp`.
- **SEC-166** A sidecar that serves the gateway may declare the capability `NET_ADMIN` and the device `/dev/net/tun`, a sidecar that runs a virtual machine the device `/dev/kvm`, and if one declares anything else of that kind, then the sessions service shall refuse the run.
- **SEC-167** The agent's container, and a sidecar of the run's own image, shall run under the Sysbox runtime, where the agent's user has `sudo` and a Docker of the container's own, in a user namespace of its own, without a device and without a capability on the host.
- **SEC-111** The Docker broker's socket for containers shall be in the sessions service's container and in no other.
- **SEC-128** Each container of the stack shall have mounted of the stack's volume only its own directories, and no container a path of the host but what root alone can write.
- **SEC-107** No container that is on more than one network shall forward a packet from one to another or take one whose source is not of the network it came in on.

## Secrets

- **SEC-126** No service shall answer a driver with a secret's value, but with `(saved, not shown)` in its place.
- **SEC-91** The sandbox shall hand a container or a process a secret only in a file or on its standard input, never on a command line or in a container's definition.
- **SEC-86** No line of the sandbox's diagnostics, at any level, shall hold a secret's value, the query or the user part of a URL, or the environment of a command.
- **SEC-89** No line of the sandbox's diagnostics, at any level, shall hold what the user or the agent wrote, or the body of a request or an answer.
