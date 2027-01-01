# The image of the VM's container, claude-sandbox-kvm (VIRT-17): QEMU, the program that starts it (host/vm.py) and the project's image, which no container can change as it is a layer. plugin.py fills in
# what is between two @, and names the image after all of it, so that another version of the plugin or other settings have another built.
# To move to another Debian image: its directory on https://cloud.debian.org/images/cloud/trixie/, and the SHA-256 of the file, in plugin.py.
FROM debian:trixie-slim AS base
RUN [ "$(dpkg --print-architecture)" = amd64 ] || { echo "the virtualization plugin's kvm has VMs for x86-64 hosts alone" >&2; exit 1; } \
    && apt-get update && apt-get install -y --no-install-recommends qemu-system-x86 qemu-utils genisoimage python3 \
    && rm -rf /var/lib/apt/lists/*
COPY <<'PROGRAM' /opt/kvm/vm.py
@PROGRAM@
PROGRAM

FROM scratch AS image
ADD --chmod=444 --checksum=sha256:@SHA256@ @URL@ /image.qcow2

@LOOK@

FROM base
COPY --from=look /own /own
COPY --from=image /image.qcow2 /base/image.qcow2
