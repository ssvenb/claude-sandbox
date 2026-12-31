**Feasibility:** no assumptions

# Sources

All accessed 2026-12-30. The repository is read at `3fe72bbc`. "Source" files on GitHub were read at the head of the branch named.

| Name | Source |
|---|---|
| issue | https://github.com/ssvenb/claude-sandbox/issues/588, with its comment |
| sysbox-limits | https://github.com/nestybox/sysbox/blob/master/docs/user-guide/limitations.md |
| moby-dev | https://github.com/moby/moby/blob/master/daemon/pkg/oci/devices_linux.go |
| containerd-dev | https://github.com/containerd/containerd/blob/main/pkg/oci/utils_unix.go, `DeviceFromPath` |
| runc-dev | https://github.com/opencontainers/runc/blob/main/libcontainer/rootfs_linux.go, `createDevices`, `createDeviceNode`, `mknodDevice` |
| seccomp | https://github.com/moby/profiles/blob/main/seccomp/default.json |
| kubevirt | https://kubevirt.io/2018/KVM-Using-Device-Plugins.html |
| qemu-sec | https://github.com/qemu/qemu/blob/master/docs/system/security.rst |
| qemu-opts | https://github.com/qemu/qemu/blob/master/qemu-options.hx (`-netdev user`: `restrict`, `guestfwd`) |
| qemu-blockdev | https://github.com/qemu/qemu/blob/master/qapi/block-core.json (`BlockdevOptionsGenericCOWFormat`, `BlockdevOptionsQcow2`) |
| qcow2 | https://github.com/qemu/qemu/blob/master/docs/interop/qcow2.rst |
| qemu-cpu | https://github.com/qemu/qemu/blob/master/docs/system/cpu-models-x86.rst.inc, "Host passthrough with feature customization" (accessed 2026-12-31) |
| nested | https://github.com/torvalds/linux/blob/master/Documentation/virt/kvm/x86/running-nested-guests.rst |
| nested-src | https://github.com/torvalds/linux/blob/master/arch/x86/kvm/vmx/vmx.c and `../svm/svm.c` (`nested = 1`, `nested = true`) |
| CVE-2026-53359 | https://nvd.nist.gov/vuln/detail/CVE-2026-53359 (KVM shadow paging, use after free) |
| CVE-2026-99312 | https://nvd.nist.gov/vuln/detail/CVE-2026-99312 (KVM nested SVM, INIT; scored 8.8) |
| CVE-2024-32498 | https://security.openstack.org/ossa/OSSA-2024-001.html (qcow2 data file) |
| CVE-2024-4467 | https://nvd.nist.gov/vuln/detail/CVE-2024-4467 (`qemu-img info`) |
| nova | https://github.com/openstack/nova/blob/master/nova/virt/images.py, `nova/privsep/qemu.py`, `nova/conf/libvirt.py` |
| cloud-init-ssh | https://github.com/canonical/cloud-init/blob/main/doc/module-docs/cc_ssh/data.yaml (`ssh_keys`) |
| cloud-init-nocloud | https://github.com/canonical/cloud-init/blob/main/doc/rtd/reference/datasources/nocloud.rst |
| cloud-init-vendor | https://github.com/canonical/cloud-init/blob/main/doc/rtd/explanation/ (vendor-data) |
| debian-image | https://cloud.debian.org/images/cloud/trixie/latest/debian-13-generic-amd64.qcow2 (437,321,728 bytes, 2026-12-17), `SHA512SUMS` beside it |
| dockerfile | https://github.com/moby/buildkit/blob/master/frontend/dockerfile/docs/reference.md (`ADD --checksum`) |
| lab | [lab/056 to 064, 073, 074](../../lab/README.md) and [lab/kvm-host](../../lab/kvm-host/README.md), https://github.com/ssvenb/claude-sandbox/pull/602 with its review, read at `f0f1bbe6`; 056 to 059, 061, 063, 073, 074 and kvm-host again at `31067f59`, https://github.com/ssvenb/claude-sandbox/pull/604 (accessed 2026-12-31) |
