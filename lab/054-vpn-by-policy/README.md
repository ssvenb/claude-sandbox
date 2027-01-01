---
tests: [ASM-82]
verdict: confirmed
---

# 054: one VPN for the gateway, who may use it by policy

## Assumption

> With the stock Docker driver's `https_proxy` set to a `CONNECT` proxy of ours with a login, which alone is on a network with a stand-in for the VPN's hosts, and a name server for the supervisors that knows their names: a sandbox whose policy names such a host reaches it by its name over HTTPS, over plain HTTP and on one raw TCP port; a second sandbox, whose policy does not name it, reaches none of the three; and a container beside them that calls the proxy without the login is refused. Refuted if the first sandbox fails over HTTPS or raw TCP, or the second or the container gets there; a failure of plain HTTP alone is noted, not a refutation.

Source: [ASM-82](../../research/assumptions.md), page [research/existing-projects/findings/08-vpn-upstream.md](../../research/existing-projects/findings/08-vpn-upstream.md).

## Hypothesis

With the driver's `https_proxy` at a `CONNECT` proxy with a login, a sandbox whose policy names a VPN host reaches it by name over HTTPS, plain HTTP and raw TCP, once the supervisor's name server knows the name; a sandbox whose policy does not name it reaches nothing; a container beside them without the login is refused.

## Criteria

- **Confirmed:** all of that holds.
- **Refuted:** the first sandbox fails over HTTPS or raw TCP, or the second sandbox or the container gets there. Plain HTTP failing alone is noted only.
- **Inconclusive:** neither could be shown here.

## Timebox

120 minutes. Used: about 30.

## Setup and versions

- OpenShell v0.1.15 as in [050](../050-open-internet-proxy/README.md#setup-and-versions), in [the machine](../openshell-vm/README.md) (KVM).
- The stand-in for the VPN: a network of Docker's without a way out (`10.77.0.0/24`) with one host, `app.vpn.lab` ([inside.py](inside.py)). **No real VPN client.**
- The upstream proxy ([upproxy.py](upproxy.py)): `CONNECT` with a login, the only container on both networks. The name server: [dns.py](dns.py).
- Driver settings, all stock: `https_proxy`, `proxy_auth_file`, `proxy_auth_allow_insecure`, `no_proxy`. The stand-in's certificate by `additional_ca_bundle`.

## How to run

`./run.sh`.

## Results

Raw: [results/run.log](results/run.log).

| | HTTPS | Plain HTTP | Raw TCP | Public host |
|---|---|---|---|---|
| Policy names the host, **stock** supervisor image | name not resolved | name not resolved | name not resolved | 200 |
| Policy names the host, **our** supervisor image | **reached** | **reached** | **reached** | 200 |
| Policy does not name it, either image | refused | refused | refused | 200 |

- Our supervisor image is the stock one with `ENV OPENSHELL_TRUSTED_DNS_SERVER` ([Dockerfile.supervisor](Dockerfile.supervisor)), set by the driver's `supervisor_image`.
- **Plain HTTP goes through the upstream proxy too**: it saw `CONNECT 10.77.0.10:80`. This corrects page 08 and OpenShell's documentation for this case.
- The proxy gets addresses, never names. All public traffic of the sandboxes goes through it as well.
- Neither sandbox reaches the VPN host by its bare address, nor the proxy itself.
- A container beside them: 407 without the login, timeout directly, and reached with the login (so the login is what keeps it out).

## Verdict

**Confirmed**, with the name server given by a supervisor image of our own. No changed driver.

## Limits

- A stand-in network, not a VPN: no reconnects, no split of names by the VPN client, no changing name server.
- Host names in the VPN must be known to that one name server for all sandboxes of the gateway.
- The login crosses the host's bridge in clear text; the setting has to say so.
- Not tried: this together with 050's forward proxy in one gateway. The public forward proxy must then not be on the VPN.

## Implications

One VPN for the gateway and policies as the switch work with the stock driver. ASM-74 (a changed driver) is not needed. Our supervisor image must be rebuilt for each release: one line. Another way, a name server set for the whole Docker daemon, was not tried.
