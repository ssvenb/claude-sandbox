**Feasibility:** no assumptions

# E1: does a plugin's container on two networks forward packets by its settings?

Run 2026-12-30 in the researcher's sandbox (Docker 29.10.2 nested under Sysbox, kernel 6.8.0-163), without the product. It shows the kernel's setting only; no packet was sent.

A container as the Docker broker makes one for a plugin with `drop_capabilities` (no sysctls), on an outbound and an internal network:

```
docker network create r-a; docker network create --internal r-b
docker create --name r-t --network r-a --cap-drop ALL --security-opt no-new-privileges --user 1000:1000 --entrypoint sh alpine:3.22 \
  -c 'cat /proc/sys/net/ipv4/ip_forward /proc/sys/net/ipv4/conf/all/rp_filter; echo 0 > /proc/sys/net/ipv4/ip_forward; ls /sys/class/net'
docker network connect r-b r-t; docker start -a r-t
```

```
1
2
sh: can't create /proc/sys/net/ipv4/ip_forward: Read-only file system
eth0
eth1
lo
```

**Fact.** `ip_forward` is 1, `rp_filter` is 2 (loose), and the program in the container cannot change it. What it means: [05](../findings/05-changes.md#the-vms-container-is-on-two-networks).
